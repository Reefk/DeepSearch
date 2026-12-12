"""How chunk text is stored (Phase 3, ADR-018): as is, or compressed with zlib.

Chunk text was the biggest part of the index: 14.3 of 22.8 MB on a copy of the owner's real index
(2026-12-12), where the keyword index (5.8 MB) holds only normalized words and never a second copy
(it is contentless). The text is read only to show a snippet and to rebuild the keyword index, so
it can be stored compressed: zlib halves it (11.3 MB of text -> 5.7 MB), and unpacking a chunk
takes ~20 microseconds.

Each row says how it is stored: ``chunks.text`` holds the text as is, or is empty with the zlib
bytes in ``chunks.text_zlib``. So a database with both kinds is always readable, a change of
``storage.chunk_text`` needs no migration, and the next indexing run repacks the rest
(:func:`repack`). A chunk that zlib can't make smaller (a short one) stays as is.

A third way, reading the text back from the source file, is left to Phase 11's storage profiles
(owner, 2026-12-12): it would save only the other half, and it breaks snippets of moved or edited
files and downloads OneDrive online-only files just to show one.
"""

import sqlite3
import zlib
from dataclasses import dataclass
from typing import Literal, Protocol

from deepsearch.store.db import get_meta, set_meta, transaction

ChunkTextKind = Literal["plain", "zlib"]

ZLIB_LEVEL = 6
"""zlib's default level: a common balance of size and speed (not tuned on our data)."""

_REPACK_BATCH = 500

KIND_KEY = "chunk_text"
"""Meta key: how the chunks were last (re)packed, so a run repacks only when the setting changed."""


class ChunkTextStore(Protocol):
    """Turns a chunk's text into what is stored: ``(text column, text_zlib column)``."""

    @property
    def kind(self) -> ChunkTextKind: ...

    def pack(self, text: str) -> tuple[str, bytes | None]: ...


@dataclass(frozen=True, slots=True)
class PlainText:
    """The text as is: the fastest, and the biggest."""

    kind: ChunkTextKind = "plain"

    def pack(self, text: str) -> tuple[str, bytes | None]:
        return text, None


@dataclass(frozen=True, slots=True)
class ZlibText:
    """The text compressed with zlib, unless that doesn't make it smaller."""

    kind: ChunkTextKind = "zlib"

    def pack(self, text: str) -> tuple[str, bytes | None]:
        raw = text.encode("utf-8")
        packed = zlib.compress(raw, ZLIB_LEVEL)
        return ("", packed) if len(packed) < len(raw) else (text, None)


PLAIN = PlainText()
ZLIB = ZlibText()
DEFAULT: ChunkTextStore = ZLIB


def store_for(kind: ChunkTextKind) -> ChunkTextStore:
    """The store for a ``storage.chunk_text`` setting."""
    return ZLIB if kind == "zlib" else PLAIN


def unpack(text: str, packed: bytes | None) -> str:
    """A chunk's text from its two columns, however it was stored."""
    return text if packed is None else zlib.decompress(packed).decode("utf-8")


def packed_column(conn: sqlite3.Connection) -> str:
    """``text_zlib``, or ``NULL`` in a database from before schema version 6: older migrations
    (the keyword index's fill, version 4) read chunk text before the column exists."""
    columns = {str(row[1]) for row in conn.execute("PRAGMA table_info(chunks)")}
    return "text_zlib" if "text_zlib" in columns else "NULL"


def ensure_packed(conn: sqlite3.Connection, store: ChunkTextStore) -> int:
    """Repack the chunks if they were last packed another way (or never); returns how many rows
    changed. New chunks are always written the current way, so one repack per change is enough."""
    if get_meta(conn, KIND_KEY) == store.kind:
        return 0
    changed = repack(conn, store)
    set_meta(conn, KIND_KEY, store.kind)
    return changed


def repack(conn: sqlite3.Connection, store: ChunkTextStore) -> int:
    """Store every chunk the way ``store`` does; returns how many rows changed. One transaction:
    stopped halfway, nothing changes. The space freed comes back with ``deepsearch compact``."""
    other_way = {"plain": "text_zlib IS NOT NULL", "zlib": "text_zlib IS NULL AND text <> ''"}
    where = other_way[store.kind]
    changed = 0
    with transaction(conn):
        ids = [int(row[0]) for row in conn.execute(f"SELECT id FROM chunks WHERE {where}")]
        for start in range(0, len(ids), _REPACK_BATCH):
            batch = ids[start : start + _REPACK_BATCH]
            marks = ", ".join("?" * len(batch))
            rows = conn.execute(
                f"SELECT id, text, text_zlib FROM chunks WHERE id IN ({marks})", batch
            ).fetchall()
            updates: list[tuple[str, bytes | None, int]] = []
            for chunk_id, text, packed in rows:
                new_text, new_packed = store.pack(unpack(str(text), packed))
                if (new_text, new_packed) != (text, packed):
                    updates.append((new_text, new_packed, int(chunk_id)))
            conn.executemany("UPDATE chunks SET text = ?, text_zlib = ? WHERE id = ?", updates)
            changed += len(updates)
    return changed
