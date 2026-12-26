"""The rows of the index database: which files are indexed, in what state, and their chunks.

SQLite is the source of truth (ADR-003). The vector index can be behind it (a file stays
``pending`` until the index file holding its vectors is saved) or hold leftovers after a crash
(vectors of chunks that were replaced or deleted); the pipeline compares the two and fixes both.

Files with the same content share one copy of their chunks and vectors (ADR-016): the chunks belong
to a **content** (the sha256 of a file's bytes), and each file points to its content. Copies of a
content are always in the same state (``pending``, ``indexed`` or ``empty``): the functions below
change them together. A content is removed with its chunks when no file holds it any more.

Every change to one file is one transaction, so a file is never half-written: the database holds
its old chunks or its new ones, never a mix. Functions that remove chunks return their ids, so the
caller can remove the same vectors from the vector index.

This module knows nothing about extractors or models: the pipeline turns their output into the
plain rows below, so search can read the database without importing them.
"""

import json
import os
import sqlite3
from collections.abc import Collection, Container, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

import numpy as np
import numpy.typing as npt

from deepsearch.store import chunk_text, keywords, name_index
from deepsearch.store.chunk_text import ChunkTextStore
from deepsearch.store.db import StoreError, delete_meta, get_meta, transaction
from deepsearch.store.filters import inside

ChunkIds = npt.NDArray[np.int64]

_BATCH = 500
"""Chunk ids per ``IN (...)`` query, well under SQLite's limit on query parameters."""
_MODEL_KEYS = ("embed_model", "embed_revision", "embed_dims", "embed_engine")
LEGACY_ENGINE = "torch"
"""The engine of an index made before ``embed_engine`` was recorded (2026-12-10): all were
PyTorch."""


class FileStatus(StrEnum):
    PENDING = "pending"
    """Text read and chunks stored, so keyword and name search find it; its vectors are not in a
    saved vector index file yet. After a crash only the embedding is redone (ADR-023)."""
    INDEXED = "indexed"
    """Searchable."""
    EMPTY = "empty"
    """No text found, e.g. a scanned PDF (Phase 12 adds OCR)."""
    FAILED = "failed"
    """Couldn't be read; ``error`` says why. Tried again only when the file changes."""
    NAME_ONLY = "name_only"
    """Its text isn't read (unsupported type, too large, online-only): found by its name only
    (Phase 3)."""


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
    """What the locator counts: "page", "paragraph", "line" or "image" (a photo: one unit)."""
    locator_start: int
    locator_end: int
    lang: str
    vector: bool = True
    """Whether the chunk gets a vector. A long file's chunks past ``chunking.max_chunks_per_file``
    don't: they are kept for keyword search (ADR-004 amendment)."""


@dataclass(frozen=True, slots=True)
class WrittenFile:
    file_id: int
    status: FileStatus
    removed_chunk_ids: list[int]
    """Chunks no file holds any more (the file's previous content, or the old chunks of the
    content written again): their vectors must be removed."""
    chunk_ids: list[int]
    """The new chunks, in order: their vectors are added under these ids."""
    content_id: int | None = None
    """The content the file now holds; ``None`` for a failed file."""
    reusable: list[tuple[int, int]] = field(default_factory=list[tuple[int, int]])
    """``(new chunk id, old chunk id)``: new chunks with the same text as a chunk the file held
    before, whose vector (if the vector index has it) can be copied instead of embedding the text
    again (ADR-017). Read before the old chunks go, so the caller copies before it removes."""


@dataclass(frozen=True, slots=True)
class StoredContent:
    """A content already in the database, which another file with the same bytes can share."""

    id: int
    status: FileStatus
    """The state its files share: ``pending``, ``indexed`` or ``empty``."""


@dataclass(frozen=True, slots=True)
class ChunkRow:
    """A stored chunk with the paths of the indexed files holding it: what a search result
    shows."""

    id: int
    content_id: int
    paths: tuple[str, ...]
    """Every indexed file with this content, by path (copies, ADR-016)."""
    locator_kind: str
    locator_start: int
    locator_end: int
    stored_text: str
    """The text as stored: the text itself, or empty when ``packed`` holds it (ADR-018)."""
    packed: bytes | None = None

    @property
    def text(self) -> str:
        """The chunk's text, unpacked only when read: a search loads hundreds of rows to find
        each file's best chunk, but shows the text of about ten."""
        return chunk_text.unpack(self.stored_text, self.packed)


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


