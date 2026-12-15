"""Indexing in the background, for the app's Settings page (owner, 2026-12-13): a folder is
added, and its files are indexed while search keeps working.

Since ADR-023 (amended 2026-12-15) a run is an indexing *worker* (``ingest/worker.py``): in the
app a process of its own, at background priority, which frees its model's memory when it ends; a
crash there can't take search down. The :class:`Indexer` starts it, follows its progress through
the pipe, and asks it to stop. If the folders change during a run, one more run follows it.

When the user quits the app during a run, the app asks whether to stop it or let it finish:
:meth:`Indexer.detach` lets it go on alone. An app started later sees that worker (or a
``deepsearch index`` in a terminal) by its lock: the page says indexing runs in the background,
with the files left counted from the database, and Stop asks it to stop with the stop file.

Progress keeps the current file's name in memory for the Settings page, which only the user sees;
it's never logged.
"""

import logging
import sqlite3
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal

from deepsearch.core.config import Settings
from deepsearch.ingest.worker import (
    DETACH,
    STOP,
    STOPPED_MESSAGE,
    Message,
    Worker,
    WorkerThread,
)
from deepsearch.models.embedder import Embedder
from deepsearch.store import run_lock

log = logging.getLogger(__name__)

State = Literal["idle", "running", "background", "stopping", "done", "stopped", "failed"]

KILL_WAIT = 10.0
"""Seconds to wait for a worker to end after it was killed."""
POLL = 0.2
"""How often a stop waits for a run of another process to end (seconds)."""
UNEXPECTED = "Indexing stopped unexpectedly; see the crash log. The files done so far are saved."


@dataclass(frozen=True, slots=True)
class Progress:
    state: State = "idle"
    checked: int = 0
    """Files looked at so far in this run."""
    read: int = 0
    """New or changed files read so far: keyword search finds them already."""
    embedded: int = 0
    """Files embedded so far: meaning search finds them too."""
    failed: int = 0
    current: str = ""
    """The name of the file just done (shown to the user only)."""
    left: int | None = None
    """A run of another process (state ``background``): files still to do, if known."""
    message: str = ""
    """After a run: what it did, or why it failed, in plain words."""
    finished_at: float | None = None

    @property
    def active(self) -> bool:
        return self.state in ("running", "background", "stopping")


