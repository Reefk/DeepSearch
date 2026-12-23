"""The keyword index: SQLite FTS5 over the normalized words of every chunk (Phase 3).

In simple words: meaning search finds "the invoice from November" even when the file says "bill";
keyword search finds ``INV-2024-11`` exactly, which a meaning model can blur. This module keeps the
words of each chunk in an FTS5 table and answers "which chunks contain these words", ranked by
BM25 (rare words count more than common ones; a word repeated in a short chunk counts more than
in a long one).

* **Symmetric:** indexed text and queries go through the same normalizer
  (:func:`deepsearch.text.normalize.get_normalizer`), so "Café" in a query finds "cafe" in a file.
* **One row per chunk, keyed by the chunk id:** copies of a file share their chunks (ADR-016), so
  they share their keyword rows too. Rows are written and deleted by :mod:`deepsearch.store.catalog`
  in the same transaction as the chunks, so the two never disagree.
* **Contentless table** (``migration_4.sql``): the index holds no copy of the text.
* **Rebuilt when the words change:** the index records the analyzer that wrote it
  (:func:`analyzer`: the normalizer's version and its Hebrew prefix mode, a setting). An index made
  with another one is rebuilt from the stored chunk text (seconds; no model involved), so old and
  new words are never mixed. Writes and searches read the recorded mode back, so both always use
  the index's own rules.
"""

import logging
import sqlite3
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from importlib.resources import files

from deepsearch.store import chunk_text
from deepsearch.store.db import get_meta, set_meta, transaction
from deepsearch.store.filters import PHOTO_TEXT_CHUNKS, Scope, id_list
from deepsearch.text.hebrew import DEFAULT_PREFIX_MODE, PREFIX_MODES, PrefixMode
from deepsearch.text.normalize import Normalizer, get_normalizer

log = logging.getLogger(__name__)

VERSION = "words-3"
"""Version of the words written to the index. Change it whenever ``Normalizer.terms`` gives
different words for the same text (e.g. stemming), so existing indexes are rebuilt. 2: Hebrew
rules, word by word by script (Phase 5). 3: each part between slashes also whole (Phase 7)."""


def analyzer(prefixes: PrefixMode = DEFAULT_PREFIX_MODE) -> str:
    """The name an index built with this Hebrew prefix mode records, e.g. ``words-2:rules``."""
    return f"{VERSION}:{prefixes}"


ANALYZER = analyzer()
"""The default analyzer."""
ANALYZER_KEY = "keyword_analyzer"
"""Where the index's analyzer version is kept in ``meta``."""

_TABLE_SQL = files("deepsearch.store").joinpath("migration_4.sql").read_text(encoding="utf-8")
_FILL_BATCH = 1000


@dataclass(frozen=True, slots=True)
class KeywordHit:
    chunk_id: int
    score: float
    """BM25 relevance: higher is better (FTS5 reports it negated; turned around here)."""


def terms_text(text: str, lang: str | None, prefixes: PrefixMode = DEFAULT_PREFIX_MODE) -> str:
    """A chunk's (or a query's) words, as the keyword index stores them: separated by spaces."""
    return " ".join(get_normalizer(lang, prefixes).terms(text))


def prefix_mode(conn: sqlite3.Connection) -> PrefixMode:
    """The Hebrew prefix mode the index was built with (the default for an index not built yet)."""
    recorded = get_meta(conn, ANALYZER_KEY) or ""
    version, _, mode = recorded.partition(":")
    if version == VERSION and mode in PREFIX_MODES:
        return mode  # type: ignore[return-value]  # checked against PREFIX_MODES just above
    return DEFAULT_PREFIX_MODE


def _normalizer(conn: sqlite3.Connection) -> Normalizer:
    return get_normalizer(None, prefix_mode(conn))


def add(conn: sqlite3.Connection, chunks: Iterable[tuple[int, str, str | None]]) -> None:
    """Index chunks given as ``(chunk_id, text, lang)``, with the index's own rules. Call inside
    the transaction that writes the chunks."""
    normalizer = _normalizer(conn)
    conn.executemany(
        "INSERT INTO chunks_fts (rowid, terms) VALUES (?, ?)",
        ((chunk_id, " ".join(normalizer.terms(text))) for chunk_id, text, _lang in chunks),
    )


def remove(conn: sqlite3.Connection, chunk_ids: Sequence[int]) -> None:
    """Forget chunks. Call inside the transaction that deletes them."""
    conn.executemany("DELETE FROM chunks_fts WHERE rowid = ?", ((i,) for i in chunk_ids))


def optimize(conn: sqlite3.Connection) -> None:
    """Merge the index's segments into one: FTS5 adds a segment per write and merges only now
    and then. Smaller and a bit faster to search; slow on a big index, so only on request
    (``deepsearch compact``)."""
    with transaction(conn):
        conn.execute("INSERT INTO chunks_fts(chunks_fts) VALUES ('optimize')")