REBUILD_KEY = "vectors_rebuild"
"""``meta`` key set while every file is embedded again because the model (``model``) or the chunk
sizes (``chunks``) changed; removed once no file waits for a vector (ADR-023 step 9)."""


def rebuild_reason(conn: sqlite3.Connection) -> str | None:
    """``model`` or ``chunks`` while every file is embedded again after that change, else
    ``None``."""
    return get_meta(conn, REBUILD_KEY)


def end_rebuild(conn: sqlite3.Connection) -> bool:
    """Forget the rebuild once no file waits for a vector. Returns whether it ended now."""
    if get_meta(conn, REBUILD_KEY) is None or status_counts(conn)[FileStatus.PENDING]:
        return False
    with transaction(conn):
        delete_meta(conn, REBUILD_KEY)
    return True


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
    copies: int = 0
    """Indexed files whose content another indexed file already holds: they share its chunks."""
    keyword_only: int = 0
    """Chunks kept without a vector, past a long file's cap (included in ``chunks``)."""


def summary(conn: sqlite3.Connection, *, failed_limit: int = 10) -> IndexSummary:
    """Counts and sizes of the index, and the first failed files with their errors."""
    chunks, keyword_only = conn.execute(
        "SELECT COUNT(*), COUNT(*) - COALESCE(SUM(vector), 0) FROM chunks"
    ).fetchone()
    indexed_bytes, last_indexed_at, copies = conn.execute(
        "SELECT COALESCE(SUM(size), 0), MAX(indexed_at), COUNT(*) - COUNT(DISTINCT content_id)"
        " FROM files WHERE status = 'indexed'"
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
        copies=int(copies),
        keyword_only=int(keyword_only),
    )


def searchable_chunk_rows(
    conn: sqlite3.Connection, chunk_ids: Sequence[int], *, files: Container[int] | None = None
) -> dict[int, ChunkRow]:
    """The chunks with these ids that belong to searchable files, by id, each with the paths of
    all its files: ``indexed`` files, and ``pending`` ones, which keyword search finds before their
    vectors are saved (ADR-023). Other ids are left out: leftovers of a crash. With ``files``, only
    those files count: a chunk keeps the paths that are among them."""
    found: dict[int, tuple[Any, ...]] = {}
    paths: dict[int, list[str]] = {}
    for start in range(0, len(chunk_ids), _BATCH):
        batch = chunk_ids[start : start + _BATCH]
        cursor = conn.execute(
            "SELECT chunks.id, chunks.content_id, files.path, chunks.locator_kind,"
            " chunks.locator_start, chunks.locator_end, chunks.text, chunks.text_zlib, files.id"
            " FROM chunks JOIN files ON files.content_id = chunks.content_id"
            " WHERE files.status IN ('indexed', 'pending')"
            f" AND chunks.id IN ({', '.join('?' * len(batch))})"
            " ORDER BY chunks.id, files.path",
            tuple(batch),
        )
        for chunk_id, content_id, path, kind, first, last, text, packed, file_id in cursor:
            if files is not None and file_id not in files:
                continue
            if chunk_id not in found:
                found[chunk_id] = (content_id, kind, first, last, text, packed)
            paths.setdefault(chunk_id, []).append(path)
    return {
        chunk_id: ChunkRow(
            chunk_id, content_id, tuple(paths[chunk_id]), kind, first, last, text, packed
        )
        for chunk_id, (content_id, kind, first, last, text, packed) in found.items()
    }


def neighbours(conn: sqlite3.Connection, chunk_id: int, each_way: int) -> list[int]:
    """The ids of the chunk and of up to ``each_way`` chunks before and after it in the same
    content, in reading order; empty when there is no such chunk."""
    rows = conn.execute(
        "SELECT near.id FROM chunks AS this JOIN chunks AS near"
        " ON near.content_id = this.content_id"
        " AND near.ordinal BETWEEN this.ordinal - ? AND this.ordinal + ?"
        " WHERE this.id = ? ORDER BY near.ordinal",
        (each_way, each_way, chunk_id),
    )
    return [int(row[0]) for row in rows]


