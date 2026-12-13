"""One indexing run per index at a time, across processes: ``deepsearch index`` in a terminal and
the desktop app's background run must never write the same index together (both rewrite the
vector index file, so one would lose the other's work).

The lock is an operating-system lock on a small file next to the database
(``deepsearch.db.indexing``). The system frees it when the process ends, even after a crash, so a
stale lock can't block the next run. The file itself may stay; it holds nothing.
"""

import sys
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

LOCK_SUFFIX = ".indexing"


class RunLockedError(Exception):
    """Another indexing run holds the lock."""


def lock_path(db_path: Path) -> Path:
    return db_path.with_name(db_path.name + LOCK_SUFFIX)


@contextmanager
def run_lock(db_path: Path) -> Generator[None]:
    """Hold the index's run lock while the block runs; raise :class:`RunLockedError` at once if
    another run (this process or another) holds it."""
    path = lock_path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = path.open("a+b")
    try:
        handle.seek(0)
        try:
            _lock(handle.fileno())
        except OSError as exc:
            raise RunLockedError(f"Another indexing run is using {db_path}.") from exc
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
