"""The indexing worker: indexing in a process of its own (ADR-023 and its amendment of 2026-12-15).

The app starts ``python -m deepsearch.ingest.worker``. The worker lowers its priority
(:mod:`deepsearch.core.priority`) and waits for a command: ``check`` runs the two-pass indexing
over the folders in the settings (the app's list, so files of folders taken off it leave the
index); ``jobs`` does only the queued jobs, the files the watcher saw change (ADR-023 step 5).
While a locked file waits for another try, it waits and runs again. Then it waits up to
``index.worker_idle_minutes`` for the next command, with its model still loaded: a file saved
again a minute later doesn't load the model again. Then it exits, and the model's memory goes
with it. A crash here can't take search down: search runs in the app's process.

**The pipe.** The worker writes to its standard output one JSON object per line (ASCII only, so
no code page can garble a file name), each with a ``type``:

- ``progress``: ``checked``, ``read``, ``embedded``, ``failed`` so far, ``left_to_embed``, and
  ``current``, the name of the file just done (shown only to the user, never logged);
- ``paused``: the computer runs on battery and ``index.pause_on_battery`` is on (Phase 9); the
  run stopped after the current file (the work so far is saved) and waits for the charger;
  ``resumed``: plugged in again, the run starts over (files already done are skipped);
- at the end, one of ``done`` (with ``summary``), ``stopped``, or ``failed`` (with ``message``).

The app writes commands to the worker's standard input, one per line: ``check`` or ``jobs`` (run,
as above; each run ends with ``done``, ``stopped`` or ``failed``), ``stop`` (stop after the
current file; the work so far is saved) or ``detach`` (the user quit the app and let indexing
finish: the worker stops writing and goes on alone). If the input ends without ``detach``, the
app is gone without a word, a crash say: the worker stops.

**Locks and the stop file.** The worker holds the index's worker lock for its whole life, so a
later app can tell it is still at work (:func:`deepsearch.store.run_lock.busy`); having no pipe
to it, that app stops it with the stop file (:func:`deepsearch.store.run_lock.request_stop`).

:class:`WorkerProcess` starts the worker from the app; :class:`WorkerThread` runs the same code on
a thread with a given model (tests).
"""

import contextlib
import json
import logging
import os
import queue
import sqlite3
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any, Protocol

from deepsearch import __version__
from deepsearch.core.config import Settings
from deepsearch.ingest.pipeline import IndexingError, IndexingStopped, IndexReport, index_folders
from deepsearch.models.embedder import Embedder
from deepsearch.models.image_model import ImageEmbedder
from deepsearch.models.loader import load_image_model, load_page_reader
from deepsearch.models.page_reader import PageReader
from deepsearch.models.registry import ModelError
from deepsearch.store import jobs, run_lock
from deepsearch.store.db import StoreError, connect

log = logging.getLogger(__name__)

MODULE = "deepsearch.ingest.worker"
CHECK = "check"
"""Command: check every folder, then do the jobs."""
JOBS = "jobs"
"""Command: do only the queued jobs (the watcher's)."""
RUNS = (CHECK, JOBS)
STOP = "stop"
DETACH = "detach"
PROGRESS_EVERY = 0.25
"""Seconds between two progress messages (the page asks once a second)."""
LONGEST_RETRY_WAIT = 6 * 60.0
"""A worker waits for a locked file's next try only if it is due within this many seconds (the
longest wait between tries is 5 minutes); later ones wait for the next run."""
WAIT_STEP = 0.5
"""While waiting for a retry, a stop request is checked this often (seconds)."""
POWER_WAIT = 5.0
"""While paused on battery, whether to go on is checked this often (seconds)."""
STOPPED_MESSAGE = "Stopped. The files done so far are saved."

Message = dict[str, Any]


def summary(report: IndexReport) -> str:
    """One line on what a run did, for the Settings page."""
    parts = [f"{report.found:,} files checked"]
    if report.embedded:
        parts.append(f"{report.embedded:,} new or changed")
    if report.retitled:
        parts.append(f"{report.retitled:,} renamed or moved")
    # A renamed file leaves its old path: counted above, not as removed.
    if removed := max(report.deleted - report.retitled, 0):
        parts.append(f"{removed:,} removed")
    if report.failed:
        parts.append(f"{report.failed:,} couldn't be read")
    if report.pages_scanned:
        parts.append(f"{report.pages_scanned:,} scanned pages read")
    if report.photos_looked_at:
        parts.append(f"{report.photos_with_text:,} photos with text found")
    if report.missing_roots:
        parts.append(f"{len(report.missing_roots)} folder(s) couldn't be reached")
    return "Up to date: " + ", ".join(parts) + "."


