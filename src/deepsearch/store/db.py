"""The index database: opening it, keeping its schema up to date, and transactions.

The schema is ``schema.sql`` (version 1) and the migrations after it (``migration_2.sql``: files
with the same content share their chunks, ADR-016; ``migration_3.sql``: chunks kept without a
vector, ADR-004 amendment; migration 4: the keyword index, :mod:`deepsearch.store.keywords`;
migration 5: files kept by name only, ``migration_5.sql``, and the name index,
:mod:`deepsearch.store.name_index`; migration 6: chunk text stored compressed, ADR-018;
``migration_7.sql``: the indexing queue, :mod:`deepsearch.store.jobs`, ADR-023;
``migration_8.sql``: which file's name the first chunk's vector carries, ADR-023; migration 9:
the queue's priority numbers make room for files in the user's folders, ADR-023;
``migration_10.sql``: photos the image model couldn't read, ADR-008; ``migration_11.sql``:
photo thumbnails). A
later change is added as a new migration, never by editing a released one;
``meta.schema_version`` records how far a database has been upgraded. A migration is SQL, or a
Python function when it needs more than SQL (migration 4 normalizes the stored text).

Connections are opened in autocommit mode, so nothing is grouped into a transaction by accident:
every multi-statement change goes through :func:`transaction`.
"""

import logging
import sqlite3
import time
from collections.abc import Callable, Generator, Sequence
from contextlib import contextmanager
from importlib.resources import files
from pathlib import Path

from deepsearch.text.hebrew import DEFAULT_PREFIX_MODE, PrefixMode

logger = logging.getLogger(__name__)

SCHEMA_VERSION_KEY = "schema_version"
WAL_WAIT_SECONDS = 5.0
"""How long opening a new database waits for another connection that is switching it to WAL."""


class StoreError(Exception):
    """The index database can't be used: not a database, or made by a newer DeepSearch."""


def _read_sql(name: str) -> str:
    return files("deepsearch.store").joinpath(name).read_text(encoding="utf-8")


def _migration_4(conn: sqlite3.Connection) -> None:
    from deepsearch.store import keywords  # imported here: keywords itself uses this module

    keywords.create_and_fill(conn)


def _migration_5(conn: sqlite3.Connection) -> None:
    from deepsearch.store import name_index  # imported here: it uses this module too

    conn.executescript(_read_sql("migration_5.sql"))
    name_index.create_and_fill(conn)


Migration = str | Callable[[sqlite3.Connection], None]
"""One upgrade step: an SQL script, or a function given the connection (inside the step's
transaction)."""

MIGRATIONS: tuple[Migration, ...] = (
    _read_sql("schema.sql"),
    _read_sql("migration_2.sql"),
    _read_sql("migration_3.sql"),
    _migration_4,
    _migration_5,
    # 6: chunk text can be stored compressed (store/chunk_text.py, ADR-018). A row with text_zlib
    # holds an empty text; old rows stay readable as they are.
    "ALTER TABLE chunks ADD COLUMN text_zlib BLOB;",
    _read_sql("migration_7.sql"),  # the indexing queue (store/jobs.py, ADR-023)
    _read_sql("migration_8.sql"),  # whose name the first chunk's vector carries (ADR-023)
    # 9: a queue level for files in the user's Documents and Desktop, before "the rest" (store/
    # jobs.py Priority): "the rest" moves from 2 to 3, so a job queued before keeps its place.
    "UPDATE jobs SET priority = 3 WHERE priority = 2;",
    _read_sql("migration_10.sql"),  # photos the image model couldn't read (Phase 10, ADR-008)
    _read_sql("migration_11.sql"),  # photo thumbnails (Phase 10, ADR-008 amendment)
    _read_sql("migration_12.sql"),  # the text of scanned pages (Phase 12, ADR-012)
)
"""``MIGRATIONS[i]`` upgrades a database from version ``i`` to version ``i + 1``."""


