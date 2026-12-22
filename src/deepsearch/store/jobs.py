"""The indexing queue (ADR-023): the paths the worker has to look at, in the ``jobs`` table.

A job only names a path; the worker compares the disk with the index and does what is needed.
Running a job twice is harmless, so there is one job per path: a second event on a path merges
into the job already queued (the higher priority wins, and ``read`` wins over ``check``).

Order: lowest ``priority`` first (:class:`Priority`), then the smallest file, then the oldest
job. A job that failed for a passing reason (the file is locked by the program that has it open)
waits before its next try (:data:`RETRY_WAITS`); after the last one the caller records the file as
failed.

Embedding is not a job: the ``pending`` files are that queue (``store/catalog.py``).
"""

import sqlite3
import time
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import IntEnum, StrEnum

from deepsearch.store.db import transaction

RETRY_WAITS = (3.0, 30.0, 300.0)
"""Seconds to wait before each retry of a job that failed for a passing reason: the first try and
these three retries, then the file is recorded as failed."""


class Action(StrEnum):
    CHECK = "check"
    """Compare the disk with the index and bring the index up to date."""
    READ = "read"
    """Read the file again even if it looks unchanged: a cap on stored text or chunks changed."""


class Priority(IntEnum):
    WATCHER = 0
    """The watcher saw it change: the user just saved it."""
    RECENT = 1
    """The check scan found it, changed lately."""
    USER_FOLDER = 2
    """In the user's Documents or Desktop folder: where most of their own files are."""
    OTHER = 3


@dataclass(frozen=True, slots=True)
class NewJob:
    path: str
    priority: Priority
    size: int
    action: Action = Action.CHECK
    from_path: str | None = None
    """For a move the watcher saw: the old path."""


@dataclass(frozen=True, slots=True)
class Job:
    id: int
    path: str
    action: Action
    from_path: str | None
    priority: Priority
    size: int
    attempts: int
    revision: int
    """Changes each time an event merges into the job (:func:`done` keeps it then)."""


def add(conn: sqlite3.Connection, jobs: Iterable[NewJob], *, now: datetime | None = None) -> None:
    """Queue these jobs, in one transaction. A path already queued keeps one job: the higher
    priority, ``read`` over ``check``, the newest size and move. A retry's wait is kept, so a
    locked file isn't tried again at once."""
    created_at = (now or datetime.now(UTC)).isoformat(timespec="seconds")
    with transaction(conn):
        conn.executemany(
            "INSERT INTO jobs (path, action, from_path, priority, size, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?)"
            " ON CONFLICT (path) DO UPDATE SET"
            "  action = CASE WHEN jobs.action = 'read' THEN 'read' ELSE excluded.action END,"
            "  from_path = COALESCE(excluded.from_path, jobs.from_path),"
            "  priority = MIN(jobs.priority, excluded.priority),"
            "  size = excluded.size,"
            "  revision = jobs.revision + 1",
            [
                (job.path, job.action.value, job.from_path, int(job.priority), job.size, created_at)
                for job in jobs
            ],
        )


def next_job(
    conn: sqlite3.Connection,
    *,
    clock: Callable[[], float] = time.time,
    skip: Collection[int] = (),
) -> Job | None:
    """The job to do now, or ``None`` if there is none (or all are waiting to be retried).
    ``skip``: ids of jobs left for later (a drive that isn't plugged in, say)."""
    left = sorted(skip)
    row = conn.execute(
        "SELECT id, path, action, from_path, priority, size, attempts, revision FROM jobs"
        " WHERE (not_before IS NULL OR not_before <= ?)"
        f" AND id NOT IN ({', '.join('?' * len(left))})"
        " ORDER BY priority, size, id LIMIT 1",
        (clock(), *left),
    ).fetchone()
    if row is None:
        return None
    return Job(
        id=int(row[0]),
        path=str(row[1]),
        action=Action(row[2]),
        from_path=row[3],
        priority=Priority(row[4]),
        size=int(row[5]),
        attempts=int(row[6]),
        revision=int(row[7]),
    )


def done(conn: sqlite3.Connection, job: Job) -> None:
    """Remove a finished job. If the path was queued again while the job ran (a new event merged
    into it), the job stays for one more look."""
    conn.execute("DELETE FROM jobs WHERE id = ? AND revision = ?", (job.id, job.revision))


def retry_later(
    conn: sqlite3.Connection, job: Job, error: str, *, clock: Callable[[], float] = time.time
) -> bool:
    """Count a failed try for a passing reason. Returns ``True`` if the job will be tried again
    (it waits first); ``False`` if that was the last try: the job is removed and the caller
    records the file as failed."""
    attempts = job.attempts + 1
    if attempts > len(RETRY_WAITS):
        conn.execute("DELETE FROM jobs WHERE id = ?", (job.id,))
        return False
    conn.execute(
        "UPDATE jobs SET attempts = ?, not_before = ?, last_error = ? WHERE id = ?",
        (attempts, clock() + RETRY_WAITS[attempts - 1], error, job.id),
    )
    return True


def count(conn: sqlite3.Connection) -> int:
    """Jobs left, including those waiting to be retried."""
    return int(conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0])


def next_retry_at(conn: sqlite3.Connection, *, skip: Collection[int] = ()) -> float | None:
    """When the soonest waiting job can be tried (Unix seconds), or ``None`` if none waits.
    ``skip``: ids of jobs a run left for later (their drive isn't plugged in, or their folder was
    taken off the list). Trying again now wouldn't help them, however long ago they were due."""
    rows = conn.execute("SELECT id, not_before FROM jobs WHERE not_before IS NOT NULL")
    return min((float(due) for job_id, due in rows if int(job_id) not in skip), default=None)
