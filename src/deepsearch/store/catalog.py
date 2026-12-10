"""The rows of the index database: which files are indexed, in what state, and their chunks.

SQLite is the source of truth (ADR-003). The vector index can be behind it (a file stays
``pending`` until the index file holding its vectors is saved) or hold leftovers after a crash
(vectors of chunks that were replaced or deleted); the pipeline compares the two and fixes both.

Every change to one file is one transaction, so a file is never half-written: the database holds
its old chunks or its new ones, never a mix. Functions that remove chunks return their ids, so the
caller can remove the same vectors from the vector index.

This module knows nothing about extractors or models: the pipeline turns their output into the
plain rows below, so search can read the database without importing them.
"""

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

import numpy as np
import numpy.typing as npt

from deepsearch.store.db import StoreError, get_meta, transaction

ChunkIds = npt.NDArray[np.int64]

_BATCH = 500
"""Chunk ids per ``IN (...)`` query, well under SQLite's limit on query parameters."""
_MODEL_KEYS = ("embed_model", "embed_revision", "embed_dims", "embed_engine")
LEGACY_ENGINE = "torch"
"""The engine of an index made before ``embed_engine`` was recorded (2026-12-10): all were
PyTorch."""


class FileStatus(StrEnum):
    PENDING = "pending"
    """Chunks stored, but their vectors are not in a saved vector index file yet. Redone after a
    crash."""
    INDEXED = "indexed"
    """Searchable."""
    EMPTY = "empty"
    """No text found, e.g. a scanned PDF (Phase 10 adds OCR)."""
    FAILED = "failed"
    """Couldn't be read; ``error`` says why. Tried again only when the file changes."""


@dataclass(frozen=True, slots=True)
class FileRecord:
    """What the database knows about a file: enough to tell whether it changed since."""

    id: int
    path: str
    size: int
    mtime_ns: int
    content_hash: str | None
    status: FileStatus


@dataclass(frozen=True, slots=True)
class FileFacts:
    """A file as it is on disk now, to be stored."""

    path: str
    """Absolute path, as the scanner found it."""
    ext: str
    size: int
    mtime_ns: int
    content_hash: str | None
    """sha256 of the content, or ``None`` when the file couldn't be read."""
    lang: str | None = None
    """The file's main language, once known."""
    category: str = "document"


@dataclass(frozen=True, slots=True)
class NewChunk:
    text: str
    locator_kind: str
    """What the locator counts: "page", "paragraph" or "line"."""
    locator_start: int
    locator_end: int
    lang: str


@dataclass(frozen=True, slots=True)
class WrittenFile:
    file_id: int
    status: FileStatus
    removed_chunk_ids: list[int]
    """The file's previous chunks: their vectors must be removed."""
    chunk_ids: list[int]
    """The new chunks, in order: their vectors are added under these ids."""


@dataclass(frozen=True, slots=True)
class ChunkRow:
    """A stored chunk with its file's path: what a search result shows."""

    id: int
    file_id: int
    path: str
    locator_kind: str
    locator_start: int
    locator_end: int
    text: str


@dataclass(frozen=True, slots=True)
class IndexModel:
    """The embedding model the stored vectors were made with, kept in ``meta``. Vectors of two
    models can't be compared, so search refuses to run with another one."""

    name: str
    revision: str
    dims: int
    engine: str = LEGACY_ENGINE
    """What ran the model (``ModelSettings.engine``): PyTorch and an int8 ONNX file give slightly
    different vectors for the same text, so they don't mix in one index either."""

    def as_meta(self) -> dict[str, str]:
        values = (self.name, self.revision, str(self.dims), self.engine)
        return dict(zip(_MODEL_KEYS, values, strict=True))


def index_model(conn: sqlite3.Connection) -> IndexModel | None:
    """The model of the stored vectors, or ``None`` if nothing was ever indexed."""
    name, revision, dims, engine = (get_meta(conn, key) for key in _MODEL_KEYS)
    if name is None or revision is None or dims is None:
        return None
    return IndexModel(name, revision, int(dims), engine or LEGACY_ENGINE)


def status_counts(conn: sqlite3.Connection) -> dict[FileStatus, int]:
    """How many files are in each state (every state is listed, with 0 if none)."""
    counts = dict.fromkeys(FileStatus, 0)
    for status, count in conn.execute("SELECT status, COUNT(*) FROM files GROUP BY status"):
        counts[FileStatus(status)] = int(count)
    return counts


@dataclass(frozen=True, slots=True)
class FailedFile:
    path: str
    error: str