# --- the worker's side ---------------------------------------------------------------------------


class Control:
    """What the app asked, as the worker hears it."""

    def __init__(self) -> None:
        self.stop = threading.Event()
        self.detached = threading.Event()
        self.runs: queue.Queue[str] = queue.Queue()
        """The runs asked for (:data:`CHECK`, :data:`JOBS`), in order."""

    def heard(self, line: str | None) -> None:
        """A line from the app, or ``None`` when its input ended."""
        if line is None:
            if not self.detached.is_set():  # the app is gone without a word
                self.stop.set()
            return
        command = line.strip()
        if command == STOP:
            self.stop.set()
        elif command == DETACH:
            self.detached.set()
        elif command in RUNS:
            self.runs.put(command)

    def next_run(self, timeout: float | None, should_stop: Callable[[], bool]) -> str | None:
        """The next run asked for, waiting up to ``timeout`` seconds (``None``: no limit);
        ``None`` if none came or a stop was asked meanwhile."""
        deadline = None if timeout is None else time.monotonic() + timeout
        while not should_stop():
            step = WAIT_STEP if deadline is None else min(WAIT_STEP, deadline - time.monotonic())
            if step <= 0:
                return None
            try:
                return self.runs.get(timeout=step)
            except queue.Empty:
                continue
        return None