def file_record(conn: sqlite3.Connection, file_id: int) -> FileRecord | None:
    """The file with this id, or ``None``."""
    row = conn.execute(
        "SELECT id, path, size, mtime_ns, content_hash, status FROM files WHERE id = ?", (file_id,)
    ).fetchone()
    if row is None:
        return None
    return FileRecord(
        id=row["id"],
        path=row["path"],
        size=row["size"],
        mtime_ns=row["mtime_ns"],
        content_hash=row["content_hash"],
        status=FileStatus(row["status"]),
    )


def file_record_at(conn: sqlite3.Connection, path: str) -> FileRecord | None:
    """The file at this path, or ``None``."""
    row = conn.execute("SELECT id FROM files WHERE path = ?", (path,)).fetchone()
    return None if row is None else file_record(conn, int(row[0]))


@dataclass(frozen=True, slots=True)
class PendingFile:
    """A file whose content waits for its vectors (ADR-023)."""

    id: int
    content_id: int
    path: str
    size: int
    mtime_ns: int


def pending_files(conn: sqlite3.Connection) -> list[PendingFile]:
    """The ``pending`` files, smallest first: the embedding pass's queue (the caller may put
    some first). Copies are all listed; the caller embeds each content once."""
    rows = conn.execute(
        "SELECT id, content_id, path, size, mtime_ns FROM files"
        " WHERE status = 'pending' AND content_id IS NOT NULL ORDER BY size, path"
    )
    return [
        PendingFile(int(row[0]), int(row[1]), str(row[2]), int(row[3]), int(row[4])) for row in rows
    ]


@dataclass(frozen=True, slots=True)
class ChunkToEmbed:
    id: int
    ordinal: int
    text: str


def chunks_to_embed(conn: sqlite3.Connection, content_id: int) -> list[ChunkToEmbed]:
    """The chunks of a content that get a vector, in order (a long file's chunks past the cap
    don't, ADR-004 amendment)."""
    rows = conn.execute(
        "SELECT id, ordinal, text, text_zlib FROM chunks"
        " WHERE content_id = ? AND vector = 1 ORDER BY ordinal",
        (content_id,),
    )
    return [
        ChunkToEmbed(int(row[0]), int(row[1]), chunk_text.unpack(row[2], row[3])) for row in rows
    ]


def paths_of_contents(
    conn: sqlite3.Connection, content_ids: Sequence[int]
) -> list[tuple[str, int]]:
    """One file per content, as ``(path, size)``: reading it again redoes the content for every
    copy."""
    found: list[tuple[str, int]] = []
    for start in range(0, len(content_ids), _BATCH):
        batch = content_ids[start : start + _BATCH]
        cursor = conn.execute(
            "SELECT path, size FROM files WHERE id IN (SELECT MIN(id) FROM files"
            f" WHERE content_id IN ({', '.join('?' * len(batch))}) GROUP BY content_id)",
            tuple(batch),
        )
        found.extend((str(row[0]), int(row[1])) for row in cursor)
    return sorted(found)


def files_holding(conn: sqlite3.Connection, content_ids: Sequence[int]) -> int:
    """How many files hold these contents (copies count)."""
    total = 0
    for start in range(0, len(content_ids), _BATCH):
        batch = content_ids[start : start + _BATCH]
        row = conn.execute(
            f"SELECT COUNT(*) FROM files WHERE content_id IN ({', '.join('?' * len(batch))})",
            tuple(batch),
        ).fetchone()
        total += int(row[0])
    return total


def file_ids(conn: sqlite3.Connection, paths: Sequence[str]) -> dict[str, int]:
    """The ids of the files with these paths; unknown paths are left out."""
    found: dict[str, int] = {}
    for start in range(0, len(paths), _BATCH):
        batch = paths[start : start + _BATCH]
        cursor = conn.execute(
            f"SELECT path, id FROM files WHERE path IN ({', '.join('?' * len(batch))})",
            tuple(batch),
        )
        found.update({str(path): int(file_id) for path, file_id in cursor})
    return found


