"""The app watches its folders (ADR-023 step 5): a file saved, added, renamed or deleted is
searchable again within seconds, without waiting for the next check.

The operating system tells :mod:`watchdog` what changes under each indexed folder. A change is
handed on once its file has been quiet for ``index.settle_seconds``: a program saving a file
often writes it several times in a row, and each write would otherwise start a run. The changed
paths are then queued as jobs, and the worker does only those (``jobs`` runs); each file is
checked with the same rules as the full scan (:func:`deepsearch.ingest.scanner.check_file`).

Left out before anything is queued, so they don't wake the worker:

* temporary files (Office's ``~$`` lock files, ``.tmp``, browser downloads in progress...);
* names the scan never reads: hidden dot-names, ``index.exclude`` and secret-looking names,
  skipped folders;
* the index's own files, if they are inside a watched folder: indexing writes them, and each
  write would start another run.

What the watcher can't follow file by file starts a check of every folder instead (cheap when
little changed: the worker loads the model only for new vectors): a folder created, deleted or
renamed (moving a folder in reports no event for the files inside), events the system dropped
(it says so when its buffer overflows, during a large copy say), and a folder that can be watched
again after a while (an unplugged drive that is back).
"""

import contextlib
import fnmatch
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer
from watchdog.observers.api import BaseObserver, ObservedWatch

from deepsearch.core.config import Settings
from deepsearch.ingest.scanner import ScanRules, is_within, outermost_roots

log = logging.getLogger(__name__)

TEMPORARY = (
    "~$*",  # Office's lock file next to an open document
    "*.tmp",
    "*.temp",
    "*.crdownload",  # Chrome and Edge, downloading
    "*.part",  # Firefox, downloading
    "*.partial",
    "*.download",  # Safari
    "*.swp",  # vim
    "*~",
    ".~lock.*#",  # LibreOffice
)
"""Name patterns of temporary files: never queued."""
TICK = 0.25
"""Seconds between two looks at the changes waiting to settle."""
REWATCH_EVERY = 60.0
"""Seconds between two tries to watch a folder that can't be watched (an unplugged drive)."""
CHANGES = ("created", "modified", "deleted", "moved")
LOST = "events_lost"
"""The system dropped events (its buffer overflowed): only a check of every folder catches up."""
"""The kinds of event that change a file; others (opened, closed...) don't."""


@dataclass(frozen=True, slots=True)
class Change:
    path: Path
    from_path: Path | None = None
    """For a move: where the file was."""


