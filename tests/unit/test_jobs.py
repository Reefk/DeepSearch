"""The indexing queue (store/jobs.py, ADR-023): order, merged events, retries."""

import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from deepsearch.store import jobs
from deepsearch.store.db import connect
from deepsearch.store.jobs import RETRY_WAITS, Action, NewJob, Priority


@pytest.fixture
def db(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    conn = connect(tmp_path / "index.db")
    yield conn
    conn.close()


class Clock:
    def __init__(self) -> None:
        self.now = 1_000.0

    def __call__(self) -> float:
        return self.now


def job(
    path: str,
    priority: Priority = Priority.OTHER,
    size: int = 10,
    *,
    action: Action = Action.CHECK,
    from_path: str | None = None,
) -> NewJob:
    return NewJob(path, priority, size, action, from_path)


def paths_in_order(conn: sqlite3.Connection) -> list[str]:
    found: list[str] = []
    while (next_one := jobs.next_job(conn)) is not None:
        found.append(next_one.path)
        jobs.done(conn, next_one)
    return found


def test_jobs_come_by_priority_then_smallest_then_oldest(db: sqlite3.Connection) -> None:
    jobs.add(
        db,
        [
            job("C:/me/big-old.txt", Priority.OTHER, 900),
            job("C:/me/small-old.txt", Priority.OTHER, 5),
            job("C:/me/recent.txt", Priority.RECENT, 500),
            job("C:/me/just-saved.txt", Priority.WATCHER, 10_000),
            job("C:/me/small-old-2.txt", Priority.OTHER, 5),
            job("C:/me/Documents/old.txt", Priority.USER_FOLDER, 700),
        ],
    )

    assert paths_in_order(db) == [
        "C:/me/just-saved.txt",
        "C:/me/recent.txt",
        "C:/me/Documents/old.txt",
        "C:/me/small-old.txt",
        "C:/me/small-old-2.txt",
        "C:/me/big-old.txt",
    ]


def test_two_events_on_one_path_are_one_job_with_the_higher_priority(
    db: sqlite3.Connection,
) -> None:
    jobs.add(db, [job("C:/me/a.txt", Priority.OTHER, 10)])
    jobs.add(db, [job("C:/me/a.txt", Priority.WATCHER, 12)])
    jobs.add(db, [job("C:/me/a.txt", Priority.RECENT, 14)])

    assert jobs.count(db) == 1
    queued = jobs.next_job(db)
    assert queued is not None
    assert (queued.priority, queued.size) == (Priority.WATCHER, 14)


def test_read_wins_over_check_and_a_move_keeps_its_old_path(db: sqlite3.Connection) -> None:
    jobs.add(db, [job("C:/me/b.txt", action=Action.READ)])
    jobs.add(db, [job("C:/me/b.txt", from_path="C:/me/a.txt")])
    jobs.add(db, [job("C:/me/b.txt")])

    queued = jobs.next_job(db)
    assert queued is not None
    assert queued.action is Action.READ
    assert queued.from_path == "C:/me/a.txt"


def test_a_job_queued_again_while_it_ran_stays_for_one_more_look(db: sqlite3.Connection) -> None:
    jobs.add(db, [job("C:/me/a.txt")])
    running = jobs.next_job(db)
    assert running is not None

    jobs.add(db, [job("C:/me/a.txt")])  # saved again while the worker read it
    jobs.done(db, running)

    again = jobs.next_job(db)
    assert again is not None and again.path == "C:/me/a.txt"
    jobs.done(db, again)
    assert jobs.count(db) == 0


def test_a_failed_try_waits_longer_each_time_then_gives_up(db: sqlite3.Connection) -> None:
    clock = Clock()
    jobs.add(db, [job("C:/me/locked.docx")])

    for wait in RETRY_WAITS:
        current = jobs.next_job(db, clock=clock)
        assert current is not None
        assert jobs.retry_later(db, current, "locked", clock=clock) is True
        assert jobs.next_job(db, clock=clock) is None  # waiting
        assert jobs.next_retry_at(db) == clock.now + wait
        clock.now += wait

    last = jobs.next_job(db, clock=clock)
    assert last is not None and last.attempts == len(RETRY_WAITS)
    assert jobs.retry_later(db, last, "still locked", clock=clock) is False
    assert jobs.count(db) == 0


def test_a_new_event_keeps_a_retry_s_wait(db: sqlite3.Connection) -> None:
    clock = Clock()
    jobs.add(db, [job("C:/me/locked.docx")])
    current = jobs.next_job(db, clock=clock)
    assert current is not None
    jobs.retry_later(db, current, "locked", clock=clock)

    jobs.add(db, [job("C:/me/locked.docx", Priority.WATCHER)])

    assert jobs.next_job(db, clock=clock) is None


def test_an_empty_queue(db: sqlite3.Connection) -> None:
    assert jobs.next_job(db) is None
    assert jobs.count(db) == 0
    assert jobs.next_retry_at(db) is None


def test_jobs_left_for_later_are_skipped(db: sqlite3.Connection) -> None:
    jobs.add(db, [job("E:/usb/a.txt", size=1), job("C:/me/b.txt", size=2)])
    first = jobs.next_job(db)
    assert first is not None and first.path == "E:/usb/a.txt"

    second = jobs.next_job(db, skip={first.id})

    assert second is not None and second.path == "C:/me/b.txt"


def test_a_retry_left_for_later_isnt_the_next_one_due(db: sqlite3.Connection) -> None:
    jobs.add(db, [job("/left.txt"), job("/soon.txt")])
    left, soon = (int(row[0]) for row in db.execute("SELECT id FROM jobs ORDER BY path"))
    db.execute("UPDATE jobs SET not_before = 5 WHERE id = ?", (left,))
    assert jobs.next_retry_at(db, skip={left}) is None

    db.execute("UPDATE jobs SET not_before = 90 WHERE id = ?", (soon,))

    assert jobs.next_retry_at(db, skip={left}) == 90
    assert jobs.next_retry_at(db) == 5
