"""How chunk text is stored (store/chunk_text.py, ADR-018): as is or zlib-compressed, every row
readable whichever way it was written."""

import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from deepsearch.store import catalog, chunk_text, keywords
from deepsearch.store.catalog import FileFacts, NewChunk
from deepsearch.store.chunk_text import PLAIN, ZLIB, ChunkTextStore
from deepsearch.store.db import MIGRATIONS, connect, get_meta, migrate, set_meta

LONG = "The quarterly budget review covers travel, equipment and salaries. " * 20
TEXTS = [LONG, "short", "שלום עולם — תקציב 2024 ✓ " * 10]


@pytest.fixture
def db(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    conn = connect(tmp_path / "index.db")
    yield conn
    conn.close()  # Windows can't delete the temp folder while the file is open


def write(conn: sqlite3.Connection, path: str, store: ChunkTextStore) -> list[int]:
    facts = FileFacts(path, "txt", 10, 1, (path.encode().hex() * 64)[:64])
    chunks = [NewChunk(text, "line", n, n, "en") for n, text in enumerate(TEXTS, 1)]
    written = catalog.write_file(conn, facts, chunks, text_store=store)
    catalog.mark_indexed(conn, [written.file_id], "model")
    return written.chunk_ids


def stored(conn: sqlite3.Connection) -> list[tuple[str, bytes | None]]:
    return [(r[0], r[1]) for r in conn.execute("SELECT text, text_zlib FROM chunks ORDER BY id")]


def read_back(conn: sqlite3.Connection, ids: list[int]) -> list[str]:
    rows = catalog.searchable_chunk_rows(conn, ids)
    return [rows[i].text for i in ids]


@pytest.mark.parametrize("store", [PLAIN, ZLIB], ids=["plain", "zlib"])
def test_text_comes_back_exactly(store: ChunkTextStore) -> None:
    for text in [*TEXTS, ""]:
        assert chunk_text.unpack(*store.pack(text)) == text


def test_zlib_keeps_a_chunk_it_cant_shrink_as_is() -> None:
    assert ZLIB.pack("short") == ("short", None)
    text, packed = ZLIB.pack(LONG)
    assert text == "" and packed is not None and len(packed) < len(LONG) // 4


def test_written_compressed_and_read_back_for_snippets(db: sqlite3.Connection) -> None:
    ids = write(db, "C:/a/budget.txt", ZLIB)

    rows = stored(db)
    assert rows[0][0] == "" and rows[0][1] is not None  # compressed
    assert rows[1] == ("short", None)  # too short to shrink
    assert read_back(db, ids) == TEXTS


def test_repack_turns_every_row_the_other_way_and_back(db: sqlite3.Connection) -> None:
    ids = write(db, "C:/a/budget.txt", PLAIN)
    assert all(packed is None for _, packed in stored(db))

    assert chunk_text.repack(db, ZLIB) == 2  # the short chunk stays as is
    assert read_back(db, ids) == TEXTS
    assert chunk_text.repack(db, PLAIN) == 2
    assert stored(db) == [(text, None) for text in TEXTS]


def test_a_run_repacks_only_when_the_setting_changed(db: sqlite3.Connection) -> None:
    write(db, "C:/a/budget.txt", PLAIN)

    assert chunk_text.ensure_packed(db, ZLIB) == 2
    assert get_meta(db, chunk_text.KIND_KEY) == "zlib"
    assert chunk_text.ensure_packed(db, ZLIB) == 0  # already done: nothing scanned again


def test_the_text_cap_measures_the_text_not_the_compressed_bytes(db: sqlite3.Connection) -> None:
    write(db, "C:/a/budget.txt", ZLIB)
    size = sum(len(text.encode("utf-8")) for text in TEXTS)

    assert catalog.contents_with_text_of_at_least(db, size) == [1]
    assert catalog.contents_with_text_of_at_least(db, size + 1) == []


def test_the_keyword_index_rebuilds_from_compressed_text(tmp_path: Path) -> None:
    conn = connect(tmp_path / "index.db")
    ids = write(conn, "C:/a/budget.txt", ZLIB)
    set_meta(conn, keywords.ANALYZER_KEY, "older")
    conn.execute("DELETE FROM chunks_fts")
    conn.close()

    reopened = connect(tmp_path / "index.db")

    assert [hit.chunk_id for hit in keywords.match(reopened, "salaries")] == [ids[0]]
    reopened.close()


def test_a_version_5_index_keeps_its_text_and_is_compressed_on_the_next_run(
    tmp_path: Path,
) -> None:
    conn = sqlite3.connect(tmp_path / "index.db", autocommit=True)
    migrate(conn, MIGRATIONS[:5])
    conn.execute("INSERT INTO contents (hash) VALUES (?)", ("5" * 64,))
    conn.execute(
        "INSERT INTO chunks (content_id, ordinal, locator_kind, locator_start, locator_end, text,"
        " lang) VALUES (1, 0, 'line', 1, 1, ?, 'en')",
        (LONG,),
    )
    conn.close()

    upgraded = connect(tmp_path / "index.db")

    assert stored(upgraded) == [(LONG, None)]  # readable as it was
    assert chunk_text.ensure_packed(upgraded, ZLIB) == 1
    assert chunk_text.unpack(*stored(upgraded)[0]) == LONG
    upgraded.close()
