"""Database upkeep: give freed space back to the disk (``deepsearch compact``), and move an index
to another folder (``deepsearch move-index``, ADR-020).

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

import shutil
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from deepsearch.store import keywords
from deepsearch.store.delta import delta_path
from deepsearch.store.run_lock import lock_path
from deepsearch.store.vectors import image_index_path

WAL_SUFFIX = "-wal"
SHM_SUFFIX = "-shm"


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


def move_index(old_db: Path, old_vectors: Path, new_db: Path, new_vectors: Path) -> None:
    """Move an index (the database and the vector index) to new paths. Nothing is deleted: the
    write-ahead log is folded into the database first, and its files move along. Refuses if an
    index is already at the new place, so one index never overwrites another."""
    news = (new_db, new_vectors, delta_path(new_vectors), image_index_path(new_vectors))
    taken = [path for path in news if path.exists()]
    if taken:
        raise FileExistsError(f"There is already an index at {taken[0]}; nothing was moved.")
    conn = sqlite3.connect(old_db)
    try:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")  # fails if an index run is writing
    finally:
        conn.close()
    new_db.parent.mkdir(parents=True, exist_ok=True)
    new_vectors.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(old_db, new_db)
    for suffix in (WAL_SUFFIX, SHM_SUFFIX):
        side = old_db.with_name(old_db.name + suffix)
        if side.exists():
            shutil.move(side, new_db.with_name(new_db.name + suffix))
    if old_vectors.exists():
        shutil.move(old_vectors, new_vectors)
    if delta_path(old_vectors).exists():
        shutil.move(delta_path(old_vectors), delta_path(new_vectors))
    if image_index_path(old_vectors).exists():
        shutil.move(image_index_path(old_vectors), image_index_path(new_vectors))


def index_files(db_path: Path, vectors_path: Path) -> list[Path]:
    """Every file an index is made of, the database first (whether it exists or not)."""
    return [
        db_path,
        db_path.with_name(db_path.name + WAL_SUFFIX),
        db_path.with_name(db_path.name + SHM_SUFFIX),
        vectors_path,
        delta_path(vectors_path),
        image_index_path(vectors_path),
        lock_path(db_path),
    ]


def delete_index_files(db_path: Path, vectors_path: Path) -> list[Path]:
    """Delete an index: the database with its side files, the vector index with its changes
    file, the photo vectors, and the indexing lock file. Never anything else. Returns the files
    deleted. Every connection to the database must be closed first; on Windows an open file
    can't be deleted (``PermissionError``), and the database goes first, so a refusal leaves the
    index whole."""
    deleted: list[Path] = []
    for path in index_files(db_path, vectors_path):
        if path.exists():
            path.unlink()
            deleted.append(path)
    return deleted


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
