"""The index database: schema, migrations, constraints and transactions."""

import sqlite3
import threading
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
from deepsearch.store.jobs import Priority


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


def add_content(conn: sqlite3.Connection, content_hash: str = "a" * 64) -> int:
    cursor = conn.execute("INSERT INTO contents (hash) VALUES (?)", (content_hash,))
    assert cursor.lastrowid is not None
    return cursor.lastrowid


def add_chunk(conn: sqlite3.Connection, content_id: int, ordinal: int = 0) -> int:
    cursor = conn.execute(
        "INSERT INTO chunks"
        " (content_id, ordinal, locator_kind, locator_start, locator_end, text, lang)"
        " VALUES (?, ?, 'page', 1, 1, 'some text', 'en')",
        (content_id, ordinal),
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
    assert {"meta", "files", "contents", "chunks"} <= table_names(db)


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
    assert migrate(conn, MIGRATIONS[:1]) == 1
    assert migrate(conn, MIGRATIONS) == len(MIGRATIONS)

    with_one_more = (*MIGRATIONS, "ALTER TABLE files ADD COLUMN note TEXT;")
    assert migrate(conn, with_one_more) == len(MIGRATIONS) + 1
    columns = {row[1] for row in conn.execute("PRAGMA table_info(files)")}
    assert "note" in columns
    assert migrate(conn, with_one_more) == len(MIGRATIONS) + 1  # running again changes nothing
    conn.close()


def test_a_failed_migration_leaves_the_database_unchanged(tmp_path: Path) -> None:
    conn = raw_connection(tmp_path / "index.db")
    migrate(conn, MIGRATIONS)
    broken = (*MIGRATIONS, "CREATE TABLE extra (x INTEGER); SELECT * FROM no_such_table;")

    with pytest.raises(sqlite3.OperationalError, match="no_such_table"):
        migrate(conn, broken)

    assert schema_version(conn) == len(MIGRATIONS)
    assert "extra" not in table_names(conn)  # the first half of the step was rolled back
    conn.close()


def version_1_with_copies(path: Path) -> sqlite3.Connection:
    """A version 1 database: ``a`` indexed and its copy pending (same hash), ``b`` indexed,
    ``c`` failed, ``d`` empty. Each text file has its own chunks; one chunk was deleted, so the
    id counter is ahead of the largest id."""
    conn = raw_connection(path)
    conn.execute("PRAGMA foreign_keys = ON")
    migrate(conn, MIGRATIONS[:1])
    rows = [
        ("C:/a.txt", "1" * 64, "indexed", "2026-12-07T10:15:00+00:00", "model"),
        ("C:/backup/a.txt", "1" * 64, "pending", None, None),
        ("C:/b.txt", "2" * 64, "indexed", "2026-12-07T10:16:00+00:00", "model"),
        ("C:/c.txt", None, "failed", None, None),
        ("C:/d.pdf", "4" * 64, "empty", "2026-12-07T10:17:00+00:00", None),
    ]
    for path_, content_hash, status, indexed_at, model in rows:
        conn.execute(
            "INSERT INTO files (path, ext, category, size, mtime_ns, content_hash, status,"
            " indexed_at, embed_model) VALUES (?, 'txt', 'document', 10, 1, ?, ?, ?, ?)",
            (path_, content_hash, status, indexed_at, model),
        )
    for file_id, ordinal in [(1, 0), (1, 1), (2, 0), (2, 1), (3, 0), (3, 1)]:
        conn.execute(
            "INSERT INTO chunks (file_id, ordinal, locator_kind, locator_start, locator_end,"
            " text, lang) VALUES (?, ?, 'page', 1, 1, ?, 'en')",
            (file_id, ordinal, f"file {file_id} chunk {ordinal}"),
        )
    conn.execute("DELETE FROM chunks WHERE id = 6")  # the counter stays at 6
    return conn


def test_version_1_is_upgraded_in_place_and_copies_share_one_set_of_chunks(
    tmp_path: Path,
) -> None:
    conn = version_1_with_copies(tmp_path / "index.db")

    assert migrate(conn, MIGRATIONS[:2]) == 2

    contents = dict(conn.execute("SELECT hash, id FROM contents").fetchall())
    assert sorted(contents) == ["1" * 64, "2" * 64, "4" * 64]  # not the failed file
    files = {
        row[0]: row[1:]
        for row in conn.execute(
            "SELECT path, content_id, status, indexed_at, embed_model FROM files"
        )
    }
    a = (contents["1" * 64], "indexed", "2026-12-07T10:15:00+00:00", "model")
    assert files["C:/a.txt"] == a
    assert files["C:/backup/a.txt"] == a  # the copy takes the indexed file's state
    assert files["C:/c.txt"] == (None, "failed", None, None)
    assert files["C:/d.pdf"][:2] == (contents["4" * 64], "empty")
    chunks = conn.execute("SELECT id, content_id, text FROM chunks ORDER BY id").fetchall()
    assert chunks == [  # the indexed file's chunks, with the same ids (the vectors' keys)
        (1, contents["1" * 64], "file 1 chunk 0"),
        (2, contents["1" * 64], "file 1 chunk 1"),
        (5, contents["2" * 64], "file 3 chunk 0"),
    ]
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    new_id = add_chunk(conn, contents["2" * 64], ordinal=1)
    assert new_id == 7  # never 6: that id may still key a stale vector
    conn.close()


def test_without_an_indexed_copy_the_first_files_chunks_are_kept(tmp_path: Path) -> None:
    conn = version_1_with_copies(tmp_path / "index.db")
    conn.execute("UPDATE files SET status = 'pending', indexed_at = NULL WHERE id = 1")

    migrate(conn, MIGRATIONS)

    kept = conn.execute("SELECT text FROM chunks WHERE content_id = 1 ORDER BY ordinal")
    assert [row[0] for row in kept] == ["file 1 chunk 0", "file 1 chunk 1"]
    statuses = conn.execute("SELECT status FROM files WHERE content_id = 1").fetchall()
    assert [row[0] for row in statuses] == ["pending", "pending"]
    conn.close()


def test_version_2_chunks_all_keep_their_vectors(tmp_path: Path) -> None:
    conn = version_1_with_copies(tmp_path / "index.db")

    assert migrate(conn, MIGRATIONS[:3]) == 3  # the step under test, not "the latest version"

    assert conn.execute("SELECT DISTINCT vector FROM chunks").fetchall() == [(1,)]
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        conn.execute("UPDATE chunks SET vector = 2")
    conn.close()


def test_version_8_records_whose_name_each_first_chunk_carries(tmp_path: Path) -> None:
    """The existing index: a content was embedded with its first indexed file's name."""
    conn = raw_connection(tmp_path / "index.db")
    assert migrate(conn, MIGRATIONS[:7]) == 7
    shared = add_content(conn, "1" * 64)
    waiting = add_content(conn, "2" * 64)
    for path, content_id, status in [
        ("C:/docs/a.txt", shared, "indexed"),
        ("C:/backup/a.txt", shared, "indexed"),
        ("C:/docs/new.txt", waiting, "pending"),
    ]:
        file_id = add_file(conn, path, status)
        conn.execute("UPDATE files SET content_id = ? WHERE id = ?", (content_id, file_id))

    assert migrate(conn, MIGRATIONS[:8]) == 8

    titles = dict(conn.execute("SELECT id, title_path FROM contents").fetchall())
    assert titles == {shared: "C:/docs/a.txt", waiting: None}
    conn.close()


def test_migration_9_keeps_queued_jobs_in_their_place(tmp_path: Path) -> None:
    """A new queue level (the user's folders) took number 2: jobs queued as "the rest" before the
    upgrade (2) become the new "the rest" (3), the others keep their number."""
    conn = raw_connection(tmp_path / "index.db")
    assert migrate(conn, MIGRATIONS[:8]) == 8
    for path, priority in [("C:/me/saved.txt", 0), ("C:/me/recent.txt", 1), ("C:/me/old.txt", 2)]:
        conn.execute(
            "INSERT INTO jobs (path, action, priority, size, created_at)"
            " VALUES (?, 'check', ?, 1, '2026-01-01T00:00:00+00:00')",
            (path, priority),
        )

    assert migrate(conn, MIGRATIONS[:9]) == 9

    priorities = dict(conn.execute("SELECT path, priority FROM jobs").fetchall())
    assert priorities == {
        "C:/me/saved.txt": Priority.WATCHER,
        "C:/me/recent.txt": Priority.RECENT,
        "C:/me/old.txt": Priority.OTHER,
    }
    conn.close()


# ---------------------------------------------------------------- constraints


def test_deleting_a_content_deletes_its_chunks(db: sqlite3.Connection) -> None:
    content_id = add_content(db)
    add_chunk(db, content_id, 0)
    add_chunk(db, content_id, 1)
    db.execute("DELETE FROM contents WHERE id = ?", (content_id,))
    assert count(db, "chunks") == 0


def test_a_content_a_file_holds_cant_be_deleted(db: sqlite3.Connection) -> None:
    content_id = add_content(db)
    file_id = add_file(db)
    db.execute("UPDATE files SET content_id = ? WHERE id = ?", (content_id, file_id))
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        db.execute("DELETE FROM contents WHERE id = ?", (content_id,))


def test_chunk_ids_are_never_reused(db: sqlite3.Connection) -> None:
    """A stale vector keyed by an old chunk id must never point at a new chunk."""
    content_id = add_content(db)
    old_id = add_chunk(db, content_id)
    db.execute("DELETE FROM contents WHERE id = ?", (content_id,))
    new_id = add_chunk(db, add_content(db))
    assert new_id > old_id


def test_a_chunk_needs_an_existing_content(db: sqlite3.Connection) -> None:
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        add_chunk(db, content_id=12345)


def test_a_content_hash_is_stored_once(db: sqlite3.Connection) -> None:
    add_content(db, "b" * 64)
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        add_content(db, "b" * 64)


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
    content_id = add_content(db)
    with pytest.raises(sqlite3.IntegrityError, match=r"NOT NULL.*chunks\.lang"):
        db.execute(
            "INSERT INTO chunks"
            " (content_id, ordinal, locator_kind, locator_start, locator_end, text)"
            " VALUES (?, 0, 'page', 1, 1, 'text')",
            (content_id,),
        )


# ---------------------------------------------------------------- meta and transactions


def test_meta_values_can_be_read_and_replaced(db: sqlite3.Connection) -> None:
    assert get_meta(db, "embed_model") is None
    set_meta(db, "embed_model", "intfloat/multilingual-e5-small")
    set_meta(db, "embed_model", "other/model")
    assert get_meta(db, "embed_model") == "other/model"


def test_a_transaction_saves_everything(db: sqlite3.Connection) -> None:
    with transaction(db):
        add_file(db)
        add_chunk(db, add_content(db))
    assert count(db, "chunks") == 1


def test_a_failed_transaction_saves_nothing(db: sqlite3.Connection) -> None:
    with pytest.raises(RuntimeError), transaction(db):
        add_file(db)
        add_chunk(db, add_content(db))
        raise RuntimeError("extraction failed halfway")
    assert count(db, "files") == 0
    assert count(db, "chunks") == 0
    assert not db.in_transaction


def test_two_connections_can_open_a_new_database_at_the_same_moment(tmp_path: Path) -> None:
    """The app's indexer and a status request can both open a new index at once. SQLite refuses
    one of two simultaneous switches to WAL without waiting (1 in 3 such races, 2026-12-13)."""
    errors: list[Exception] = []
    for i in range(40):
        path = tmp_path / str(i) / "deepsearch.db"
        start = threading.Barrier(2)

        def open_it(path: Path = path, start: threading.Barrier = start) -> None:
            start.wait()
            try:
                connect(path).close()
            except StoreError as exc:
                errors.append(exc)

        threads = [threading.Thread(target=open_it) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

    assert errors == []