@dataclass(frozen=True, slots=True)
class SizeAndDate:
    """What the index knows of a file besides its text."""

    size: int
    modified_ns: int


def sizes_and_dates(conn: sqlite3.Connection, paths: Sequence[str]) -> dict[str, SizeAndDate]:
    """The size and last change of the files with these paths; unknown paths are left out."""
    rows = conn.execute(
        "SELECT path, size, mtime_ns FROM files WHERE path IN (SELECT value FROM json_each(?))",
        (json.dumps(list(paths)),),
    )
    return {str(path): SizeAndDate(int(size), int(modified)) for path, size, modified in rows}


def paths_of(conn: sqlite3.Connection, file_ids: Collection[int]) -> list[str]:
    """The paths of these files, in no particular order."""
    rows = conn.execute(
        "SELECT path FROM files WHERE id IN (SELECT value FROM json_each(?))",
        (json.dumps(list(file_ids)),),
    )
    return [str(row[0]) for row in rows]


def last_indexed(conn: sqlite3.Connection, file_ids: Collection[int]) -> str | None:
    """When the last of these files was indexed; ``None`` when none was."""
    row = conn.execute(
        "SELECT MAX(indexed_at) FROM files WHERE id IN (SELECT value FROM json_each(?))",
        (json.dumps(sorted(file_ids)),),
    ).fetchone()
    return None if row[0] is None else str(row[0])


def paths_with_chunks(conn: sqlite3.Connection, chunk_ids: Sequence[int]) -> set[str]:
    """The files that hold any of these passages, copies included."""
    rows = conn.execute(
        "SELECT DISTINCT files.path FROM chunks JOIN files ON files.content_id = chunks.content_id"
        " WHERE chunks.id IN (SELECT value FROM json_each(?))",
        (json.dumps(list(chunk_ids)),),
    )
    return {str(row[0]) for row in rows}


def folders_inside(conn: sqlite3.Connection, root: str, limit: int) -> list[str]:
    """The names of the folders right inside ``root`` that hold a file of the index, by name."""
    start, end = inside(root)
    rows = conn.execute(
        "SELECT DISTINCT substr(rest, 1, instr(rest, ?) - 1) AS folder FROM"
        " (SELECT substr(path, ?) AS rest FROM files WHERE path >= ? AND path < ?)"
        " WHERE instr(rest, ?) > 0 ORDER BY folder COLLATE NOCASE, folder LIMIT ?",
        (os.sep, len(start) + 1, start, end, os.sep, limit),
    )
    return [str(row[0]) for row in rows]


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


def find_content(
    conn: sqlite3.Connection, content_hash: str, *, other_than: str
) -> StoredContent | None:
    """The stored content with this hash, held by a file other than the path ``other_than``; or
    ``None``. A file with the same bytes can share it instead of being read and embedded."""
    row = conn.execute(
        "SELECT contents.id, files.status FROM contents"
        " JOIN files ON files.content_id = contents.id"
        " WHERE contents.hash = ? AND files.path != ? LIMIT 1",
        (content_hash, other_than),
    ).fetchone()
    return None if row is None else StoredContent(int(row[0]), FileStatus(row[1]))