class Indexer:
    """Runs indexing workers. ``settings`` is asked for at the start of each run, so a run always
    uses the current folder list. ``start_worker`` starts one (the app: a process); without it,
    the worker runs on a thread with ``embedder``'s model (tests, and anything holding a model)."""

    def __init__(
        self,
        *,
        settings: Callable[[], Settings],
        embedder: Callable[[], Embedder] | None = None,
        start_worker: Callable[[], Worker] | None = None,
    ) -> None:
        if start_worker is None and embedder is None:
            raise ValueError("give start_worker or embedder")
        self._settings = settings
        self._start_worker = start_worker
        self._embedder = embedder
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._worker: Worker | None = None
        self._own = False
        """A run of this indexer goes on (its thread may be between two workers)."""
        self._stopping = False
        self._detached = False
        self._again = False
        self._progress = Progress()

    @property
    def running(self) -> bool:
        """Whether a run goes on: this indexer's, or another process's on the same index."""
        with self._lock:
            if self._own:
                return True
        return run_lock.busy(self._db_path())

    @property
    def own_run(self) -> bool:
        """Whether this indexer's run goes on (the one Quit asks about)."""
        with self._lock:
            return self._own

    def progress(self) -> Progress:
        with self._lock:
            if self._own or self._detached:
                return self._progress
            now = self._progress
        return self._look_elsewhere(now)

    def start(self, *, again: bool = True) -> bool:
        """Start a run. If one is running, another follows it (the folders may have changed),
        unless ``again`` is false (a scheduled check: the run going on checks everything);
        returns ``False`` then."""
        with self._lock:
            if self._detached:
                return False
            if self._own:
                self._again = self._again or again
                return False
        if run_lock.busy(self._db_path()):  # a run of another process: this one may follow it
            left = self._files_left()
            with self._lock:
                self._again = self._again or again
                self._progress = Progress(state="background", left=left)
            return False
        with self._lock:
            if self._own:  # started on another thread meanwhile
                self._again = self._again or again
                return False
            self._own = True
            self._stopping = False
            self._again = False
            self._progress = Progress(state="running")
            self._thread = threading.Thread(
                target=self._run, name="deepsearch-indexer", daemon=True
            )
            self._thread.start()
            return True

    def stop(self, timeout: float | None = None) -> bool:
        """Ask the run to stop after the current file; wait up to ``timeout`` seconds (``None``:
        don't wait). A worker of this indexer still at work then is ended: the files it has done
        are saved, and the next run repairs the rest. Returns whether no run goes on any more."""
        with self._lock:
            self._again = False
            if self._detached:  # the user let it finish (Quit): leave it be
                return True
            thread = self._thread if self._own else None
            worker = self._worker
            if thread is not None:
                self._stopping = True
                self._progress = replace(self._progress, state="stopping")
        if thread is None:
            return self._stop_elsewhere(timeout)
        if worker is not None:
            worker.send(STOP)
        if timeout is None:
            return False
        thread.join(timeout)
        if thread.is_alive() and (worker := self._current_worker()) is not None:
            log.warning("The indexing worker didn't stop in %.0f s; ending it", timeout)
            worker.kill()
            thread.join(KILL_WAIT)
        return not thread.is_alive()

    def detach(self) -> bool:
        """The user quits and lets the run finish: its worker goes on alone, and this indexer
        lets it be. Returns ``False`` if no run of this indexer goes on."""
        with self._lock:
            if not self._own:
                return False
            self._detached = True
            self._again = False
            worker = self._worker
        if worker is not None:  # else the worker starting now hears it first (_follow)
            worker.send(DETACH)
        return True

    # --- the indexer's thread --------------------------------------------------------------------

    def _run(self) -> None:
        while True:
            final = self._follow()
            with self._lock:
                self._worker = None
                if self._detached:
                    return
                if self._again and not self._stopping:
                    self._again = False
                    self._progress = Progress(state="running")
                    continue
                self._progress = replace(final, finished_at=time.time())
                self._own = False
                return

    def _follow(self) -> Progress:
        """Start a worker and follow it to its end: the run's last progress."""
        try:
            if self._start_worker is not None:
                worker = self._start_worker()
            else:
                assert self._embedder is not None
                worker = WorkerThread(self._settings, self._embedder)
        except OSError as exc:
            return Progress(state="failed", message=f"Indexing couldn't start: {exc}")
        with self._lock:
            self._worker = worker
            stopping, detached = self._stopping, self._detached
        if detached:  # let go while the worker started
            worker.send(DETACH)
        elif stopping:  # asked while the worker started
            worker.send(STOP)
        end: Message | None = None
        for message in worker.messages():
            kind = message.get("type")
            if kind == "progress":
                self._on_progress(message)
            elif kind in ("done", "stopped", "failed"):
                end = message
        with self._lock:
            if self._detached:
                return self._progress
        worker.wait(KILL_WAIT)
        return self._ending(end)

    def _on_progress(self, message: Message) -> None:
        with self._lock:
            self._progress = replace(
                self._progress,
                checked=_number(message, "checked"),
                read=_number(message, "read"),
                embedded=_number(message, "embedded"),
                failed=_number(message, "failed"),
                current=str(message.get("current", "")),
            )

    def _ending(self, end: Message | None) -> Progress:
        with self._lock:
            now, stopping = self._progress, self._stopping
        kind = None if end is None else end.get("type")
        if end is not None and kind == "done":
            return Progress(
                state="done",
                checked=_number(end, "checked"),
                read=_number(end, "read"),
                embedded=_number(end, "embedded"),
                failed=_number(end, "failed"),
                message=str(end.get("summary", "")),
            )
        if end is not None and kind == "failed":
            return Progress(state="failed", message=str(end.get("message", "")))
        if kind == "stopped" or stopping:  # asked to stop, or ended after the wait (killed)
            return replace(now, state="stopped", current="", message=STOPPED_MESSAGE)
        log.error("The indexing worker ended without a word")
        return Progress(state="failed", message=UNEXPECTED)

    def _current_worker(self) -> Worker | None:
        with self._lock:
            return self._worker

    # --- runs of other processes -----------------------------------------------------------------

    def _look_elsewhere(self, now: Progress) -> Progress:
        """``now``, or what a run of another process does on this index."""
        if run_lock.busy(self._db_path()):
            state: State = "stopping" if now.state == "stopping" else "background"
            seen = Progress(state=state, left=self._files_left())
        elif now.state == "background":
            seen = Progress(state="done", message="Indexing in the background has finished.")
        elif now.state == "stopping":
            seen = Progress(state="stopped", message=STOPPED_MESSAGE)
        else:
            return now
        with self._lock:
            if self._own:  # a run of this indexer started meanwhile
                return self._progress
            self._progress = seen
            follow = self._again and not seen.active
        if follow:  # the folders changed while the other run went on
            self.start()
            return self.progress()
        return seen

    def _stop_elsewhere(self, timeout: float | None) -> bool:
        db_path = self._db_path()
        if not run_lock.busy(db_path):
            return True
        run_lock.request_stop(db_path)
        with self._lock:
            self._progress = Progress(state="stopping")
        if timeout is None:
            return False
        deadline = time.monotonic() + timeout
        while run_lock.busy(db_path):
            if time.monotonic() > deadline:
                return False
            time.sleep(POLL)
        return True

    def _files_left(self) -> int | None:
        """Files still to do, from the database (read only), or ``None`` if it can't be read."""
        db_path = self._db_path()
        if not db_path.exists():
            return None
        try:
            conn = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True, timeout=1)
        except sqlite3.Error:
            return None
        try:
            row = conn.execute(
                "SELECT (SELECT count(*) FROM jobs)"
                " + (SELECT count(*) FROM files WHERE status = 'pending')"
            ).fetchone()
        except sqlite3.Error:
            return None
        finally:
            conn.close()
        return int(row[0]) if row is not None else None

    def _db_path(self) -> Path:
        return self._settings().storage.db_path


def _number(message: Message, key: str) -> int:
    value = message.get(key, 0)
    return value if isinstance(value, int) else 0
