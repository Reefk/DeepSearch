"""The text read from scanned pages, in the index database (Phase 12, ``migration_12.sql``,
ADR-012). Keyed by content, so copies of a file share it. The scan pass
(``ingest/pipeline.py``) writes it; reading a file adds it to the file's own text."""

import sqlite3
import zlib
from dataclasses import dataclass

from deepsearch.store.db import transaction


@dataclass(frozen=True, slots=True)
class Waiting:
    """A PDF whose pages were not all looked at yet."""

    content_id: int
    content_hash: str
    path: str
    size: int
    mtime_ns: int


def waiting(conn: sqlite3.Connection, reader: str) -> list[Waiting]:
    """The PDFs to look at with this reader, the smallest first; every path of a content that has
    copies (one of them may be on a drive that isn't plugged in)."""
    rows = conn.execute(
        "SELECT files.content_id, files.content_hash, files.path, files.size, files.mtime_ns"
        " FROM files LEFT JOIN scans ON scans.content_id = files.content_id"
        " WHERE files.ext = 'pdf' AND files.content_id IS NOT NULL"
        "  AND files.content_hash IS NOT NULL AND scans.reader IS NOT ?"
        " ORDER BY files.size, files.path",
        (reader,),
    )
    return [Waiting(int(r[0]), str(r[1]), str(r[2]), int(r[3]), int(r[4])) for r in rows]


def finish(conn: sqlite3.Connection, content_id: int, reader: str) -> None:
    """All pages of this content were looked at."""
    conn.execute(
        "INSERT OR REPLACE INTO scans (content_id, reader) VALUES (?, ?)", (content_id, reader)
    )


def put_page(
    conn: sqlite3.Connection, content_id: int, page: int, reader: str, text: str, confidence: float
) -> None:
    packed = zlib.compress(text.encode("utf-8"))
    with transaction(conn):
        conn.execute(
            "INSERT OR REPLACE INTO scanned_pages (content_id, page, reader, text, confidence)"
            " VALUES (?, ?, ?, ?, ?)",
            (content_id, page, reader, packed, confidence),
        )


def pages_read(conn: sqlite3.Connection, content_id: int, reader: str) -> set[int]:
    rows = conn.execute(
        "SELECT page FROM scanned_pages WHERE content_id = ? AND reader = ?", (content_id, reader)
    )
    return {int(row[0]) for row in rows}


def texts(conn: sqlite3.Connection, content_hash: str, min_confidence: float) -> dict[int, str]:
    """The text of each scanned page of a content, by page number: only pages that have text and
    that the model was sure enough of."""
    rows = conn.execute(
        "SELECT page, text FROM scanned_pages"
        " JOIN contents ON contents.id = scanned_pages.content_id"
        " WHERE contents.hash = ? AND confidence >= ? ORDER BY page",
        (content_hash, min_confidence),
    )
    found = {int(page): zlib.decompress(packed).decode("utf-8") for page, packed in rows}
    return {page: text for page, text in found.items() if text}


def is_scanned(
    conn: sqlite3.Connection, file_id: int, first: int, last: int, min_confidence: float
) -> bool:
    """Whether the text of any of these pages of the file comes from a scan."""
    row = conn.execute(
        "SELECT 1 FROM scanned_pages JOIN files ON files.content_id = scanned_pages.content_id"
        " WHERE files.id = ? AND page BETWEEN ? AND ? AND confidence >= ? LIMIT 1",
        (file_id, first, last, min_confidence),
    ).fetchone()
    return row is not None