def write_file(
    conn: sqlite3.Connection,
    file: FileFacts,
    chunks: Sequence[NewChunk],
    *,
    now: datetime | None = None,
    text_store: ChunkTextStore = chunk_text.DEFAULT,
) -> WrittenFile:
    """Store a file and the chunks of its content, in place of what was stored for it before.
    The chunk text is stored the way ``text_store`` does (ADR-018).

    With chunks, the file is ``pending`` until :func:`mark_indexed`; without, it is ``empty``. If
    other files hold the same content, its chunks are replaced for them too, and they take the
    same state.

    New chunks whose text the file held before are listed in ``reusable`` (ADR-017).
    """
    if file.content_hash is None:
        raise ValueError(f"a file whose text was read needs its content hash: {file.path}")
    status = FileStatus.PENDING if chunks else FileStatus.EMPTY
    done_at = None if chunks else _timestamp(now)
    with transaction(conn):
        previous = _content_of(conn, file.path)
        content_id = _content_id(conn, file.content_hash)
        first, rest = _reusable(conn, file.path, {previous, content_id})
        removed = _delete_chunks(conn, content_id)
        new_ids = [
            _insert_chunk(conn, content_id, ordinal, chunk, text_store)
            for ordinal, chunk in enumerate(chunks)
        ]
        reusable = [
            (new_id, old_id)
            for ordinal, (new_id, chunk) in enumerate(zip(new_ids, chunks, strict=True))
            if chunk.vector
            and (old_id := (first if ordinal == 0 else rest).get(chunk.text)) is not None
        ]
        keywords.add(conn, ((i, c.text, c.lang) for i, c in zip(new_ids, chunks, strict=True)))
        file_id = _upsert(conn, file, status, error=None, indexed_at=done_at, content_id=content_id)
        conn.execute(  # the copies: same chunks, so the same state
            "UPDATE files SET status = ?, indexed_at = ?, embed_model = NULL"
            " WHERE content_id = ? AND id != ?",
            (status.value, done_at, content_id, file_id),
        )
        removed += _release(conn, previous, keep=content_id)
    return WrittenFile(file_id, status, removed, new_ids, content_id, reusable)


def set_photo_text(
    conn: sqlite3.Connection,
    content_id: int,
    chunks: Sequence[NewChunk],
    *,
    text_store: ChunkTextStore = chunk_text.DEFAULT,
) -> tuple[list[int], list[int]]:
    """Store the text read in a photo after the photo's own chunk, in place of text read before.
    That first chunk stays as it is: the photo's vector and thumbnail hang on it.

    The files holding the photo are ``pending`` until :func:`mark_indexed` (they stay
    searchable). Returns the removed chunk ids and the new ones; nothing changes when there was
    no text and there is none now."""
    with transaction(conn):
        rows = conn.execute(
            "SELECT id FROM chunks WHERE content_id = ? AND locator_kind = 'photo_text'",
            (content_id,),
        )
        removed = [int(row[0]) for row in rows]
        if not removed and not chunks:
            return [], []
        conn.executemany("DELETE FROM chunks WHERE id = ?", [(chunk,) for chunk in removed])
        keywords.remove(conn, removed)
        new_ids = [
            _insert_chunk(conn, content_id, ordinal, chunk, text_store)
            for ordinal, chunk in enumerate(chunks, start=1)
        ]
        keywords.add(conn, ((i, c.text, c.lang) for i, c in zip(new_ids, chunks, strict=True)))
        conn.execute(
            "UPDATE files SET status = 'pending', indexed_at = NULL, embed_model = NULL"
            " WHERE content_id = ? AND status = 'indexed'",
            (content_id,),
        )
    return removed, new_ids


def link_file(conn: sqlite3.Connection, file: FileFacts, content_id: int) -> WrittenFile:
    """Store a file as one more copy of a stored content (:func:`find_content`): it shares its
    chunks and vectors and takes its state, and nothing is read or embedded."""
    with transaction(conn):
        copy = conn.execute(
            "SELECT status, indexed_at, embed_model FROM files"
            " WHERE content_id = ? AND path != ? LIMIT 1",
            (content_id, file.path),
        ).fetchone()
        if copy is None:
            raise StoreError(f"no other file holds content {content_id}")
        status = FileStatus(copy["status"])
        previous = _content_of(conn, file.path)
        file_id = _upsert(
            conn,
            file,
            status,
            error=None,
            indexed_at=copy["indexed_at"],
            content_id=content_id,
            embed_model=copy["embed_model"],
        )
        removed = _release(conn, previous, keep=content_id)
    return WrittenFile(file_id, status, removed, [], content_id)