def connect(path: Path, *, hebrew_prefixes: PrefixMode = DEFAULT_PREFIX_MODE) -> sqlite3.Connection:
    """Open the index database at ``path``, creating it (and its folder) if needed.

    The schema is upgraded to the latest version before the connection is returned, and the
    keyword index is rebuilt if it was made with an older analyzer or another Hebrew prefix mode
    (``search.hebrew_prefixes``).
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, autocommit=True)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys = ON")  # off by default, per connection
        # WAL: readers don't block the writer, so search keeps working during indexing.
        _use_wal(conn)
        # In WAL mode, NORMAL can lose the last commits on a power cut but never corrupts the file;
        # the lost files are simply indexed again.
        conn.execute("PRAGMA synchronous = NORMAL")
        conn.execute("PRAGMA busy_timeout = 5000")  # wait up to 5 s for another writer
        migrate(conn)
        from deepsearch.store import keywords  # imported here: keywords itself uses this module

        keywords.ensure_current(conn, hebrew_prefixes)
        from deepsearch.store import name_index

        name_index.ensure_current(conn)
    except sqlite3.DatabaseError as exc:
        conn.close()
        raise StoreError(f"Can't open the index database {path}: {exc}") from exc
    except BaseException:
        conn.close()
        raise
    return conn


def _use_wal(conn: sqlite3.Connection, wait: float = WAL_WAIT_SECONDS) -> None:
    """Switch the database to WAL; a database stays in WAL once switched.

    When two connections open a new database at once (the app's indexer and a status request,
    say), SQLite refuses the second switch at once with "database is locked" instead of waiting
    (waiting could deadlock), so the busy timeout doesn't help. Retry briefly: once the other
    connection has switched the file, the switch here succeeds."""
    deadline = time.monotonic() + wait
    pause = 0.005
    while True:
        try:
            conn.execute("PRAGMA journal_mode = WAL")
            return
        except sqlite3.OperationalError as exc:
            if exc.sqlite_errorcode != sqlite3.SQLITE_BUSY or time.monotonic() > deadline:
                raise
        time.sleep(pause)
        pause = min(pause * 2, 0.1)


@contextmanager
def transaction(conn: sqlite3.Connection) -> Generator[sqlite3.Connection, None, None]:
    """Run a block as one transaction: either all of its changes are saved, or none.

    ``BEGIN IMMEDIATE`` takes the write lock at the start, so two writers queue up instead of
    failing halfway through.
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        if conn.in_transaction:  # some errors already made SQLite roll back
            conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


def schema_version(conn: sqlite3.Connection) -> int:
    """The database's schema version; 0 for a new, empty database."""
    has_meta = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'meta'"
    ).fetchone()
    if has_meta is None:
        return 0
    value = get_meta(conn, SCHEMA_VERSION_KEY)
    return 0 if value is None else int(value)


def migrate(conn: sqlite3.Connection, migrations: Sequence[Migration] = MIGRATIONS) -> int:
    """Upgrade the schema to the latest version and return it.

    Each step runs in its own transaction together with the version update, so a failed step
    leaves the database exactly as it was. ``conn`` must be in autocommit mode (see
    :func:`connect`).
    """
    latest = len(migrations)
    if schema_version(conn) == latest:  # the usual case: no write lock needed
        return latest
    while True:
        with transaction(conn):
            # Read again inside the write lock, so two processes never apply the same step.
            version = schema_version(conn)
            if version > latest:
                raise StoreError(
                    f"The index database has schema version {version}, but this DeepSearch "
                    f"knows only up to version {latest}. Use a newer DeepSearch, or delete the "
                    "database to rebuild the index."
                )
            if version == latest:
                return latest
            step = migrations[version]
            if isinstance(step, str):
                conn.executescript(step)
            else:
                step(conn)
            set_meta(conn, SCHEMA_VERSION_KEY, str(version + 1))
        logger.info("Index database upgraded to schema version %d", version + 1)


def get_meta(conn: sqlite3.Connection, key: str) -> str | None:
    """The value stored under ``key`` in ``meta``, or ``None``."""
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return None if row is None else str(row[0])


def delete_meta(conn: sqlite3.Connection, key: str) -> None:
    """Remove ``key`` from ``meta``, if it is there."""
    conn.execute("DELETE FROM meta WHERE key = ?", (key,))


def set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    """Store ``value`` under ``key`` in ``meta``, replacing any previous value."""
    conn.execute(
        "INSERT INTO meta (key, value) VALUES (?, ?) "
        "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (key, value),
    )
