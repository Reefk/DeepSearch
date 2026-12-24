"""Indexing in the background, for the app's Settings page (owner, 2026-12-13): a folder is
added, and its files are indexed while search keeps working.

Since ADR-023 (amended 2026-12-15) a run is an indexing *worker* (``ingest/worker.py``): in the
app a process of its own, at background priority, which frees its model's memory when it ends; a
crash there can't take search down. The :class:`Indexer` starts it, follows its progress through
the pipe, and asks it to stop. If the folders change during a run, one more run follows it.
A run is either a check of every folder or, for the watcher, the queued files only (ADR-023
step 5). A worker that is done waits a little for the next run with its model loaded
(``index.worker_idle_minutes``); this indexer gives it the next run if it is still there.

When the user quits the app during a run, the app asks whether to stop it or let it finish:
:meth:`Indexer.detach` lets it go on alone. An app started later sees that worker (or a
``deepsearch index`` in a terminal) by its lock: the page says indexing runs in the background,
with the files left counted from the database, and Stop asks it to stop with the stop file.
A worker of an *older version* (the app was updated meanwhile) is replaced instead: it is asked to
stop, which saves its work, and this indexer's run goes on from there.

Progress keeps the current file's name in memory for the Settings page, which only the user sees;
it's never logged.
"""

import contextlib
import logging
import sqlite3
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal

from deepsearch import __version__
from deepsearch.core.config import Settings
from deepsearch.ingest.worker import (
    CHECK,
    DETACH,
    JOBS,
    STOP,
    STOPPED_MESSAGE,
    Message,
    Worker,
    WorkerThread,
)
from deepsearch.models.embedder import Embedder
from deepsearch.store import reading, run_lock, share
from deepsearch.store.db import connect
from deepsearch.store.share import Share

log = logging.getLogger(__name__)