def write_failure(conn: sqlite3.Connection, file: FileFacts, error: str) -> WrittenFile:
    """Record that a file couldn't be read, and drop what was stored for it before (its content's
    chunks, unless a copy still holds them)."""
    with transaction(conn):
        previous = _content_of(conn, file.path)
        file_id = _upsert(
            conn, file, FileStatus.FAILED, error=error, indexed_at=None, content_id=None
        )
        removed = _release(conn, previous)
    return WrittenFile(file_id, FileStatus.FAILED, removed, [])


def write_name_only(conn: sqlite3.Connection, file: FileFacts) -> WrittenFile:
    """Keep a file by its name only: its text isn't read (unsupported type, too large,
    online-only). Drops what was stored for it before, as for a failure."""
    with transaction(conn):
        previous = _content_of(conn, file.path)
        file_id = _upsert(
            conn, file, FileStatus.NAME_ONLY, error=None, indexed_at=None, content_id=None
        )
        removed = _release(conn, previous)
    return WrittenFile(file_id, FileStatus.NAME_ONLY, removed, [])


def update_stat(conn: sqlite3.Connection, file_id: int, size: int, mtime_ns: int) -> None:
    """A file was touched (new modification time) but its content is the same: remember the new
    values, so it isn't read again next time, and redo nothing."""
    conn.execute("UPDATE files SET size = ?, mtime_ns = ? WHERE id = ?", (size, mtime_ns, file_id))


@dataclass(frozen=True, slots=True)
class StaleTitle:
    """A content whose first chunk's vector carries the name of a file that holds it no more
    (renamed, moved or deleted), while another file still does (ADR-023 step 6)."""

    content_id: int
    chunk_id: int
    text: str
    """The first chunk's text."""
    path: str
    """The file whose name it should carry now."""


def stale_titles(conn: sqlite3.Connection) -> list[StaleTitle]:
    """The contents whose first chunk needs embedding again with another file's name. Only
    searchable contents count: a ``pending`` one is embedded whole anyway."""
    rows = conn.execute(
        "SELECT contents.id, chunks.id, chunks.text, chunks.text_zlib,"
        "  (SELECT path FROM files WHERE files.content_id = contents.id"
        "   AND files.status = 'indexed' ORDER BY files.id LIMIT 1) AS now_path"
        " FROM contents JOIN chunks ON chunks.content_id = contents.id"
        "  AND chunks.ordinal = 0 AND chunks.vector = 1"
        " WHERE contents.title_path IS NOT NULL"
        "  AND NOT EXISTS (SELECT 1 FROM files WHERE files.content_id = contents.id"
        "   AND files.path = contents.title_path)"
        "  AND now_path IS NOT NULL"
        " ORDER BY contents.id"
    )
    return [
        StaleTitle(int(row[0]), int(row[1]), chunk_text.unpack(row[2], row[3]), str(row[4]))
        for row in rows
    ]


def set_title_paths(conn: sqlite3.Connection, titles: Sequence[tuple[int, str]]) -> None:
    """Record whose name each content's first chunk now carries: call it only after the vector
    index holding those vectors is saved."""
    with transaction(conn):
        conn.executemany(
            "UPDATE contents SET title_path = ? WHERE id = ?",
            [(path, content_id) for content_id, path in titles],
        )


def existing_files(conn: sqlite3.Connection, file_ids: Sequence[int]) -> list[int]:
    """Those of ``file_ids`` still in the index."""
    found: list[int] = []
    for start in range(0, len(file_ids), 500):  # SQLite's limit on parameters
        batch = file_ids[start : start + 500]
        marks = ",".join("?" * len(batch))
        rows = conn.execute(f"SELECT id FROM files WHERE id IN ({marks})", batch)
        found.extend(int(row[0]) for row in rows)
    return found


def mark_indexed(
    conn: sqlite3.Connection,
    file_ids: Sequence[int],
    embed_model: str,
    *,
    now: datetime | None = None,
) -> int:
    """Mark files searchable, with every copy of their content: call it only after the vector
    index holding their vectors is saved.

    Only ``pending`` files change. Returns how many did.
    """
    done_at = _timestamp(now)
    with transaction(conn):
        cursor = conn.executemany(
            "UPDATE files SET status = 'indexed', indexed_at = ?, embed_model = ?"
            " WHERE status = 'pending'"
            " AND content_id = (SELECT content_id FROM files WHERE id = ?)",
            [(done_at, embed_model, file_id) for file_id in file_ids],
        )
    return cursor.rowcount