def build_query(words: Sequence[str]) -> str:
    """An FTS5 query matching chunks with **any** of ``words``; BM25 ranks chunks with more (and
    rarer) words first. Each word is quoted, so nothing in it is read as FTS5 syntax."""
    unique = dict.fromkeys(words)  # same order, no repeats
    return " OR ".join('"' + word.replace('"', '""') + '"' for word in unique)


def match(
    conn: sqlite3.Connection,
    query: str,
    *,
    lang: str | None = None,
    limit: int = 200,
    scope: Scope | None = None,
    photo_text: bool | None = None,
    every_word: bool = False,
) -> list[KeywordHit]:
    """The ``limit`` chunks that best match ``query``'s words, best first. Ties are ordered by
    chunk id, so the same query always gives the same order. A query without words finds
    nothing. With ``scope``, only its files' chunks count. ``photo_text``:
    only the text read in photos (True), or everything but that (False); None: all of it.
    ``every_word``: only chunks that have every word of the query, in any of its forms."""
    if every_word:
        groups = _normalizer(conn).term_groups(query)
        wanted = " AND ".join(f"({build_query(group)})" for group in groups)
    else:
        wanted = build_query(_normalizer(conn).terms(query))
    if not wanted or limit < 1:
        return []
    within, params = "", [wanted]
    if scope is not None:
        # "+rowid": match the words once, then check each match. Without the plus, SQLite runs the
        # word search again for every id in the list (100x slower with a few hundred files).
        within = (
            " AND +rowid IN (SELECT id FROM chunks WHERE content_id IN"
            " (SELECT value FROM json_each(?)))"
        )
        params.append(id_list(scope.contents))
    if photo_text is not None:
        within += f" AND +rowid {'' if photo_text else 'NOT '}IN ({PHOTO_TEXT_CHUNKS})"
    rows = conn.execute(
        "SELECT rowid, bm25(chunks_fts) AS rank FROM chunks_fts WHERE chunks_fts MATCH ?"
        f"{within} ORDER BY rank, rowid LIMIT ?",
        (*params, limit),
    )
    return [KeywordHit(int(chunk_id), -float(rank)) for chunk_id, rank in rows]


def coverage(conn: sqlite3.Connection, query: str) -> float | None:
    """The share of ``query``'s words found anywhere in the keyword index (a word counts as found
    when any of its forms is: "ובבית" when "בית" is); None for a query without words.

    A word that is in none of the files is a sign that nothing answers the query (Phase 7,
    :mod:`deepsearch.search.trust`). One small lookup per word, each stopping at the first match.
    """
    groups = _normalizer(conn).term_groups(query)
    if not groups:
        return None
    found = sum(
        1
        for group in groups
        if conn.execute(
            "SELECT 1 FROM chunks_fts WHERE chunks_fts MATCH ? LIMIT 1", (build_query(group),)
        ).fetchone()
    )
    return found / len(groups)


def create_and_fill(conn: sqlite3.Connection) -> int:
    """Migration 4: create the keyword table and index every stored chunk. Runs inside the
    migration's transaction. Returns the number of chunks indexed."""
    conn.executescript(_TABLE_SQL)
    set_meta(conn, ANALYZER_KEY, ANALYZER)
    return _fill(conn)


def is_current(conn: sqlite3.Connection, prefixes: PrefixMode = DEFAULT_PREFIX_MODE) -> bool:
    """Whether the keyword index was built with today's words and this Hebrew prefix mode."""
    return get_meta(conn, ANALYZER_KEY) == analyzer(prefixes)


def ensure_current(conn: sqlite3.Connection, prefixes: PrefixMode = DEFAULT_PREFIX_MODE) -> bool:
    """Rebuild the keyword index from the stored chunk text if it was made with another analyzer
    or prefix mode. Returns whether it was rebuilt. One transaction: a crash leaves the old index
    in place."""
    if is_current(conn, prefixes):
        return False
    wanted = analyzer(prefixes)
    with transaction(conn):
        if is_current(conn, prefixes):  # another process rebuilt it while this one waited
            return False
        conn.execute("DROP TABLE IF EXISTS chunks_fts")
        conn.executescript(_TABLE_SQL)
        set_meta(conn, ANALYZER_KEY, wanted)  # first: _fill writes with the recorded mode
        count = _fill(conn)
    log.info("Keyword index rebuilt for analyzer %s: %d chunks", wanted, count)
    return True


def _fill(conn: sqlite3.Connection) -> int:
    packed = chunk_text.packed_column(conn)
    cursor = conn.execute(f"SELECT id, text, {packed}, lang FROM chunks ORDER BY id")
    count = 0
    while batch := cursor.fetchmany(_FILL_BATCH):
        add(conn, ((int(row[0]), chunk_text.unpack(row[1], row[2]), row[3]) for row in batch))
        count += len(batch)
    return count
