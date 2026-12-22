"""The name index: every file's name, searchable by words and by 3-letter pieces (Phase 3).

In simple words: "invoice nov" should find ``Invoice_November_2024.pdf``, and so should the typo
"invoce". Two FTS5 tables, one row per file, keyed by the file's id:

* ``names_words``: the cleaned name, extension and closest folders as words
  (:func:`deepsearch.text.names.name_words`), through the same normalizer as the keyword index.
* ``names_tri``: the cleaned name in 3-letter pieces (FTS5's ``trigram`` tokenizer): a typo or a
  part of a word still shares most of its pieces with the name.

Every file has a row, also the ones whose text can't be read (``name_only``, Phase 3); files left
out as possibly secret are never stored at all. Rows are written and deleted by
:mod:`deepsearch.store.catalog` in the file's own transaction. Both tables are contentless: no
copy of the name is kept (the path is in ``files``).
"""

import logging
import sqlite3
from collections.abc import Iterable, Sequence
from pathlib import PurePath

from deepsearch.store.db import get_meta, set_meta, transaction
from deepsearch.store.filters import Scope, id_list
from deepsearch.store.keywords import build_query
from deepsearch.text.hebrew import PrefixMode
from deepsearch.text.names import bare_name, name_words
from deepsearch.text.normalize import get_normalizer

log = logging.getLogger(__name__)

ANALYZER = "names-3"
"""Version of what is written to the name index; change it when the words or pieces change.
2: Hebrew spelling rules (Phase 5). 3: Hebrew words also without their prefixes (v0.11.1)."""
NAME_PREFIXES: PrefixMode = "rules"
"""A Hebrew word is stored, and searched, also without its prefix: "בשוויץ" finds the folder
"שוויץ" and the other way round. The 3-letter pieces can't do this for folders: they are made from
the file's own name only."""
ANALYZER_KEY = "name_analyzer"
TABLES_SQL = """
CREATE VIRTUAL TABLE names_words USING fts5(
    terms, content = '', contentless_delete = 1,
    tokenize = 'unicode61 remove_diacritics 2');
CREATE VIRTUAL TABLE names_tri USING fts5(
    name, content = '', contentless_delete = 1, tokenize = 'trigram');
"""
CANDIDATES = 200
"""Files taken from each table before they are scored (search/by_name.py)."""
PIECE = 3
"""Characters per piece: FTS5's trigram tokenizer."""
_FILL_BATCH = 1000


def words_text(path: str) -> str:
    """A file's name words as the index stores them."""
    return " ".join(get_normalizer(None, NAME_PREFIXES).terms(name_words(PurePath(path))))


def name_text(path: str) -> str:
    """A file's cleaned name (no extension), normalized: what the pieces are made from."""
    return get_normalizer(None, NAME_PREFIXES).normalize(bare_name(PurePath(path)))


def pieces(text: str) -> set[str]:
    """The 3-letter pieces of each word of ``text`` (normalized). Words shorter than 3 letters
    have none."""
    return {
        word[start : start + PIECE]
        for word in text.split()
        for start in range(len(word) - PIECE + 1)
    }


def add(conn: sqlite3.Connection, files: Iterable[tuple[int, str]]) -> None:
    """Index files given as ``(file_id, path)``. Call inside the transaction that writes them."""
    rows = [(file_id, path) for file_id, path in files]
    conn.executemany(
        "INSERT INTO names_words (rowid, terms) VALUES (?, ?)",
        ((file_id, words_text(path)) for file_id, path in rows),
    )
    conn.executemany(
        "INSERT INTO names_tri (rowid, name) VALUES (?, ?)",
        ((file_id, name_text(path)) for file_id, path in rows),
    )


def remove(conn: sqlite3.Connection, file_ids: Sequence[int]) -> None:
    """Forget files. Call inside the transaction that deletes them."""
    for table in ("names_words", "names_tri"):
        conn.executemany(f"DELETE FROM {table} WHERE rowid = ?", ((i,) for i in file_ids))


def candidates(
    conn: sqlite3.Connection, query: str, *, limit: int = CANDIDATES, scope: Scope | None = None
) -> list[int]:
    """Ids of the files whose name shares a word or a 3-letter piece with ``query``: the best
    ``limit`` of each kind (BM25), words first. Scoring them is the caller's job. With
    ``scope``, only its files."""
    # "+rowid": see store/keywords.py (without the plus, one name search per file in the scope).
    within = "" if scope is None else " AND +rowid IN (SELECT value FROM json_each(?))"
    only = () if scope is None else (id_list(scope.files),)
    normalizer = get_normalizer(None, NAME_PREFIXES)
    found: dict[int, None] = {}  # ordered, no repeats
    words = normalizer.terms(query)
    if words:
        rows = conn.execute(
            f"SELECT rowid FROM names_words WHERE names_words MATCH ?{within}"
            " ORDER BY bm25(names_words), rowid LIMIT ?",
            (build_query(words), *only, limit),
        )
        found.update((int(row[0]), None) for row in rows)
    query_pieces = sorted(pieces(normalizer.normalize(query)))
    if query_pieces:
        rows = conn.execute(
            f"SELECT rowid FROM names_tri WHERE names_tri MATCH ?{within}"
            " ORDER BY bm25(names_tri), rowid LIMIT ?",
            (build_query(query_pieces), *only, limit),
        )
        found.update((int(row[0]), None) for row in rows)
    return list(found)


def create_and_fill(conn: sqlite3.Connection) -> int:
    """Create the name tables and index every stored file. Runs inside the caller's transaction
    (migration 5). Returns the number of files indexed."""
    conn.executescript(TABLES_SQL)
    count = _fill(conn)
    set_meta(conn, ANALYZER_KEY, ANALYZER)
    return count


def is_current(conn: sqlite3.Connection) -> bool:
    return get_meta(conn, ANALYZER_KEY) == ANALYZER


def ensure_current(conn: sqlite3.Connection) -> bool:
    """Rebuild the name index from the stored paths if it was made with another analyzer."""
    if is_current(conn):
        return False
    with transaction(conn):
        if is_current(conn):  # another process rebuilt it while this one waited for the lock
            return False
        conn.execute("DROP TABLE IF EXISTS names_words")
        conn.execute("DROP TABLE IF EXISTS names_tri")
        count = create_and_fill(conn)
    log.info("Name index rebuilt for analyzer %s: %d files", ANALYZER, count)
    return True


def _fill(conn: sqlite3.Connection) -> int:
    cursor = conn.execute("SELECT id, path FROM files ORDER BY id")
    count = 0
    while batch := cursor.fetchmany(_FILL_BATCH):
        add(conn, ((int(row[0]), str(row[1])) for row in batch))
        count += len(batch)
    return count
