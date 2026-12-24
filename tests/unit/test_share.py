"""The green bar's number: how many files are fully indexed (store/share.py)."""

import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from deepsearch.store import scans, share
from deepsearch.store.db import connect
from deepsearch.store.share import Share


@pytest.fixture
def conn(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    connection = connect(tmp_path / "index.db")
    yield connection
    connection.close()


def add(conn: sqlite3.Connection, name: str, status: str = "indexed") -> int:
    """A file with a content of its own; the content's id."""
    content = conn.execute("INSERT INTO contents (hash) VALUES (?)", (name,)).lastrowid
    conn.execute(
        "INSERT INTO files (path, ext, category, size, mtime_ns, status, content_id)"
        " VALUES (?, ?, 'document', 1, 1, ?, ?)",
        (name, name.rsplit(".")[-1], status, content),
    )
    return int(content or 0)


def queue(conn: sqlite3.Connection, name: str) -> None:
    conn.execute(
        "INSERT INTO jobs (path, action, priority, size, created_at)"
        " VALUES (?, 'check', 1, 1, '2026-12-23')",
        (name,),
    )


def test_an_empty_index_is_zero(conn: sqlite3.Connection) -> None:
    empty = share.read(conn, scans=True, photos=True)

    assert empty == Share(0, 0)
    assert empty.percent == 0


def test_the_last_files_are_counted_when_the_bar_is_too_coarse_to_move() -> None:
    assert Share(26_243, 26_273).last_few == 30
    assert Share(98, 100).last_few == 0  # the bar still moves
    assert Share(100, 100).last_few == 0


def test_files_with_nothing_left_to_do_count_as_done(conn: sqlite3.Connection) -> None:
    for name, status in (("a.txt", "indexed"), ("b.txt", "empty"), ("c.txt", "failed")):
        add(conn, name, status)
    add(conn, "d.zip", "name_only")
    add(conn, "e.txt", "pending")

    assert share.read(conn, scans=True, photos=True) == Share(4, 5)


def test_a_queued_file_waits_and_a_new_one_joins_the_total(conn: sqlite3.Connection) -> None:
    add(conn, "a.txt")
    add(conn, "changed.txt", "pending")
    queue(conn, "changed.txt")  # waits for two reasons: counted once
    queue(conn, "new.txt")

    assert share.read(conn, scans=True, photos=True) == Share(1, 3)


def test_a_pdf_waits_until_its_pages_were_looked_at(conn: sqlite3.Connection) -> None:
    content = add(conn, "a.pdf")

    assert share.read(conn, scans=True, photos=True) == Share(0, 1)
    assert share.read(conn, scans=False, photos=True) == Share(1, 1)  # reading scans is off

    scans.finish(conn, content, "reader")
    assert share.read(conn, scans=True, photos=True) == Share(1, 1)


def test_photos_wait_for_their_vectors_only_when_photo_search_is_on(
    conn: sqlite3.Connection,
) -> None:
    for name in ("a.jpg", "b.jpg", "c.jpg"):
        add(conn, name)
    share.set_photos_waiting(conn, 2)

    assert share.read(conn, scans=True, photos=True) == Share(1, 3)
    assert share.read(conn, scans=True, photos=False) == Share(3, 3)

    share.set_photos_waiting(conn, 9)  # an old number, after files were removed
    assert share.read(conn, scans=True, photos=True) == Share(0, 3)


def test_only_every_file_is_a_hundred_percent() -> None:
    assert Share(9_999, 10_000).percent == 99
    assert Share(10_000, 10_000).percent == 100


def test_the_number_moves_between_two_saves(conn: sqlite3.Connection) -> None:
    """Finished files stay ``pending`` until the vectors are saved, up to ten minutes later."""
    for i in range(5):
        add(conn, f"{i}.xlsx", "pending")
    add(conn, "scan.pdf", "pending")  # still has to be looked at for scanned pages

    def left(left_to_embed: int | None) -> int:
        now = share.read(conn, scans=True, photos=True, left_to_embed=left_to_embed)
        return now.total - now.done

    assert [left(n) for n in (None, 5, 3, 0)] == [6, 6, 4, 1]

    conn.execute("UPDATE files SET status = 'indexed' WHERE path IN ('0.xlsx', '1.xlsx')")
    assert left(3) == 4  # a save doesn't count the same files twice