def mark_pending(conn: sqlite3.Connection, content_ids: Sequence[int]) -> int:
    """Send the indexed files holding these contents back to be embedded again: their vectors
    are missing from the vector index (it was lost, or made by another model). Returns how many
    files changed."""
    with transaction(conn):
        cursor = conn.executemany(
            "UPDATE files SET status = 'pending', indexed_at = NULL, embed_model = NULL"
            " WHERE content_id = ? AND status = 'indexed'",
            [(content_id,) for content_id in content_ids],
        )
    return cursor.rowcount


def delete_files(conn: sqlite3.Connection, file_ids: Sequence[int]) -> list[int]:
    """Forget files (deleted from disk, or now excluded), and the chunks no other file holds.
    Returns those chunk ids."""
    removed: list[int] = []
    with transaction(conn):
        for file_id in file_ids:
            row = conn.execute("SELECT content_id FROM files WHERE id = ?", (file_id,)).fetchone()
            conn.execute("DELETE FROM files WHERE id = ?", (file_id,))
            if row is not None:
                removed.extend(_release(conn, row[0]))
        name_index.remove(conn, file_ids)
    return removed


def chunk_ids(conn: sqlite3.Connection) -> ChunkIds:
    """Every chunk id, smallest first. A vector whose id isn't here is a leftover."""
    rows = conn.execute("SELECT id FROM chunks ORDER BY id")
    return np.fromiter((row[0] for row in rows), dtype=np.int64)


def indexed_chunks(conn: sqlite3.Connection) -> tuple[ChunkIds, ChunkIds]:
    """The chunks of ``indexed`` files that must have a vector: their ids, and each one's content
    id (same order). Arrays, not lists: a gigabyte of text has ~700,000 chunks."""
    rows = conn.execute(
        "SELECT id, content_id FROM chunks"
        " WHERE vector = 1"
        " AND content_id IN (SELECT content_id FROM files WHERE status = 'indexed')"
        " ORDER BY id"
    )
    pairs = np.fromiter((value for row in rows for value in row), dtype=np.int64).reshape(-1, 2)
    return pairs[:, 0].copy(), pairs[:, 1].copy()


def contents_longer_than(conn: sqlite3.Connection, chunks: int) -> list[int]:
    """The contents with more than ``chunks`` chunks: a change of the per-file cap affects only
    them."""
    rows = conn.execute(
        "SELECT content_id FROM chunks GROUP BY content_id HAVING COUNT(*) > ? ORDER BY content_id",
        (chunks,),
    )
    return [int(row[0]) for row in rows]


def contents_with_text_of_at_least(conn: sqlite3.Connection, size: int) -> list[int]:
    """The contents whose chunks hold at least ``size`` bytes of text (UTF-8): a change of the
    per-file text cap affects only them."""
    totals: dict[int, int] = {}
    for content_id, text, packed in conn.execute(
        "SELECT content_id, text, text_zlib FROM chunks"
    ):  # in Python: compressed text has to be unpacked to be measured
        length = len(chunk_text.unpack(text, packed).encode("utf-8"))
        totals[content_id] = totals.get(content_id, 0) + length
    return sorted(content_id for content_id, total in totals.items() if total >= size)


def _upsert(
    conn: sqlite3.Connection,
    file: FileFacts,
    status: FileStatus,
    *,
    error: str | None,
    indexed_at: str | None,
    content_id: int | None,
    embed_model: str | None = None,
) -> int:
    """Insert the file, or update it if its path is known. Returns its id, which never changes.
    A new file is added to the name index (its path, so its name, never changes)."""
    known = conn.execute("SELECT 1 FROM files WHERE path = ?", (file.path,)).fetchone()
    cursor = conn.execute(
        "INSERT INTO files (path, ext, category, size, mtime_ns, content_hash, lang, status,"
        " error, indexed_at, embed_model, content_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
        " ON CONFLICT (path) DO UPDATE SET ext = excluded.ext, category = excluded.category,"
        " size = excluded.size, mtime_ns = excluded.mtime_ns,"
        " content_hash = excluded.content_hash, lang = excluded.lang, status = excluded.status,"
        " error = excluded.error, indexed_at = excluded.indexed_at,"
        " embed_model = excluded.embed_model, content_id = excluded.content_id"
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
            embed_model,
            content_id,
        ),
    )
    file_id = _returned_id(cursor)
    if known is None:
        name_index.add(conn, [(file_id, file.path)])
    return file_id


