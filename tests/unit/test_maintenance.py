"""Database upkeep (store/maintenance.py): compacting gives free pages back and keeps every row."""

import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from deepsearch.store import catalog, keywords, maintenance
from deepsearch.store.catalog import FileFacts, NewChunk
from deepsearch.store.db import connect


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "index.db"


@pytest.fixture
def db(db_path: Path) -> Iterator[sqlite3.Connection]:
    conn = connect(db_path)
    yield conn
    conn.close()  # Windows can't delete the temp folder while the file is open


def store(conn: sqlite3.Connection, name: str, text: str, pages: int) -> int:
    facts = FileFacts(f"C:/{name}.txt", "txt", 10, 1, name.encode().hex().ljust(64, "0")[:64])
    chunks = [NewChunk(f"{text} {page}", "page", page, page, "en") for page in range(pages)]
    written = catalog.write_file(conn, facts, chunks)
    catalog.mark_indexed(conn, [written.file_id], "model")
    return written.file_id


def test_compacting_gives_back_the_space_of_deleted_rows(
    db: sqlite3.Connection, db_path: Path
) -> None:
    keep = store(db, "keep", "harbour map", 5)
    gone = store(db, "gone", "filler words " * 200, 300)
    db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    catalog.delete_files(db, [gone])
    assert maintenance.free_bytes(db) > 0

    result = maintenance.compact(db, db_path)

    assert result.after < result.before
    assert result.freed == result.before - result.after
    assert maintenance.free_bytes(db) == 0
    assert maintenance.size_on_disk(db_path) == result.after
    assert len(keywords.match(db, "harbour")) == 5  # kept rows survive, keyword index too
    assert catalog.file_records(db)["C:/keep.txt"].id == keep


def test_compacting_a_tidy_database_is_harmless(db: sqlite3.Connection, db_path: Path) -> None:
    store(db, "only", "harbour map", 3)

    maintenance.compact(db, db_path)

    assert len(keywords.match(db, "harbour")) == 3


def test_size_on_disk_counts_the_wal_file_and_is_zero_without_files(tmp_path: Path) -> None:
    assert maintenance.size_on_disk(tmp_path / "missing.db") == 0
    (tmp_path / "a.db").write_bytes(b"x" * 10)
    (tmp_path / "a.db-wal").write_bytes(b"y" * 5)

    assert maintenance.size_on_disk(tmp_path / "a.db") == 15
