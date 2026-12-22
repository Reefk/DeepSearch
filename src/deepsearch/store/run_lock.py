"""One indexing run per index at a time, across processes: ``deepsearch index`` in a terminal and
the desktop app's background run must never write the same index together (both rewrite the
vector index file, so one would lose the other's work).

The lock is an operating-system lock on a small file next to the database
(``deepsearch.db.indexing``). The system frees it when the process ends, even after a crash, so a
stale lock can't block the next run. The file itself may stay; it holds nothing.

The indexing worker (``ingest/worker.py``) also holds a lock of its own (``deepsearch.db.worker``)
for its whole life, waits between runs included, so an app can tell that a worker it didn't start
is still at work. Such a run is asked to stop with a *stop file* (``deepsearch.db.stop``): every
run looks for it after each file (ADR-023, amended 2026-12-15).

A worker also writes its DeepSearch version next to its lock (``deepsearch.db.worker-version``), so
an updated app can tell that the worker still at work is of an older version, and replace it.
"""

import contextlib
import sys
import time
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

LOCK_SUFFIX = ".indexing"
WORKER_SUFFIX = ".worker"
VERSION_SUFFIX = ".worker-version"
STOP_SUFFIX = ".stop"
TAKE_WAIT = 0.5
"""Seconds a run tries to take its lock: :func:`busy` may hold it for a moment."""
TAKE_STEP = 0.02


class RunLockedError(Exception):
    """Another indexing run holds the lock."""


def lock_path(db_path: Path) -> Path:
    return db_path.with_name(db_path.name + LOCK_SUFFIX)


def worker_lock_path(db_path: Path) -> Path:
    return db_path.with_name(db_path.name + WORKER_SUFFIX)


def stop_path(db_path: Path) -> Path:
    """The file that asks the index's run to stop, whichever process runs it."""
    return db_path.with_name(db_path.name + STOP_SUFFIX)


def request_stop(db_path: Path) -> None:
    path = stop_path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()


def clear_stop(db_path: Path) -> None:
    """Forget a stop asked of an earlier run or worker. Only for the holder of a lock."""
    stop_path(db_path).unlink(missing_ok=True)


def stop_requested(db_path: Path) -> bool:
    return stop_path(db_path).exists()


def busy(db_path: Path) -> bool:
    """Whether a run or a worker holds this index (in any process). It takes each lock for a
    moment to find out; a run that starts in that moment waits for it (:data:`TAKE_WAIT`)."""
    return _held(lock_path(db_path)) or _held(worker_lock_path(db_path))


def running(db_path: Path) -> bool:
    """Whether a run holds this index: :func:`busy` without a worker waiting for work."""
    return _held(lock_path(db_path))


def worker_running(db_path: Path) -> bool:
    """Whether a worker is alive (in any process), at work or waiting."""
    return _held(worker_lock_path(db_path))


def _version_path(db_path: Path) -> Path:
    return db_path.with_name(db_path.name + VERSION_SUFFIX)


def worker_version(db_path: Path) -> str | None:
    """The version of the worker holding the lock; ``None`` if it wrote none (up to v0.11.1)."""
    try:
        return _version_path(db_path).read_text(encoding="utf-8").strip() or None
    except (OSError, UnicodeDecodeError):
        return None


def _held(path: Path) -> bool:
    if not path.exists():
        return False
    try:
        with _locked(path, wait=0.0):
            pass
    except RunLockedError:
        return True
    return False


@contextmanager
def run_lock(db_path: Path) -> Generator[None]:
    """Hold the index's run lock while the block runs; raise :class:`RunLockedError` if another
    run (this process or another) holds it."""
    with _locked(lock_path(db_path), f"Another indexing run is using {db_path}."):
        yield


@contextmanager
def worker_lock(db_path: Path, version: str = "") -> Generator[None]:
    """Hold the index's worker lock (see the module docstring); raise :class:`RunLockedError` if
    another worker holds it. ``version``: this worker's, for :func:`worker_version`."""
    with _locked(worker_lock_path(db_path), f"Another indexing worker is using {db_path}."):
        noted = _version_path(db_path)
        with contextlib.suppress(OSError):  # without it, a later app takes this worker for old
            noted.write_text(version, encoding="utf-8")
        try:
            yield
        finally:
            with contextlib.suppress(OSError):
                noted.unlink(missing_ok=True)


@contextmanager
def _locked(path: Path, message: str = "", wait: float = TAKE_WAIT) -> Generator[None]:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = path.open("a+b")
    try:
        deadline = time.monotonic() + wait
        while True:
            handle.seek(0)
            try:
                _lock(handle.fileno())
                break
            except OSError as exc:
                if time.monotonic() >= deadline:
                    raise RunLockedError(message) from exc
                time.sleep(TAKE_STEP)
        try:
            yield
        finally:
            handle.seek(0)
            _unlock(handle.fileno())
    finally:
        handle.close()


if sys.platform == "win32":
    import msvcrt

    def _lock(fd: int) -> None:
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)  # one byte, don't wait

    def _unlock(fd: int) -> None:
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _lock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _unlock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_UN)