@dataclass(frozen=True, slots=True)
class IndexSummary:
    """What ``deepsearch stats`` shows about the database."""

    files: dict[FileStatus, int]
    chunks: int
    indexed_bytes: int
    """Total size of the indexed files on disk (not of their text)."""
    last_indexed_at: str | None
    """When a file was last marked indexed (ISO 8601, UTC), or ``None``."""
    failed: list[FailedFile]
    """Failed files, by path, at most the number asked for."""


def summary(conn: sqlite3.Connection, *, failed_limit: int = 10) -> IndexSummary:
    """Counts and sizes of the index, and the first failed files with their errors."""
    chunks = conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
    indexed_bytes, last_indexed_at = conn.execute(
        "SELECT COALESCE(SUM(size), 0), MAX(indexed_at) FROM files WHERE status = 'indexed'"
    ).fetchone()
    failed = [
        FailedFile(path, error or "")
        for path, error in conn.execute(
            "SELECT path, error FROM files WHERE status = 'failed' ORDER BY path LIMIT ?",
            (failed_limit,),
        )
    ]
    return IndexSummary(
        files=status_counts(conn),
        chunks=int(chunks),
        indexed_bytes=int(indexed_bytes),
        last_indexed_at=last_indexed_at,
        failed=failed,
    )


def indexed_chunk_rows(conn: sqlite3.Connection, chunk_ids: Sequence[int]) -> dict[int, ChunkRow]:
    """The chunks with these ids that belong to ``indexed`` files, by id. Other ids are left out:
    leftovers of a crash, or files whose vectors aren't saved yet."""
    rows: dict[int, ChunkRow] = {}
    for start in range(0, len(chunk_ids), _BATCH):
        batch = chunk_ids[start : start + _BATCH]
        cursor = conn.execute(
            "SELECT chunks.id, chunks.file_id, files.path, chunks.locator_kind,"
            " chunks.locator_start, chunks.locator_end, chunks.text"
            " FROM chunks JOIN files ON files.id = chunks.file_id"
            f" WHERE files.status = 'indexed' AND chunks.id IN ({', '.join('?' * len(batch))})",
            tuple(batch),
        )
        for row in cursor:
            rows[row[0]] = ChunkRow(*row)
    return rows


def file_records(conn: sqlite3.Connection) -> dict[str, FileRecord]:
    """Every file in the database, by path."""
    rows = conn.execute("SELECT id, path, size, mtime_ns, content_hash, status FROM files")
    return {
        row["path"]: FileRecord(
            id=row["id"],
            path=row["path"],
            size=row["size"],
            mtime_ns=row["mtime_ns"],
            content_hash=row["content_hash"],
            status=FileStatus(row["status"]),
        )
        for row in rows
    }


def write_file(
    conn: sqlite3.Connection,
    file: FileFacts,
    chunks: Sequence[NewChunk],
    *,
    now: datetime | None = None,
) -> WrittenFile:
    """Store a file and its chunks in place of what was stored for it before.

    With chunks, the file is ``pending`` until :func:`mark_indexed`; without, it is ``empty``.
    """
    status = FileStatus.PENDING if chunks else FileStatus.EMPTY
    done_at = None if chunks else _timestamp(now)
    with transaction(conn):
        file_id = _upsert(conn, file, status, error=None, indexed_at=done_at)
        removed = _delete_chunks(conn, file_id)
        new_ids = [
            _insert_chunk(conn, file_id, ordinal, chunk) for ordinal, chunk in enumerate(chunks)
        ]
    return WrittenFile(file_id, status, removed, new_ids)


def write_failure(conn: sqlite3.Connection, file: FileFacts, error: str) -> WrittenFile:
    """Record that a file couldn't be read, and drop what was stored for it before."""
    with transaction(conn):
        file_id = _upsert(conn, file, FileStatus.FAILED, error=error, indexed_at=None)
        removed = _delete_chunks(conn, file_id)
    return WrittenFile(file_id, FileStatus.FAILED, removed, [])


def update_stat(conn: sqlite3.Connection, file_id: int, size: int, mtime_ns: int) -> None:
    """A file was touched (new modification time) but its content is the same: remember the new
    values, so it isn't read again next time, and redo nothing."""
    conn.execute("UPDATE files SET size = ?, mtime_ns = ? WHERE id = ?", (size, mtime_ns, file_id))


def mark_indexed(
    conn: sqlite3.Connection,
    file_ids: Sequence[int],
    embed_model: str,
    *,
    now: datetime | None = None,
) -> int:
    """Mark files searchable: call it only after the vector index holding their vectors is saved.

    Only ``pending`` files change. Returns how many did.
    """
    done_at = _timestamp(now)
    with transaction(conn):
        cursor = conn.executemany(
            "UPDATE files SET status = 'indexed', indexed_at = ?, embed_model = ?"
            " WHERE id = ? AND status = 'pending'",
            [(done_at, embed_model, file_id) for file_id in file_ids],
        )
    return cursor.rowcount


