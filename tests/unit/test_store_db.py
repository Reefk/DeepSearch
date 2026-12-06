"""The index database: schema, migrations, constraints and transactions."""

import sqlite3
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from deepsearch.store.db import (
    MIGRATIONS,
    StoreError,
    connect,
    get_meta,
    migrate,
    schema_version,
    set_meta,
    transaction,
)


@pytest.fixture
def db(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    conn = connect(tmp_path / "index.db")
    yield conn
    conn.close()  # Windows can't delete the temp folder while the file is open


def add_file(conn: sqlite3.Connection, path: str = "C:/docs/a.txt", status: str = "pending") -> int:
    cursor = conn.execute(
        "INSERT INTO files (path, ext, category, size, mtime_ns, status) "
        "VALUES (?, 'txt', 'document', 10, 1, ?)",
        (path, status),
    )
    assert cursor.lastrowid is not None
    return cursor.lastrowid


def add_chunk(conn: sqlite3.Connection, file_id: int, ordinal: int = 0) -> int:
    cursor = conn.execute(
        "INSERT INTO chunks"
        " (file_id, ordinal, locator_kind, locator_start, locator_end, text, lang)"
        " VALUES (?, ?, 'page', 1, 1, 'some text', 'en')",
        (file_id, ordinal),
    )
    assert cursor.lastrowid is not None
    return cursor.lastrowid


def table_names(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    return {row[0] for row in rows}


def count(conn: sqlite3.Connection, table: str) -> int:
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def raw_connection(path: Path) -> sqlite3.Connection:
    """A connection without connect()'s automatic migration, for testing migrate() itself."""
    return sqlite3.connect(path, autocommit=True)


# ---------------------------------------------------------------- opening


def test_new_database_gets_the_latest_schema(db: sqlite3.Connection) -> None:
    assert schema_version(db) == len(MIGRATIONS)
    assert {"meta", "files", "chunks"} <= table_names(db)


def test_connect_creates_missing_folders_and_handles_non_ascii_paths(tmp_path: Path) -> None:
    path = tmp_path / "נתונים" / "café" / "index.db"
    connect(path).close()
    assert path.is_file()


def test_reopening_keeps_the_data(tmp_path: Path) -> None:
    path = tmp_path / "index.db"
    conn = connect(path)
    add_file(conn)
    conn.close()

    conn = connect(path)
    assert count(conn, "files") == 1
    assert schema_version(conn) == len(MIGRATIONS)
    conn.close()


def test_wal_and_foreign_keys_are_on(db: sqlite3.Connection) -> None:
    assert db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1


def test_opening_an_up_to_date_database_needs_no_write_lock(tmp_path: Path) -> None:
    """Search must be able to open the database while the indexer is writing."""
    path = tmp_path / "index.db"
    writer = connect(path)
    writer.execute("BEGIN IMMEDIATE")  # the indexer holds the write lock
    try:
        started = time.perf_counter()
        connect(path).close()
        assert time.perf_counter() - started < 2  # it didn't wait for the 5 s busy timeout
    finally:
        writer.execute("ROLLBACK")
        writer.close()


def test_a_file_that_is_not_a_database_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "index.db"
    path.write_bytes(b"this is not a database " * 100)
    with pytest.raises(StoreError, match="Can't open the index database"):
        connect(path)


def test_a_database_from_a_newer_version_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "index.db"
    conn = connect(path)
    set_meta(conn, "schema_version", "99")
    conn.close()
    with pytest.raises(StoreError, match="schema version 99"):
        connect(path)


# ---------------------------------------------------------------- migrations


def test_migrations_run_step_by_step(tmp_path: Path) -> None:
    conn = raw_connection(tmp_path / "index.db")
    assert schema_version(conn) == 0
    assert migrate(conn, MIGRATIONS) == 1

    with_step_two = (*MIGRATIONS, "ALTER TABLE files ADD COLUMN note TEXT;")
    assert migrate(conn, with_step_two) == 2
    columns = {row[1] for row in conn.execute("PRAGMA table_info(files)")}
    assert "note" in columns
    assert migrate(conn, with_step_two) == 2  # running again changes nothing
    conn.close()


def test_a_failed_migration_leaves_the_database_unchanged(tmp_path: Path) -> None:
    conn = raw_connection(tmp_path / "index.db")
    migrate(conn, MIGRATIONS)
    broken = (*MIGRATIONS, "CREATE TABLE extra (x INTEGER); SELECT * FROM no_such_table;")

    with pytest.raises(sqlite3.OperationalError, match="no_such_table"):
        migrate(conn, broken)

    assert schema_version(conn) == 1
    assert "extra" not in table_names(conn)  # the first half of the step was rolled back
    conn.close()


# ---------------------------------------------------------------- constraints


def test_deleting_a_file_deletes_its_chunks(db: sqlite3.Connection) -> None:
    file_id = add_file(db)
    add_chunk(db, file_id, 0)
    add_chunk(db, file_id, 1)
    db.execute("DELETE FROM files WHERE id = ?", (file_id,))
    assert count(db, "chunks") == 0


def test_chunk_ids_are_never_reused(db: sqlite3.Connection) -> None:
    """A stale vector keyed by an old chunk id must never point at a new chunk."""
    file_id = add_file(db)
    old_id = add_chunk(db, file_id)
    db.execute("DELETE FROM files WHERE id = ?", (file_id,))
    new_id = add_chunk(db, add_file(db))
    assert new_id > old_id


def test_a_chunk_needs_an_existing_file(db: sqlite3.Connection) -> None:
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        add_chunk(db, file_id=12345)


def test_a_path_is_stored_once(db: sqlite3.Connection) -> None:
    add_file(db, "C:/docs/a.txt")
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        add_file(db, "C:/docs/a.txt")


def test_status_must_be_a_known_value(db: sqlite3.Connection) -> None:
    for status in ("pending", "indexed", "empty", "failed"):
        add_file(db, f"C:/docs/{status}.txt", status)
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        add_file(db, "C:/docs/x.txt", "done")


def test_column_types_are_enforced(db: sqlite3.Connection) -> None:
    with pytest.raises(sqlite3.IntegrityError, match="INTEGER"):
        db.execute(
            "INSERT INTO files (path, ext, category, size, mtime_ns, status) "
            "VALUES ('C:/a.txt', 'txt', 'document', 'big', 1, 'pending')"
        )


def test_every_chunk_has_a_language(db: sqlite3.Connection) -> None:
    file_id = add_file(db)
    with pytest.raises(sqlite3.IntegrityError, match=r"NOT NULL.*chunks\.lang"):
        db.execute(
            "INSERT INTO chunks (file_id, ordinal, locator_kind, locator_start, locator_end, text)"
            " VALUES (?, 0, 'page', 1, 1, 'text')",
            (file_id,),
        )


# ---------------------------------------------------------------- meta and transactions


def test_meta_values_can_be_read_and_replaced(db: sqlite3.Connection) -> None:
    assert get_meta(db, "embed_model") is None
    set_meta(db, "embed_model", "intfloat/multilingual-e5-small")
    set_meta(db, "embed_model", "other/model")
    assert get_meta(db, "embed_model") == "other/model"


def test_a_transaction_saves_everything(db: sqlite3.Connection) -> None:
    with transaction(db):
        add_chunk(db, add_file(db))
    assert count(db, "chunks") == 1


def test_a_failed_transaction_saves_nothing(db: sqlite3.Connection) -> None:
    with pytest.raises(RuntimeError), transaction(db):
        add_chunk(db, add_file(db))
        raise RuntimeError("extraction failed halfway")
    assert count(db, "files") == 0
    assert count(db, "chunks") == 0
    assert not db.in_transaction
