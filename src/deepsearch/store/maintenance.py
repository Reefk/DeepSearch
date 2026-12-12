"""Database upkeep: give freed space back to the disk (``deepsearch compact``).

SQLite never shrinks its file on its own. Deleted rows (a removed file, a re-read file, the text
cut by the per-file cap) leave free pages behind; later writes reuse them, but the file keeps its
size. Compacting:

1. merges the keyword index's segments into one (FTS5 ``optimize``): FTS5 adds a small segment per
   write and merges them only now and then, so a merged index is smaller and a bit faster;
2. rewrites the database without its free pages (``VACUUM``), which needs free disk space of up to
   the database's size while it runs;
3. empties the write-ahead log (WAL), so the ``-wal`` file is small again.

It takes the write lock: it waits for, or fails against, a running ``index``.
"""

import sqlite3
from dataclasses import dataclass
from pathlib import Path

from deepsearch.store import keywords

WAL_SUFFIX = "-wal"


@dataclass(frozen=True, slots=True)
class Compacted:
    before: int
    """Bytes on disk before (the database and its WAL file)."""
    after: int

    @property
    def freed(self) -> int:
        return max(0, self.before - self.after)


def size_on_disk(db_path: Path) -> int:
    """The database file plus its WAL file, in bytes (0 for a missing file)."""
    paths = (db_path, db_path.with_name(db_path.name + WAL_SUFFIX))
    return sum(path.stat().st_size for path in paths if path.exists())


def free_bytes(conn: sqlite3.Connection) -> int:
    """Bytes of free pages inside the database: what compacting would give back, at least."""
    pages = int(conn.execute("PRAGMA freelist_count").fetchone()[0])
    page_size = int(conn.execute("PRAGMA page_size").fetchone()[0])
    return pages * page_size


def compact(conn: sqlite3.Connection, db_path: Path) -> Compacted:
    """Merge the keyword index, rewrite the database without free pages, empty the WAL."""
    before = size_on_disk(db_path)
    keywords.optimize(conn)
    conn.execute("VACUUM")  # can't run inside a transaction; autocommit connections are outside
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    return Compacted(before, size_on_disk(db_path))