def mark_pending(conn: sqlite3.Connection, file_ids: Sequence[int]) -> int:
    """Send indexed files back to be embedded again: their vectors are missing from the vector
    index (it was lost, or made by another model). Returns how many changed."""
    with transaction(conn):
        cursor = conn.executemany(
            "UPDATE files SET status = 'pending', indexed_at = NULL, embed_model = NULL"
            " WHERE id = ? AND status = 'indexed'",
            [(file_id,) for file_id in file_ids],
        )
    return cursor.rowcount


def delete_files(conn: sqlite3.Connection, file_ids: Sequence[int]) -> list[int]:
    """Forget files (deleted from disk, or now excluded) and their chunks. Returns the chunk ids."""
    removed: list[int] = []
    with transaction(conn):
        for file_id in file_ids:
            removed.extend(_delete_chunks(conn, file_id))
            conn.execute("DELETE FROM files WHERE id = ?", (file_id,))
    return removed


def chunk_ids(conn: sqlite3.Connection) -> ChunkIds:
    """Every chunk id, smallest first. A vector whose id isn't here is a leftover."""
    rows = conn.execute("SELECT id FROM chunks ORDER BY id")
    return np.fromiter((row[0] for row in rows), dtype=np.int64)


def indexed_chunks(conn: sqlite3.Connection) -> tuple[ChunkIds, ChunkIds]:
    """The chunks of ``indexed`` files, which must all have a vector: their ids, and each one's
    file id (same order). Arrays, not lists: a gigabyte of text has ~700,000 chunks."""
    rows = conn.execute(
        "SELECT chunks.id, chunks.file_id FROM chunks JOIN files ON files.id = chunks.file_id"
        " WHERE files.status = 'indexed' ORDER BY chunks.id"
    )
    pairs = np.fromiter((value for row in rows for value in row), dtype=np.int64).reshape(-1, 2)
    return pairs[:, 0].copy(), pairs[:, 1].copy()


def _upsert(
    conn: sqlite3.Connection,
    file: FileFacts,
    status: FileStatus,
    *,
    error: str | None,
    indexed_at: str | None,
) -> int:
    """Insert the file, or update it if its path is known. Returns its id, which never changes."""
    cursor = conn.execute(
        "INSERT INTO files (path, ext, category, size, mtime_ns, content_hash, lang, status,"
        " error, indexed_at, embed_model) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)"
        " ON CONFLICT (path) DO UPDATE SET ext = excluded.ext, category = excluded.category,"
        " size = excluded.size, mtime_ns = excluded.mtime_ns,"
        " content_hash = excluded.content_hash, lang = excluded.lang, status = excluded.status,"
        " error = excluded.error, indexed_at = excluded.indexed_at, embed_model = NULL"
        " RETURNING id",
        (
            file.path,
            file.ext,
            file.category,
            file.size,
            file.mtime_ns,
            file.content_hash,
            file.lang,
            status.value,
            error,
            indexed_at,
        ),
    )
    return _returned_id(cursor)


def _delete_chunks(conn: sqlite3.Connection, file_id: int) -> list[int]:
    rows = conn.execute("SELECT id FROM chunks WHERE file_id = ? ORDER BY id", (file_id,))
    removed = [int(row[0]) for row in rows]
    conn.execute("DELETE FROM chunks WHERE file_id = ?", (file_id,))
    return removed


def _insert_chunk(conn: sqlite3.Connection, file_id: int, ordinal: int, chunk: NewChunk) -> int:
    cursor = conn.execute(
        "INSERT INTO chunks (file_id, ordinal, locator_kind, locator_start, locator_end, text,"
        " lang) VALUES (?, ?, ?, ?, ?, ?, ?) RETURNING id",
        (
            file_id,
            ordinal,
            chunk.locator_kind,
            chunk.locator_start,
            chunk.locator_end,
            chunk.text,
            chunk.lang,
        ),
    )
    return _returned_id(cursor)


def _returned_id(cursor: sqlite3.Cursor) -> int:
    # fetchall(), not fetchone(): the statement must run to its end before the transaction commits.
    rows = cursor.fetchall()
    if len(rows) != 1:  # pragma: no cover - an INSERT ... RETURNING returns exactly one row
        raise StoreError(f"expected one id, got {len(rows)} rows")
    return int(rows[0][0])


def _timestamp(now: datetime | None) -> str:
    """ISO 8601 in UTC, to the second: ``2026-12-07T10:15:00+00:00``."""
    return (now or datetime.now(UTC)).astimezone(UTC).isoformat(timespec="seconds")
