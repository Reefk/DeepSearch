"""What the index takes on the disk, part by part (Phase 13), for the Settings page.

SQLite keeps everything in one file, so the parts inside it are added up from their rows: the
bytes of each part's data. What is left of the file (the list of files, their names, and SQLite's
own bookkeeping) is "everything else". So the parts always add up to the whole.

Read only, over a connection of its own: it never waits for indexing, and indexing never waits
for it.
"""

import contextlib
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from deepsearch.store.delta import delta_path
from deepsearch.store.maintenance import WAL_SUFFIX, free_bytes
from deepsearch.store.vectors import image_index_path

_TEXT = (
    "SELECT (SELECT COALESCE(SUM(LENGTH(CAST(text AS BLOB)) + COALESCE(LENGTH(text_zlib), 0)), 0)"
    " FROM chunks)"
    " + (SELECT COALESCE(SUM(LENGTH(text)), 0) FROM scanned_pages)"
)
_THUMBNAILS = "SELECT COALESCE(SUM(LENGTH(data)), 0) FROM thumbnails"
_WORDS = (  # FTS5 keeps an index's data in a table named <index>_data
    "SELECT (SELECT COALESCE(SUM(LENGTH(block)), 0) FROM chunks_fts_data)"
    " + (SELECT COALESCE(SUM(LENGTH(block)), 0) FROM names_words_data)"
    " + (SELECT COALESCE(SUM(LENGTH(block)), 0) FROM names_tri_data)"
)


@dataclass(frozen=True, slots=True)
class IndexSize:
    """Bytes of each part of the index."""

    text: int
    """The passages shown in results, compressed, with the text read from scans and photos."""
    words: int
    """The keyword index: the words of the texts and of the file names."""
    text_vectors: int
    photo_vectors: int
    thumbnails: int
    unused: int
    """Freed pages and the write-ahead log: what a clean-up gives back, at least."""
    other: int
    """The list of files, and SQLite's own bookkeeping."""

    @property
    def total(self) -> int:
        return (
            self.text
            + self.words
            + self.text_vectors
            + self.photo_vectors
            + self.thumbnails
            + self.unused
            + self.other
        )


def measure(db_path: Path, vectors_path: Path) -> IndexSize | None:
    """The size of each part, or ``None`` without an index (or with one of an older version that
    wasn't opened yet)."""
    if not db_path.exists():
        return None
    try:
        with contextlib.closing(
            sqlite3.connect(
                f"{db_path.resolve().as_uri()}?mode=ro", uri=True, timeout=1, autocommit=True
            )
        ) as conn:
            conn.execute("BEGIN")  # one moment for all the sums, while indexing goes on
            database = _number(conn, "PRAGMA page_count") * _number(conn, "PRAGMA page_size")
            free = free_bytes(conn)
            text = _number(conn, _TEXT)
            words = _number(conn, _WORDS)
            thumbnails = _number(conn, _THUMBNAILS)
    except sqlite3.Error:
        return None
    return IndexSize(
        text=text,
        words=words,
        text_vectors=_size(vectors_path) + _size(delta_path(vectors_path)),
        photo_vectors=_size(image_index_path(vectors_path)),
        thumbnails=thumbnails,
        unused=free + _size(db_path.with_name(db_path.name + WAL_SUFFIX)),
        other=database - free - text - words - thumbnails,
    )


def _number(conn: sqlite3.Connection, query: str) -> int:
    return int(conn.execute(query).fetchone()[0])


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0
