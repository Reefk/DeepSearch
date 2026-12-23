"""What each part of the index takes on the disk (store/disk_use.py)."""

import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from deepsearch.store import catalog, thumbnails
from deepsearch.store.catalog import FileFacts, NewChunk
from deepsearch.store.db import connect
from deepsearch.store.delta import delta_path
from deepsearch.store.disk_use import IndexSize, measure
from deepsearch.store.vectors import image_index_path


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "אינדקס" / "index.db"


@pytest.fixture
def db(db_path: Path) -> Iterator[sqlite3.Connection]:
    conn = connect(db_path)
    yield conn
    conn.close()


def store(conn: sqlite3.Connection, name: str, passages: int) -> int:
    facts = FileFacts(f"C:/{name}.txt", "txt", 10, 1, name.encode().hex().ljust(64, "0")[:64])
    chunks = [
        NewChunk(f"harbour map {name} {n} " * 40, "page", n, n, "en") for n in range(passages)
    ]
    return catalog.write_file(conn, facts, chunks).file_id


def sizes(db_path: Path) -> IndexSize:
    size = measure(db_path, db_path.with_name("vectors.index"))
    assert size is not None
    return size


def test_the_parts_add_up_to_the_files_on_the_disk(db: sqlite3.Connection, db_path: Path) -> None:
    store(db, "harbour", 30)
    vectors = db_path.with_name("vectors.index")
    vectors.write_bytes(b"v" * 1000)
    delta_path(vectors).write_bytes(b"d" * 50)
    image_index_path(vectors).write_bytes(b"p" * 700)
    db.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    size = sizes(db_path)

    assert size.total == db_path.stat().st_size + 1750
    assert size.text_vectors == 1050  # with the changes not merged yet
    assert size.photo_vectors == 700
    assert size.other > 0


def test_text_counts_whether_it_is_compressed_or_not(db: sqlite3.Connection, db_path: Path) -> None:
    store(db, "harbour", 3)
    db.execute("UPDATE chunks SET text = '', text_zlib = x'00112233'")
    assert sizes(db_path).text == 12

    db.execute("UPDATE chunks SET text = 'שלום', text_zlib = NULL")  # 4 letters, 8 bytes
    assert sizes(db_path).text == 24


def test_words_and_thumbnails_have_their_own_part(db: sqlite3.Connection, db_path: Path) -> None:
    before = sizes(db_path)
    store(db, "harbour", 30)
    chunk = int(db.execute("SELECT MIN(id) FROM chunks").fetchone()[0])
    thumbnails.put(db, chunk, b"w" * 6000)

    after = sizes(db_path)

    assert after.thumbnails - before.thumbnails == 6000
    assert after.words > before.words


def test_deleted_rows_show_as_not_in_use(db: sqlite3.Connection, db_path: Path) -> None:
    gone = store(db, "filler", 300)
    db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    before = sizes(db_path)

    catalog.delete_files(db, [gone])
    db.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    assert sizes(db_path).unused > before.unused


def test_an_empty_index_has_no_photos_and_no_vectors(db: sqlite3.Connection, db_path: Path) -> None:
    size = sizes(db_path)

    assert (size.thumbnails, size.photo_vectors, size.text_vectors, size.text) == (0, 0, 0, 0)
    assert size.total > 0


def test_without_an_index_there_is_nothing_to_measure(tmp_path: Path) -> None:
    assert measure(tmp_path / "missing.db", tmp_path / "missing.index") is None
    assert not (tmp_path / "missing.db").exists()  # looking makes no file


def test_a_file_that_is_no_index_is_not_measured(tmp_path: Path) -> None:
    (tmp_path / "other.db").write_bytes(b"not a database, just text" * 100)

    assert measure(tmp_path / "other.db", tmp_path / "vectors.index") is None
