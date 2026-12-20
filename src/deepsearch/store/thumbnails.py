"""Photo thumbnails in the index database (Phase 10, ``migration_11.sql``, ADR-008 amendment).

One small WebP picture per photo, keyed by the photo's chunk, so copies share one and it goes when
the photo changes. The photo pass (``ingest/photos.py``) makes them; the app shows them in the
results (``GET /ui/thumb/<file id>``). All of them together stay under ``images.thumbnails_mb``:
past it, the oldest photos' thumbnails are dropped (the row stays, without data, so the photo
isn't made again every run).
"""

import io
import sqlite3
from collections.abc import Iterable

from PIL import Image

from deepsearch.store.db import transaction

SIDE = 256
"""Pixels on the longest side: sharp in the result grid and in the preview, even at 2x."""
QUALITY = 70
"""WebP quality: ~6 KB a photo (measured on the fixture photos, 2026-12-20)."""
MEDIA_TYPE = "image/webp"


def encode(pixels: Image.Image) -> bytes:
    """The thumbnail of a decoded photo (already no bigger than :data:`SIDE`)."""
    if max(pixels.size) > SIDE:
        pixels = pixels.copy()
        pixels.thumbnail((SIDE, SIDE), Image.Resampling.BILINEAR)
    out = io.BytesIO()
    pixels.save(out, "WEBP", quality=QUALITY)
    return out.getvalue()


def made(conn: sqlite3.Connection) -> set[int]:
    """The photo chunks that have a thumbnail, or had one dropped for space."""
    return {int(row[0]) for row in conn.execute("SELECT chunk_id FROM thumbnails")}


def put(conn: sqlite3.Connection, chunk_id: int, data: bytes) -> None:
    with transaction(conn):
        conn.execute(
            "INSERT OR REPLACE INTO thumbnails (chunk_id, data) VALUES (?, ?)", (chunk_id, data)
        )


def total_bytes(conn: sqlite3.Connection) -> int:
    return int(conn.execute("SELECT COALESCE(SUM(LENGTH(data)), 0) FROM thumbnails").fetchone()[0])


def drop_oldest(conn: sqlite3.Connection, cap_bytes: int) -> int:
    """Drop the oldest photos' thumbnails (smallest chunk id first) until all of them fit in
    ``cap_bytes``. Returns how many were dropped."""
    over = total_bytes(conn) - cap_bytes
    if over <= 0:
        return 0
    dropped: list[int] = []
    rows = conn.execute(
        "SELECT chunk_id, LENGTH(data) FROM thumbnails WHERE data IS NOT NULL ORDER BY chunk_id"
    ).fetchall()
    for chunk_id, size in rows:
        if over <= 0:
            break
        dropped.append(int(chunk_id))
        over -= int(size)
    with transaction(conn):
        conn.executemany(
            "UPDATE thumbnails SET data = NULL WHERE chunk_id = ?", [(c,) for c in dropped]
        )
    return len(dropped)


def files_with(conn: sqlite3.Connection, file_ids: Iterable[int]) -> set[int]:
    """Which of ``file_ids`` have a thumbnail to show."""
    ids = list(file_ids)
    if not ids:
        return set()
    marks = ",".join("?" * len(ids))
    rows = conn.execute(
        "SELECT files.id FROM files"
        " JOIN chunks ON chunks.content_id = files.content_id AND chunks.locator_kind = 'image'"
        " JOIN thumbnails ON thumbnails.chunk_id = chunks.id AND thumbnails.data IS NOT NULL"
        f" WHERE files.id IN ({marks})",
        ids,
    )
    return {int(row[0]) for row in rows}


def of_file(conn: sqlite3.Connection, file_id: int) -> bytes | None:
    """The thumbnail of the photo in file ``file_id``; None when it has none."""
    row = conn.execute(
        "SELECT thumbnails.data FROM files"
        " JOIN chunks ON chunks.content_id = files.content_id AND chunks.locator_kind = 'image'"
        " JOIN thumbnails ON thumbnails.chunk_id = chunks.id"
        " WHERE files.id = ? AND thumbnails.data IS NOT NULL",
        (file_id,),
    ).fetchone()
    return bytes(row[0]) if row is not None else None