class Reporter:
    """Sends messages to the app: progress at most every :data:`PROGRESS_EVERY` seconds, nothing
    once detached, and never an error if the app is gone."""

    def __init__(
        self,
        write: Callable[[str], None],
        control: Control,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._write = write
        self._control = control
        self._clock = clock
        self._last: float | None = None

    def progress(self, report: IndexReport, current: str) -> None:
        now = self._clock()
        if self._last is not None and now - self._last < PROGRESS_EVERY:
            return
        self._last = now
        self.send(
            {
                "type": "progress",
                "checked": report.found,
                "read": report.read,
                "embedded": report.embedded,
                "left_to_embed": report.left_to_embed,
                "failed": report.failed,
                "scanned": report.pages_scanned,
                "photos_looked_at": report.photos_looked_at,
                "current": current,
            }
        )

    def send(self, message: Message) -> None:
        if self._control.detached.is_set():
            return
        with contextlib.suppress(OSError, ValueError):  # a closed pipe: the app is gone
            self._write(json.dumps(message, ensure_ascii=True))


def work(
    settings: Callable[[], Settings],
    embedder: Callable[[], Embedder],
    control: Control,
    write: Callable[[str], None],
    *,
    clock: Callable[[], float] = time.time,
    sleep: Callable[[float], None] = time.sleep,
    first: str | None = CHECK,
    on_battery: Callable[[], bool] | None = None,
) -> int:
    """Index until nothing is left to do; returns the exit code (0: done or stopped).

    ``first``: the run to do (:data:`CHECK` or :data:`JOBS`), then the worker ends. ``None``: the
    app's worker, which waits for its commands, and after each run waits up to
    ``index.worker_idle_minutes`` for the next one. ``on_battery``: whether the computer runs on
    battery (:class:`deepsearch.core.power.PowerCheck`); runs pause then, if
    ``index.pause_on_battery`` is on. ``None``: they never pause."""
    reporter = Reporter(write, control)
    db_path = settings().storage.db_path

    def should_stop() -> bool:  # a run checks the stop file itself; a wait between runs can't
        return control.stop.is_set() or run_lock.stop_requested(db_path)

    def paused() -> bool:  # the battery first: cheap, and settings() reads the file again
        return on_battery is not None and on_battery() and settings().index.pause_on_battery

    runner = _Runner(settings, reporter, should_stop, paused, clock, sleep)
    try:
        with run_lock.worker_lock(db_path, __version__):
            run_lock.clear_stop(db_path)  # asked of an earlier worker, which has ended
            return _work(settings, embedder, control, runner, first)
    except run_lock.RunLockedError:
        reporter.send({"type": "failed", "message": "Another indexing worker is running."})
        return 1


def _work(
    settings: Callable[[], Settings],
    embedder: Callable[[], Embedder],
    control: Control,
    runner: _Runner,
    first: str | None,
) -> int:
    started = settings()
    _make_database(started)
    try:
        model = embedder()
    except (ModelError, OSError) as exc:
        runner.reporter.send({"type": "failed", "message": f"Indexing couldn't start: {exc}"})
        return 1
    command = first if first is not None else control.next_run(None, runner.should_stop)
    while command is not None:
        if settings().models != started.models:  # a new worker loads the new model
            return 0
        code = runner.batch(model, command == JOBS)
        if code is not None:
            return code
        if first is not None or control.detached.is_set():
            return 0
        command = control.next_run(settings().index.worker_idle_minutes * 60, runner.should_stop)
    if runner.should_stop():
        runner.reporter.send({"type": "stopped"})
    return 0


class _Paused:
    """A run that stopped because the computer went on battery: not the end of it."""


PAUSED = _Paused()


class _Runner:
    """One run asked for, with its retries and its pauses on battery."""

    def __init__(
        self,
        settings: Callable[[], Settings],
        reporter: Reporter,
        should_stop: Callable[[], bool],
        paused: Callable[[], bool],
        clock: Callable[[], float],
        sleep: Callable[[float], None],
    ) -> None:
        self.settings = settings
        self.reporter = reporter
        self.should_stop = should_stop
        self.paused = paused
        self.clock = clock
        self.sleep = sleep

    def batch(self, model: Embedder, only_queued: bool) -> int | None:
        """``None`` once ``done`` is sent, else the exit code."""
        while True:
            if self.paused() and not self._wait_for_power():
                self.reporter.send({"type": "stopped"})
                return 0
            outcome = _run_once(
                self.settings(),
                model,
                self.reporter,
                self.should_stop,
                only_queued,
                lambda: self.should_stop() or self.paused(),
            )
            if isinstance(outcome, _Paused):
                continue  # waits for the charger above, then starts over
            if isinstance(outcome, int):
                return outcome
            report, retry_at = outcome
            wait = None if retry_at is None else retry_at - self.clock()
            if wait is None or wait > LONGEST_RETRY_WAIT:
                self.reporter.send(
                    {
                        "type": "done",
                        "summary": summary(report),
                        "checked": report.found,
                        "read": report.read,
                        "embedded": report.embedded,
                        "failed": report.failed,
                    }
                )
                return None
            if not _wait(max(wait, 0.0), self.should_stop, self.sleep):
                self.reporter.send({"type": "stopped"})
                return 0

    def _wait_for_power(self) -> bool:
        """Wait until plugged in (or the setting is turned off). ``False`` if asked to stop."""
        log.info("Indexing paused: the computer runs on battery")
        self.reporter.send({"type": "paused"})
        while self.paused():
            if not _wait(POWER_WAIT, self.should_stop, self.sleep):
                return False
        log.info("Indexing goes on")
        self.reporter.send({"type": "resumed"})
        return True


def _make_database(settings: Settings) -> None:
    """Make the database before the model loads (that takes up to a minute), so search finds an
    empty index meanwhile, not none. Errors here come back in the run."""
    with contextlib.suppress(StoreError, sqlite3.Error, OSError):
        connect(settings.storage.db_path, hebrew_prefixes=settings.search.hebrew_prefixes).close()


_image_models: dict[str, ImageEmbedder] = {}
"""The image model per name, kept between runs: its vision half stays loaded while the worker
waits for the next run, like the text model."""


def _image_model(settings: Settings) -> ImageEmbedder | None:
    """The configured image model (Phase 10), made once per worker; None when photo search is
    off. It loads (and downloads, the first time) only when a photo needs a vector."""
    if not settings.images.search:
        return None
    name = settings.images.model
    if name not in _image_models:
        model = load_image_model(settings)
        if model is None:
            return None
        _image_models[name] = model
    return _image_models[name]


_page_readers: dict[str, PageReader] = {}


def _page_reader(settings: Settings) -> PageReader | None:
    """The reader of scanned pages (Phase 12), made once per worker, like the image model."""
    if not settings.ocr.enabled:
        return None
    name = settings.ocr.model
    if name not in _page_readers:
        reader = load_page_reader(settings)
        if reader is None:
            return None
        _page_readers[name] = reader
    return _page_readers[name]


def _run_once(
    settings: Settings,
    model: Embedder,
    reporter: Reporter,
    should_stop: Callable[[], bool],
    only_queued: bool = False,
    stop_or_pause: Callable[[], bool] | None = None,
) -> int | _Paused | tuple[IndexReport, float | None]:
    """One indexing run: its report and when a locked file is due again, :data:`PAUSED` if it
    stopped for the battery, or the exit code once the end was sent."""
    roots = [Path(root).expanduser().resolve() for root in settings.index.roots]
    try:
        conn = connect(settings.storage.db_path, hebrew_prefixes=settings.search.hebrew_prefixes)
    except (StoreError, sqlite3.Error, OSError) as exc:
        reporter.send({"type": "failed", "message": f"Indexing couldn't start: {exc}"})
        return 1
    try:
        report = index_folders(
            roots,
            conn=conn,
            embedder=model,
            settings=settings,
            on_file=lambda found, report: reporter.progress(report, found.path.name),
            on_embedded=lambda path, report: reporter.progress(report, path.name),
            should_stop=stop_or_pause or should_stop,
            prune_outside_roots=True,
            only_queued=only_queued,
            image_model=_image_model(settings),
            page_reader=_page_reader(settings),
        )
        return report, jobs.next_retry_at(conn, skip=report.left)
    except IndexingStopped:
        if stop_or_pause is not None and not should_stop():
            return PAUSED
        reporter.send({"type": "stopped"})
        return 0
    except (IndexingError, ModelError, StoreError, sqlite3.Error, OSError) as exc:
        # ModelError: the network loads at the first vector, in the middle of the run.
        reporter.send({"type": "failed", "message": f"Indexing failed: {exc}"})
        return 1
    except Exception:
        log.exception("Indexing failed")
        reporter.send(
            {"type": "failed", "message": "Indexing failed unexpectedly; see the crash log."}
        )
        return 1
    finally:
        conn.close()


def _wait(seconds: float, should_stop: Callable[[], bool], sleep: Callable[[float], None]) -> bool:
    """Wait, checking for a stop request. Returns ``False`` if asked to stop."""
    waited = 0.0
    while waited < seconds:
        if should_stop():
            return False
        step = min(WAIT_STEP, seconds - waited)
        sleep(step)
        waited += step
    return not should_stop()


def _listen(lines: Iterable[str], control: Control) -> None:
    for line in lines:
        control.heard(line)
    control.heard(None)


def main() -> int:
    """``python -m deepsearch.ingest.worker``: started by the app, never by hand."""
    from deepsearch.core import crash_log, paths
    from deepsearch.core.config import ConfigError, load_settings
    from deepsearch.core.power import PowerCheck
    from deepsearch.core.priority import lower_priority
    from deepsearch.models.loader import load_embedder

    pipe = sys.stdout
    sys.stdout = sys.stderr  # a library's print() must not break the messages to the app
    crash_log.install(paths.app_dir())
    lower_priority()
    control = Control()
    threading.Thread(target=_listen, args=(sys.stdin, control), daemon=True).start()

    def write(line: str) -> None:
        pipe.write(line + "\n")
        pipe.flush()

    try:
        settings = load_settings()
    except ConfigError as exc:
        Reporter(write, control).send({"type": "failed", "message": f"Settings: {exc}"})
        return 1

    def current() -> Settings:
        """The settings as saved now: the folder list may change while the worker waits."""
        nonlocal settings
        with contextlib.suppress(ConfigError):
            settings = load_settings()
        return settings

    loaded = settings
    return work(
        current,
        lambda: load_embedder(loaded, lazy=True),
        control,
        write,
        first=None,
        on_battery=PowerCheck().on_battery,
    )


# --- the app's side ------------------------------------------------------------------------------


class Worker(Protocol):
    """A running worker, as the app sees it."""

    def messages(self) -> Iterator[Message]:
        """The worker's messages, until it ends (or is detached)."""
        ...

    def send(self, command: str) -> None: ...

    def wait(self, timeout: float | None) -> bool:
        """Wait for the end; returns whether it ended."""
        ...

    def kill(self) -> None: ...


class WorkerProcess:
    """The worker in a process of its own (the app). ``env``: the environment it starts with
    (the app's, by default), so it reads the same settings. ``command``: what to run instead of
    the worker (tests)."""

    def __init__(
        self, env: Mapping[str, str] | None = None, command: Sequence[str] | None = None
    ) -> None:
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        self._process = subprocess.Popen(  # our own module, run by our own Python
            list(command) if command is not None else [console_python(), "-m", MODULE],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=dict(env) if env is not None else None,
            text=True,
            encoding="ascii",
            errors="replace",
            creationflags=flags,
        )

    def messages(self) -> Iterator[Message]:
        stdout = self._process.stdout
        if stdout is None:
            return
        try:
            for line in stdout:
                message = _parse(line)
                if message is not None:
                    yield message
        except OSError, ValueError:  # closed: detached
            return

    def send(self, command: str) -> None:
        stdin = self._process.stdin
        if stdin is None:
            return
        with contextlib.suppress(OSError, ValueError):  # it has ended
            stdin.write(command + "\n")
            stdin.flush()

    def wait(self, timeout: float | None) -> bool:
        try:
            self._process.wait(timeout)
        except subprocess.TimeoutExpired:
            return False
        return True

    def kill(self) -> None:
        """End it now. On Windows the whole tree: a virtual environment's ``python.exe`` only
        starts the real Python as its child."""
        if sys.platform == "win32" and self._process.poll() is None:
            done = subprocess.run(  # taskkill is part of Windows
                ["taskkill", "/T", "/F", "/PID", str(self._process.pid)],
                capture_output=True,
                check=False,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            if done.returncode == 0:
                return
        with contextlib.suppress(OSError):
            self._process.kill()


class WorkerThread:
    """The worker's code on a thread of this process, with the given model: same messages, same
    commands (tests, and anything that already holds a model)."""

    def __init__(
        self,
        settings: Callable[[], Settings],
        embedder: Callable[[], Embedder],
        on_battery: Callable[[], bool] | None = None,
    ) -> None:
        self._control = Control()
        self._out: queue.Queue[str | None] = queue.Queue()
        self._on_battery = on_battery
        self._thread = threading.Thread(
            target=self._run, args=(settings, embedder), name="deepsearch-worker", daemon=True
        )
        self._thread.start()

    def _run(self, settings: Callable[[], Settings], embedder: Callable[[], Embedder]) -> None:
        try:
            work(
                settings,
                embedder,
                self._control,
                self._out.put,
                first=None,
                on_battery=self._on_battery,
            )
        except Exception:
            log.exception("Indexing failed")
        finally:
            self._out.put(None)

    def messages(self) -> Iterator[Message]:
        while (line := self._out.get()) is not None:
            message = _parse(line)
            if message is not None:
                yield message

    def send(self, command: str) -> None:
        self._control.heard(command)

    def wait(self, timeout: float | None) -> bool:
        self._thread.join(timeout)
        return not self._thread.is_alive()

    def kill(self) -> None:
        self._control.stop.set()  # a thread can't be killed: it stops after the current file


def _parse(line: str) -> Message | None:
    """A message from the worker, or ``None`` for anything else on its output."""
    try:
        parsed: object = json.loads(line)
    except ValueError:
        return None
    if not isinstance(parsed, dict):
        return None
    message: Message = {str(key): value for key, value in parsed.items()}  # pyright: ignore[reportUnknownVariableType]
    return message if "type" in message else None


def console_python(executable: str = sys.executable) -> str:
    """The Python to start the worker with: ``python.exe`` next to ``pythonw.exe`` if the app
    runs on the latter (the desktop icon), as a windowless Python may get no standard streams."""
    path = Path(executable)
    if path.stem.lower() == "pythonw":
        console = path.with_name("python" + path.suffix)
        if console.exists():
            return str(console)
    return executable


def worker_env(config_file: Path | None) -> dict[str, str]:
    """The app's environment, naming the config file the app saves to, so the worker reads the
    same settings, folder changes included."""
    env = dict(os.environ)
    if config_file is not None and config_file.exists():
        env["DEEPSEARCH_CONFIG"] = str(config_file)
    return env


if __name__ == "__main__":
    sys.exit(main())