class Watcher:
    """Watches the folders in ``settings().index.roots``: settled file changes go to
    ``on_changes``; changes it can't follow file by file call ``on_check``."""

    def __init__(
        self,
        settings: Callable[[], Settings],
        on_changes: Callable[[list[Change]], None],
        on_check: Callable[[], None],
        *,
        clock: Callable[[], float] = time.monotonic,
        observer: Callable[[], BaseObserver] = Observer,
    ) -> None:
        self._settings = settings
        self._on_changes = on_changes
        self._on_check = on_check
        self._clock = clock
        self._observer = observer()
        self._handler = _Handler(self)
        self._lock = threading.Lock()
        self._pending: dict[str, tuple[float, Change]] = {}
        self._check_at: float | None = None
        self._watches: dict[str, ObservedWatch] = {}
        self._unreachable: set[str] = set()
        self._stopped = threading.Event()
        self._thread = threading.Thread(target=self._run, name="deepsearch-watcher", daemon=True)

    def start(self) -> None:
        self._observer.start()
        self.refresh()
        self._thread.start()

    def stop(self) -> None:
        self._stopped.set()
        self._observer.stop()
        self._observer.join(5)

    def refresh(self) -> None:
        """Watch the folders in the settings now (the list changed): stop watching folders taken
        off it, watch new ones. A folder that couldn't be watched before and can now (a drive
        plugged in again) asks for a check: its files may have changed elsewhere."""
        wanted = {str(root): root for root in outermost_roots(self._settings().index.roots)}
        came_back = False
        with self._lock:
            for key in list(self._watches):
                if key not in wanted or not self._alive(self._watches[key]):
                    self._forget(key)
            self._unreachable &= set(wanted)
            for key, root in wanted.items():
                if key in self._watches:
                    continue
                if not root.is_dir():  # an unplugged drive, say
                    self._unreachable.add(key)
                    continue
                try:
                    self._watches[key] = self._observer.schedule(
                        self._handler, str(root), recursive=True
                    )
                except OSError as exc:
                    log.warning("Can't watch a folder: %s", exc)
                    self._unreachable.add(key)
                    continue
                if key in self._unreachable:
                    self._unreachable.discard(key)
                    came_back = True
        if came_back:
            self._ask_check()

    # --- events (on watchdog's threads) ----------------------------------------------------------

    def heard(self, event: FileSystemEvent) -> None:
        if event.event_type == LOST:
            log.info("The system dropped file events; checking every folder")
            self._ask_check()
            return
        if event.event_type not in CHANGES:
            return
        if event.is_directory:
            if event.event_type != "modified":  # a folder's own "modified" is its files'
                self._ask_check()
            return
        source = Path(_text(event.src_path))
        if event.event_type == "moved":
            dest = Path(_text(event.dest_path))
            if self._wanted(dest):  # from a temporary name: never indexed, nothing to drop
                self._add(Change(dest, from_path=source if self._wanted(source) else None))
            elif self._wanted(source):  # renamed to a name never indexed: the old one leaves
                self._add(Change(source))
            return
        if self._wanted(source):
            self._add(Change(source))

    def _wanted(self, path: Path) -> bool:
        """Whether a change to ``path`` can matter to the index (see the module docstring)."""
        settings = self._settings()
        if any(fnmatch.fnmatchcase(path.name.lower(), pattern) for pattern in TEMPORARY):
            return False
        own = (settings.storage.db_path.parent, settings.storage.vectors_path.parent)
        if any(is_within(path, folder) for folder in own):
            return False
        root = next((r for r in outermost_roots(settings.index.roots) if is_within(path, r)), None)
        if root is None:
            return False
        rules = ScanRules.from_settings(settings.index)
        folder = root
        for name in path.relative_to(root).parts:
            folder = folder / name
            if name.startswith(".") or rules.is_excluded(name) or rules.is_sensitive(name):
                return False
            if rules.is_excluded_folder(folder):
                return False
        return True

    def _add(self, change: Change) -> None:
        key = str(change.path)
        with self._lock:
            earlier = self._pending.get(key)
            if earlier is not None and change.from_path is None:
                change = earlier[1]  # a write after a move: still the move
            self._pending[key] = (self._clock(), change)

    def _ask_check(self) -> None:
        with self._lock:
            self._check_at = self._clock()

    # --- handing changes on (the watcher's thread) -----------------------------------------------

    def _run(self) -> None:
        rewatched = self._clock()
        while not self._stopped.wait(TICK):
            try:
                self.hand_on()
                if self._clock() - rewatched >= REWATCH_EVERY:
                    rewatched = self._clock()
                    self.refresh()
            except Exception:  # the watcher must go on
                log.exception("Watching the folders failed")

    def hand_on(self) -> None:
        """Hand on the changes that have settled (called every :data:`TICK` seconds)."""
        settle = self._settings().index.settle_seconds
        now = self._clock()
        with self._lock:
            due = [key for key, (at, _) in self._pending.items() if now - at >= settle]
            changes = [self._pending.pop(key)[1] for key in due]
            check = self._check_at is not None and now - self._check_at >= settle
            if check:
                self._check_at = None
        if changes:
            self._on_changes(changes)
        if check:
            self._on_check()

    def _alive(self, watch: ObservedWatch) -> bool:
        """Whether the system still reports on ``watch`` (its thread ends if the drive goes)."""
        return any(
            emitter.watch == watch and emitter.is_alive() for emitter in self._observer.emitters
        )

    def _forget(self, key: str) -> None:
        watch = self._watches.pop(key)
        with contextlib.suppress(KeyError, OSError):
            self._observer.unschedule(watch)


class _Handler(FileSystemEventHandler):
    def __init__(self, watcher: Watcher) -> None:
        self._watcher = watcher

    def on_any_event(self, event: FileSystemEvent) -> None:
        self._watcher.heard(event)


def _text(path: str | bytes) -> str:
    return path.decode() if isinstance(path, bytes) else path