State = Literal[
    "idle",
    "running",
    "background",
    "stopping",
    "done",
    "stopped",
    "failed",
    "model",
    "model_failed",
]
"""``model`` and ``model_failed``: the model is being downloaded or loaded, or that failed (a
first run, ADR-025); :meth:`deepsearch.api.library.Library.progress` shows them."""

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
    left_to_embed: int | None = None
    """``IndexReport.left_to_embed``: keeps the bar moving between two saves."""
    failed: int = 0
    scanned: int = 0
    """Scanned pages read so far, the last part of a run: the other numbers stand still then."""
    photos_looked_at: int = 0
    """Photos looked at for text so far: the very last part of a run."""
    current: str = ""
    """The name of the file just done (shown to the user only)."""
    left: int | None = None
    """A run of another process (state ``background``): files still to do, if known."""
    message: str = ""
    """After a run: what it did, or why it failed, in plain words."""
    finished_at: float | None = None
    model_done: int = 0
    """State ``model``: bytes of the model downloaded so far."""
    model_total: int = 0
    """State ``model``: bytes to download in all (0: not known yet, or loading)."""
    model_loading: bool = False
    """State ``model``: downloaded, now loading."""
    paused: bool = False
    """State ``running``: waiting for the charger (``index.pause_on_battery``)."""

    @property
    def active(self) -> bool:
        return self.state in ("running", "background", "stopping", "model")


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
        wait_for_model: Callable[[Callable[[], bool]], str | None] | None = None,
    ) -> None:
        """``wait_for_model``: on a first run, blocks until the model is downloaded (``None``)
        or says why it can't be (:meth:`deepsearch.api.model_setup.ModelSetup.wait`); a run's
        worker starts only after it."""
        if start_worker is None and embedder is None:
            raise ValueError("give start_worker or embedder")
        self._settings = settings
        self._wait_for_model = wait_for_model
        self._start_worker = start_worker
        self._embedder = embedder
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._worker: Worker | None = None
        self._own = False
        """A run of this indexer goes on (its thread may be between two workers)."""
        self._stopping = False
        self._detached = False
        self._again: str | None = None
        """The run to do once this one ends (:data:`CHECK` or :data:`JOBS`), if any."""
        self._idle: _Idle | None = None
        """This indexer's worker between runs, waiting for the next (ADR-023 step 5)."""
        self._progress = Progress()

    @property
    def running(self) -> bool:
        """Whether a run goes on: this indexer's, or another process's on the same index."""
        with self._lock:
            if self._own:
                return True
        return self._busy_elsewhere()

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

    def start(self, *, again: bool = True, only_queued: bool = False) -> bool:
        """Start a run: of every folder, or with ``only_queued`` of the queued jobs only (the
        watcher's). If one is running, another follows it (the folders may have changed), unless
        ``again`` is false (a scheduled check: the run going on checks everything); returns
        ``False`` then."""
        run = JOBS if only_queued else CHECK
        with self._lock:
            if self._detached:
                return False
            if self._own:
                self._queue_again(run, again)
                return False
        # A run of another process: this one may follow it. An older version's: _follow ends it.
        if self._busy_elsewhere() and not self._outdated_worker():
            left = self._files_left()
            with self._lock:
                self._queue_again(run, again)
                self._progress = Progress(state="background", left=left)
            return False
        with self._lock:
            if self._own:  # started on another thread meanwhile
                self._queue_again(run, again)
                return False
            self._own = True
            self._stopping = False
            self._again = None
            self._progress = Progress(state="running")
            self._thread = threading.Thread(
                target=self._run, args=(run,), name="deepsearch-indexer", daemon=True
            )
            self._thread.start()
            return True

    def _queue_again(self, run: str, again: bool) -> None:
        """Remember a run to do after this one (the lock is held): a check covers the jobs."""
        if again and self._again != CHECK:
            self._again = run

    def stop(self, timeout: float | None = None) -> bool:
        """Ask the run to stop after the current file; wait up to ``timeout`` seconds (``None``:
        don't wait). A worker of this indexer still at work then is ended: the files it has done
        are saved, and the next run repairs the rest. Returns whether no run goes on any more."""
        with self._lock:
            self._again = None
            if self._detached:  # the user let it finish (Quit): leave it be
                return True
            thread = self._thread if self._own else None
            worker = self._worker
            idle = None
            if thread is None:  # its worker waits between runs: it ends now
                idle, self._idle = self._idle, None
            if thread is not None:
                self._stopping = True
                self._progress = replace(self._progress, state="stopping")
        if idle is not None:
            idle.end(timeout)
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
            self._forget_reading()
        if thread.is_alive():
            return False
        if self._outdated_worker():  # the run was still waiting for it to end
            return self._stop_elsewhere(timeout)
        return True

    def _forget_reading(self) -> None:
        """A worker ended by us was slow, not broken: its file isn't to blame."""
        path = self._db_path()
        if not path.exists():
            return
        try:
            conn = connect(path)
            try:
                reading.forget_all(conn)
            finally:
                conn.close()
        except sqlite3.Error as exc:
            log.warning("Can't clear the marks of the ended worker: %s", exc)

    def detach(self) -> bool:
        """The user quits and lets the run finish: its worker goes on alone, and this indexer
        lets it be. Returns ``False`` if no run of this indexer goes on."""
        with self._lock:
            if not self._own:
                return False
            self._detached = True
            self._again = None
            worker = self._worker
        if worker is not None:  # else the worker starting now hears it first (_follow)
            worker.send(DETACH)
        return True

    # --- the indexer's thread --------------------------------------------------------------------

    def _run(self, run: str) -> None:
        while True:
            final = self._follow(run)
            with self._lock:
                self._worker = None
                if self._detached:
                    return
                if self._again is not None and not self._stopping:
                    run, self._again = self._again, None
                    self._progress = Progress(state="running")
                    continue
                self._progress = replace(final, finished_at=time.time())
                self._own = False
                return

    def _follow(self, run: str) -> Progress:
        """Have a worker do ``run`` and follow it to the run's end: the run's last progress. The
        worker waiting since the last run does it if it is still there; else a new one starts.
        A worker that is done stays, waiting for the next run (``index.worker_idle_minutes``)."""
        if not self._replace_outdated():  # stopping: the page says so until the old one has
            return Progress(state="stopping")
        if self._wait_for_model is not None:
            problem = self._wait_for_model(self._is_stopping)
            if problem is not None:
                return Progress(state="failed", message=problem)
            if self._is_stopping():
                return replace(self._progress, state="stopped", message=STOPPED_MESSAGE)
        with self._lock:
            idle, self._idle = self._idle, None
        if idle is not None and idle.worker.wait(0):  # it has ended meanwhile
            idle = None
        if idle is None:
            try:
                started = self._new_worker()
            except OSError as exc:
                return Progress(state="failed", message=f"Indexing couldn't start: {exc}")
        else:
            started = idle
        with self._lock:
            self._worker = started.worker
            stopping, detached = self._stopping, self._detached
        if stopping:  # asked while the worker started
            started.worker.send(STOP)
        else:
            started.worker.send(run)
            if detached:  # let go while the worker started
                started.worker.send(DETACH)
        end: Message | None = None
        heard = False
        for message in started.messages:
            heard = True
            kind = message.get("type")
            if kind == "progress":
                self._on_progress(message)
            elif kind in ("paused", "resumed"):
                with self._lock:
                    self._progress = replace(self._progress, paused=kind == "paused", current="")
            elif kind in ("done", "stopped", "failed"):
                end = message
                break
        if not heard and idle is not None:  # it ended just as the run was asked: a new one
            started.worker.wait(KILL_WAIT)  # lets go of the worker lock
            return self._follow(run)
        with self._lock:
            if self._detached:
                return self._progress
        if end is not None and end.get("type") == "done" and not started.worker.wait(0):
            with self._lock:
                self._idle = started
        else:
            started.worker.wait(KILL_WAIT)
        return self._ending(end)

    def _new_worker(self) -> _Idle:
        if self._start_worker is not None:
            worker = self._start_worker()
        else:
            assert self._embedder is not None
            worker = WorkerThread(self._settings, self._embedder)
        return _Idle(worker, worker.messages())

    def _on_progress(self, message: Message) -> None:
        with self._lock:
            self._progress = replace(
                self._progress,
                checked=_number(message, "checked"),
                read=_number(message, "read"),
                embedded=_number(message, "embedded"),
                left_to_embed=None
                if message.get("left_to_embed") is None
                else _number(message, "left_to_embed"),
                failed=_number(message, "failed"),
                scanned=_number(message, "scanned"),
                photos_looked_at=_number(message, "photos_looked_at"),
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
            return replace(
                now, state="stopped", current="", left_to_embed=None, message=STOPPED_MESSAGE
            )
        log.error("The indexing worker ended without a word")
        return Progress(state="failed", message=UNEXPECTED)

    def _is_stopping(self) -> bool:
        with self._lock:
            return self._stopping

    def _current_worker(self) -> Worker | None:
        with self._lock:
            return self._worker

    # --- runs of other processes -----------------------------------------------------------------

    def _busy_elsewhere(self) -> bool:
        """Whether a run of another process holds this index. This indexer's own worker, waiting
        between runs, holds the worker lock: then only a run counts."""
        with self._lock:
            idle = self._idle
        if idle is not None and not idle.worker.wait(0):
            return run_lock.running(self._db_path())
        return run_lock.busy(self._db_path())

    def _outdated_worker(self) -> bool:
        """Whether a worker of an older DeepSearch version, left to finish, holds this index."""
        with self._lock:
            if self._idle is not None:  # the worker is this indexer's own
                return False
        db_path = self._db_path()
        if not run_lock.worker_running(db_path):
            return False
        version = run_lock.worker_version(db_path)
        return version is None or _release(version) < _release(__version__)

    def _replace_outdated(self) -> bool:
        """Ask an older version's worker to stop, and wait until it has: it finishes the file it
        is at. Without this, an update has no effect on indexing until the old worker is done.
        Returns ``False`` if this indexer was asked to stop before that."""
        if not self._outdated_worker():
            return True
        log.info("Indexing by an older version goes on: asking it to stop, to go on from there")
        db_path = self._db_path()
        while run_lock.worker_running(db_path):
            if self._is_stopping():
                return False
            if not run_lock.stop_requested(db_path):  # a run that just started forgets it
                run_lock.request_stop(db_path)
            time.sleep(POLL)
        return True

    def _look_elsewhere(self, now: Progress) -> Progress:
        """``now``, or what a run of another process does on this index."""
        if self._busy_elsewhere():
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
            follow = self._again is not None and not seen.active
        if follow:  # the folders changed while the other run went on
            with self._lock:
                run, self._again = self._again, None
            self.start(only_queued=run == JOBS)
            return self.progress()
        return seen

    def _stop_elsewhere(self, timeout: float | None) -> bool:
        db_path = self._db_path()
        if not self._busy_elsewhere():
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

    def share(self) -> Share | None:
        """How many of the files are fully indexed, from the database (read only); ``None``
        without one."""
        settings, db_path = self._settings(), self._db_path()
        if not db_path.exists():
            return None
        try:
            with contextlib.closing(
                sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True, timeout=1)
            ) as conn:
                ocr = settings.ocr
                return share.read(
                    conn,
                    scans=ocr.enabled,
                    photos=settings.images.search,
                    photo_text=ocr.enabled and ocr.photos,
                    left_to_embed=self.progress().left_to_embed,
                )
        except sqlite3.Error:  # an index of an older version, before its first run
            return None

    def _db_path(self) -> Path:
        return self._settings().storage.db_path


@dataclass
class _Idle:
    """A worker and its messages, read one run at a time."""

    worker: Worker
    messages: Iterator[Message]

    def end(self, timeout: float | None) -> None:
        """Ask it to end; wait up to ``timeout`` seconds (``None``: don't wait), then end it."""
        self.worker.send(STOP)
        if timeout is not None and not self.worker.wait(timeout):
            self.worker.kill()


def _release(version: str) -> tuple[int, ...]:
    """``"0.11.1"`` as numbers, to compare; the parts that aren't numbers are left out."""
    return tuple(int(part) for part in version.split(".") if part.isdecimal())


def _number(message: Message, key: str) -> int:
    value = message.get(key, 0)
    return value if isinstance(value, int) else 0
