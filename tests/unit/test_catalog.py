"""The index database's rows: files, their chunks and their states (store/catalog.py)."""

import sqlite3
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from deepsearch.store.catalog import (
    ChunkRow,
    FailedFile,
    FileFacts,
    FileRecord,
    FileStatus,
    IndexModel,
    NewChunk,
    chunk_ids,
    delete_files,
    file_records,
    index_model,
    indexed_chunk_rows,
    indexed_chunks,
    mark_indexed,
    mark_pending,
    status_counts,
    summary,
    update_stat,
    write_failure,
    write_file,
)
from deepsearch.store.db import connect, set_meta

NOW = datetime(2026, 12, 7, 10, 15, tzinfo=UTC)
NOW_TEXT = "2026-12-07T10:15:00+00:00"
HASH = "a" * 64
MODEL = "intfloat/multilingual-e5-small"


@pytest.fixture
def db(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    conn = connect(tmp_path / "index.db")
    yield conn
    conn.close()  # Windows can't delete the temp folder while the file is open


def facts(
    path: str = "C:/docs/a.txt",
    *,
    size: int = 10,
    mtime_ns: int = 1,
    content_hash: str | None = HASH,
) -> FileFacts:
    return FileFacts(
        path=path, ext="txt", size=size, mtime_ns=mtime_ns, content_hash=content_hash, lang="en"
    )


def chunks(*texts: str) -> list[NewChunk]:
    """One chunk per text, the n-th on page n."""
    return [NewChunk(text, "page", page, page, "en") for page, text in enumerate(texts, start=1)]


def file_row(conn: sqlite3.Connection, path: str = "C:/docs/a.txt") -> Any:
    return conn.execute("SELECT * FROM files WHERE path = ?", (path,)).fetchone()


def chunk_rows(conn: sqlite3.Connection, file_id: int) -> list[tuple[Any, ...]]:
    rows = conn.execute(
        "SELECT ordinal, locator_kind, locator_start, locator_end, text, lang FROM chunks"
        " WHERE file_id = ? ORDER BY ordinal",
        (file_id,),
    )
    return [tuple(row) for row in rows]


def test_a_new_file_is_stored_pending_with_its_chunks_in_order(db: sqlite3.Connection) -> None:
    written = write_file(db, facts(), chunks("first", "second"))

    assert written.status is FileStatus.PENDING
    assert written.removed_chunk_ids == []
    assert len(written.chunk_ids) == 2
    assert written.chunk_ids[0] < written.chunk_ids[1]
    stored = file_row(db)
    assert stored["status"] == "pending"
    assert stored["content_hash"] == HASH
    assert stored["lang"] == "en"
    assert stored["indexed_at"] is None
    assert stored["embed_model"] is None
    assert chunk_rows(db, written.file_id) == [
        (0, "page", 1, 1, "first", "en"),
        (1, "page", 2, 2, "second", "en"),
    ]


def test_writing_a_file_again_replaces_its_chunks(db: sqlite3.Connection) -> None:
    first = write_file(db, facts(), chunks("old one", "old two"))

    second = write_file(db, facts(size=20, mtime_ns=2), chunks("new"))

    assert second.file_id == first.file_id
    assert second.removed_chunk_ids == first.chunk_ids
    assert min(second.chunk_ids) > max(first.chunk_ids)  # ids are never reused
    assert chunk_rows(db, second.file_id) == [(0, "page", 1, 1, "new", "en")]
    assert (file_row(db)["size"], file_row(db)["mtime_ns"]) == (20, 2)


def test_a_file_without_text_is_stored_as_empty(db: sqlite3.Connection) -> None:
    before = write_file(db, facts(), chunks("text"))

    written = write_file(db, facts(), [], now=NOW)

    assert written.status is FileStatus.EMPTY
    assert written.removed_chunk_ids == before.chunk_ids
    assert written.chunk_ids == []
    assert file_row(db)["status"] == "empty"
    assert file_row(db)["indexed_at"] == NOW_TEXT


def test_a_failure_is_recorded_and_drops_the_old_chunks(db: sqlite3.Connection) -> None:
    before = write_file(db, facts(), chunks("text"))

    written = write_failure(db, facts(content_hash=None), "Can't read the file: Permission denied")

    assert written.status is FileStatus.FAILED
    assert written.removed_chunk_ids == before.chunk_ids
    assert written.chunk_ids == []
    stored = file_row(db)
    assert stored["status"] == "failed"
    assert stored["error"] == "Can't read the file: Permission denied"
    assert stored["content_hash"] is None
    assert chunk_rows(db, written.file_id) == []


def test_a_file_that_works_again_loses_its_old_error(db: sqlite3.Connection) -> None:
    write_failure(db, facts(), "broken")

    write_file(db, facts(), chunks("fixed"))

    assert file_row(db)["status"] == "pending"
    assert file_row(db)["error"] is None


def test_file_records_hold_what_change_detection_needs(db: sqlite3.Connection) -> None:
    a = write_file(db, facts("C:/docs/a.txt", size=10, mtime_ns=5), chunks("a"))
    b = write_failure(db, facts("D:/מסמכים/ב.txt", content_hash=None), "broken")

    records = file_records(db)

    assert records == {
        "C:/docs/a.txt": FileRecord(a.file_id, "C:/docs/a.txt", 10, 5, HASH, FileStatus.PENDING),
        "D:/מסמכים/ב.txt": FileRecord(b.file_id, "D:/מסמכים/ב.txt", 10, 1, None, FileStatus.FAILED),
    }


def test_touching_a_file_updates_only_its_size_and_time(db: sqlite3.Connection) -> None:
    written = write_file(db, facts(), chunks("a"))
    mark_indexed(db, [written.file_id], MODEL, now=NOW)

    update_stat(db, written.file_id, size=11, mtime_ns=99)

    stored = file_row(db)
    assert (stored["size"], stored["mtime_ns"]) == (11, 99)
    assert (stored["status"], stored["content_hash"]) == ("indexed", HASH)
    assert (stored["indexed_at"], stored["embed_model"]) == (NOW_TEXT, MODEL)
    assert len(chunk_rows(db, written.file_id)) == 1


def test_mark_indexed_changes_only_pending_files(db: sqlite3.Connection) -> None:
    pending = write_file(db, facts("C:/a.txt"), chunks("a"))
    empty = write_file(db, facts("C:/b.txt"), [])
    failed = write_failure(db, facts("C:/c.txt"), "broken")

    file_ids = [pending.file_id, empty.file_id, failed.file_id, 999]

    changed = mark_indexed(db, file_ids, MODEL, now=NOW)

    assert changed == 1
    stored = file_row(db, "C:/a.txt")
    assert (stored["status"], stored["indexed_at"], stored["embed_model"]) == (
        "indexed",
        NOW_TEXT,
        MODEL,
    )
    assert file_row(db, "C:/b.txt")["status"] == "empty"
    assert file_row(db, "C:/c.txt")["status"] == "failed"


def test_writing_an_indexed_file_again_makes_it_pending(db: sqlite3.Connection) -> None:
    written = write_file(db, facts(), chunks("a"))
    mark_indexed(db, [written.file_id], MODEL)

    write_file(db, facts(mtime_ns=2), chunks("changed"))

    stored = file_row(db)
    assert (stored["status"], stored["indexed_at"], stored["embed_model"]) == (
        "pending",
        None,
        None,
    )


def test_mark_pending_sends_only_indexed_files_back(db: sqlite3.Connection) -> None:
    indexed = write_file(db, facts("C:/a.txt"), chunks("a"))
    mark_indexed(db, [indexed.file_id], MODEL)
    empty = write_file(db, facts("C:/b.txt"), [])

    assert mark_pending(db, [indexed.file_id, empty.file_id]) == 1

    stored = file_row(db, "C:/a.txt")
    assert (stored["status"], stored["indexed_at"], stored["embed_model"]) == (
        "pending",
        None,
        None,
    )
    assert file_row(db, "C:/b.txt")["status"] == "empty"


def test_deleting_files_returns_their_chunk_ids(db: sqlite3.Connection) -> None:
    a = write_file(db, facts("C:/a.txt"), chunks("1", "2"))
    b = write_file(db, facts("C:/b.txt"), chunks("3"))

    removed = delete_files(db, [a.file_id, 999])

    assert removed == a.chunk_ids
    assert set(file_records(db)) == {"C:/b.txt"}
    assert chunk_ids(db).tolist() == b.chunk_ids


def test_chunk_ids_is_an_int64_array_even_when_empty(db: sqlite3.Connection) -> None:
    empty = chunk_ids(db)
    assert (empty.dtype, empty.shape) == (np.int64, (0,))

    a = write_file(db, facts("C:/a.txt"), chunks("1", "2"))
    b = write_file(db, facts("C:/b.txt"), chunks("3"))

    assert chunk_ids(db).tolist() == a.chunk_ids + b.chunk_ids


def test_indexed_chunks_lists_only_files_marked_indexed(db: sqlite3.Connection) -> None:
    ids, file_ids = indexed_chunks(db)
    assert (ids.shape, file_ids.shape, ids.dtype) == ((0,), (0,), np.int64)

    a = write_file(db, facts("C:/a.txt"), chunks("1", "2"))
    write_file(db, facts("C:/b.txt"), chunks("3"))  # still pending
    mark_indexed(db, [a.file_id], MODEL)

    ids, file_ids = indexed_chunks(db)

    assert ids.tolist() == a.chunk_ids
    assert file_ids.tolist() == [a.file_id, a.file_id]


def test_a_failed_write_keeps_everything_as_it_was(db: sqlite3.Connection) -> None:
    before = write_file(db, facts(), chunks("old"))
    # STRICT tables refuse text in an INTEGER column, failing the write after the file row changed.
    bad = NewChunk("new", "page", "one", 1, "en")  # type: ignore[arg-type]

    with pytest.raises(sqlite3.IntegrityError):
        write_file(db, facts(size=99), [*chunks("new"), bad])

    assert file_row(db)["size"] == 10
    assert chunk_rows(db, before.file_id) == [(0, "page", 1, 1, "old", "en")]


def test_every_status_is_allowed_by_the_schema(db: sqlite3.Connection) -> None:
    for status in FileStatus:
        db.execute(
            "INSERT INTO files (path, ext, category, size, mtime_ns, status)"
            " VALUES (?, 'txt', 'document', 1, 1, ?)",
            (f"C:/{status}.txt", status.value),
        )

    assert {record.status for record in file_records(db).values()} == set(FileStatus)


def test_the_index_model_is_kept_in_meta(db: sqlite3.Connection) -> None:
    assert index_model(db) is None  # nothing indexed yet
    model = IndexModel(MODEL, "614241f622f53c4eeff9890bdc4f31cfecc418b3", 384)

    for key, value in model.as_meta().items():
        set_meta(db, key, value)

    assert index_model(db) == model
    assert model.as_meta() == {
        "embed_model": MODEL,
        "embed_revision": "614241f622f53c4eeff9890bdc4f31cfecc418b3",
        "embed_dims": "384",
        "embed_engine": "torch",
    }


def test_an_index_made_before_the_engine_was_recorded_is_pytorch(db: sqlite3.Connection) -> None:
    for key, value in [("embed_model", MODEL), ("embed_revision", "a" * 40), ("embed_dims", "384")]:
        set_meta(db, key, value)
    assert index_model(db) == IndexModel(MODEL, "a" * 40, 384, "torch")


def test_the_engine_is_part_of_the_index_model(db: sqlite3.Connection) -> None:
    model = IndexModel(MODEL, "a" * 40, 384, "onnx onnx/model_int8.onnx")
    for key, value in model.as_meta().items():
        set_meta(db, key, value)
    assert index_model(db) == model
    assert index_model(db) != IndexModel(MODEL, "a" * 40, 384)


def test_status_counts_list_every_state(db: sqlite3.Connection) -> None:
    assert status_counts(db) == dict.fromkeys(FileStatus, 0)
    indexed = write_file(db, facts("C:/a.txt"), chunks("a"))
    mark_indexed(db, [indexed.file_id], MODEL)
    write_file(db, facts("C:/b.txt"), chunks("b"))
    write_failure(db, facts("C:/c.txt"), "broken")

    assert status_counts(db) == {
        FileStatus.PENDING: 1,
        FileStatus.INDEXED: 1,
        FileStatus.EMPTY: 0,
        FileStatus.FAILED: 1,
    }


def test_summary_counts_files_chunks_sizes_and_lists_failures(db: sqlite3.Connection) -> None:
    empty_db = summary(db)
    assert (empty_db.chunks, empty_db.indexed_bytes, empty_db.last_indexed_at) == (0, 0, None)
    assert empty_db.failed == []

    a = write_file(db, facts("C:/a.txt", size=1000), chunks("one", "two"))
    b = write_file(db, facts("C:/b.txt", size=500), chunks("three"))
    mark_indexed(db, [a.file_id], MODEL, now=NOW - timedelta(hours=1))
    mark_indexed(db, [b.file_id], MODEL, now=NOW)
    write_file(db, facts("C:/still-pending.txt", size=7), chunks("four"))
    for name in ("z.docx", "c.pdf", "m.txt"):
        write_failure(db, facts(f"C:/{name}"), f"{name} is broken")

    result = summary(db, failed_limit=2)

    assert result.files[FileStatus.INDEXED] == 2
    assert result.chunks == 4  # every stored chunk, pending ones included
    assert result.indexed_bytes == 1500  # indexed files only
    assert result.last_indexed_at == NOW_TEXT
    assert result.failed == [
        FailedFile("C:/c.pdf", "c.pdf is broken"),
        FailedFile("C:/m.txt", "m.txt is broken"),
    ]


def test_indexed_chunk_rows_skip_unknown_ids_and_unfinished_files(db: sqlite3.Connection) -> None:
    a = write_file(db, facts("C:/a.txt"), chunks("first", "second"))
    mark_indexed(db, [a.file_id], MODEL)
    b = write_file(db, facts("C:/b.txt"), chunks("still pending"))

    rows = indexed_chunk_rows(db, [*a.chunk_ids, *b.chunk_ids, 999])

    assert rows == {
        a.chunk_ids[0]: ChunkRow(a.chunk_ids[0], a.file_id, "C:/a.txt", "page", 1, 1, "first"),
        a.chunk_ids[1]: ChunkRow(a.chunk_ids[1], a.file_id, "C:/a.txt", "page", 2, 2, "second"),
    }


def test_indexed_chunk_rows_read_many_ids_in_batches(db: sqlite3.Connection) -> None:
    written = write_file(db, facts(), chunks(*(f"chunk {n}" for n in range(1200))))
    mark_indexed(db, [written.file_id], MODEL)

    rows = indexed_chunk_rows(db, written.chunk_ids)

    assert sorted(rows) == written.chunk_ids
    assert indexed_chunk_rows(db, []) == {}


def test_times_are_stored_in_utc(db: sqlite3.Connection) -> None:
    israel_winter = timezone(timedelta(hours=2))

    write_file(db, facts(), [], now=datetime(2026, 12, 7, 12, 15, tzinfo=israel_winter))

    assert file_row(db)["indexed_at"] == NOW_TEXT