def _content_of(conn: sqlite3.Connection, path: str) -> int | None:
    """The content the file at ``path`` holds now, if any."""
    row = conn.execute("SELECT content_id FROM files WHERE path = ?", (path,)).fetchone()
    return None if row is None or row[0] is None else int(row[0])


def _content_id(conn: sqlite3.Connection, content_hash: str) -> int:
    """The id of the content with this hash, added if new."""
    cursor = conn.execute(
        "INSERT INTO contents (hash) VALUES (?)"
        " ON CONFLICT (hash) DO UPDATE SET hash = excluded.hash RETURNING id",
        (content_hash,),
    )
    return _returned_id(cursor)


def _release(
    conn: sqlite3.Connection, content_id: int | None, *, keep: int | None = None
) -> list[int]:
    """Remove a content and its chunks if no file holds it any more (and it isn't ``keep``).
    Returns the removed chunk ids."""
    if content_id is None or content_id == keep:
        return []
    held = conn.execute("SELECT 1 FROM files WHERE content_id = ? LIMIT 1", (content_id,))
    if held.fetchone() is not None:
        return []
    removed = _delete_chunks(conn, content_id)
    conn.execute("DELETE FROM contents WHERE id = ?", (content_id,))
    return removed


def _reusable(
    conn: sqlite3.Connection, path: str, content_ids: set[int | None]
) -> tuple[dict[str, int], dict[str, int]]:
    """The chunks with a vector of these contents (what the file at ``path`` held, and what is
    stored for its new content), by text: ``(first chunks, other chunks)``.

    A first chunk's vector also carries a file's name and folder (its title), so it is offered
    only where it carries this file's (``contents.title_path``); the other chunks' vectors depend
    on their text alone. Chunk ids are never reused and every change of model or chunk settings
    starts an empty vector index, so a vector stored under one of these ids is that text's.
    """
    first: dict[str, int] = {}
    rest: dict[str, int] = {}
    for content_id in sorted(c for c in content_ids if c is not None):
        rows = conn.execute(
            "SELECT chunks.id, chunks.ordinal, chunks.text, chunks.text_zlib,"
            "  contents.title_path = ? AS titled"
            " FROM chunks JOIN contents ON contents.id = chunks.content_id"
            " WHERE chunks.content_id = ? AND chunks.vector = 1",
            (path, content_id),
        )
        for chunk_id, ordinal, text, packed, titled in rows:
            if ordinal != 0:
                rest.setdefault(chunk_text.unpack(text, packed), int(chunk_id))
            elif titled:
                first.setdefault(chunk_text.unpack(text, packed), int(chunk_id))
    return first, rest


def _delete_chunks(conn: sqlite3.Connection, content_id: int) -> list[int]:
    rows = conn.execute("SELECT id FROM chunks WHERE content_id = ? ORDER BY id", (content_id,))
    removed = [int(row[0]) for row in rows]
    conn.execute("DELETE FROM chunks WHERE content_id = ?", (content_id,))
    keywords.remove(conn, removed)
    return removed


def _insert_chunk(
    conn: sqlite3.Connection,
    content_id: int,
    ordinal: int,
    chunk: NewChunk,
    text_store: ChunkTextStore,
) -> int:
    text, packed = text_store.pack(chunk.text)
    cursor = conn.execute(
        "INSERT INTO chunks (content_id, ordinal, locator_kind, locator_start, locator_end, text,"
        " text_zlib, lang, vector) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING id",
        (
            content_id,
            ordinal,
            chunk.locator_kind,
            chunk.locator_start,
            chunk.locator_end,
            text,
            packed,
            chunk.lang,
            int(chunk.vector),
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
