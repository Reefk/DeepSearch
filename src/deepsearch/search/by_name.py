"""Name search: the files whose name matches the query, typos and parts of words included
(Phase 3).

1. The name index (:mod:`deepsearch.store.name_index`) gives the files that share a word or a
   3-letter piece with the query.
2. Each is scored by the share of the query's words that match a word of the name, extension or
   closest folders: the same word, its start (3 letters or more), or the same word with a typo
   (a Hebrew word also without its prefix: "בשוויץ" matches the folder "שוויץ")
   (:func:`typo_distance` at most 1, or 2 for words of :data:`LONG_WORD` letters or more). Shared
   pieces alone are not enough: ``resume`` and ``result`` share ``res`` and ``esu``, but are
   different words. A bonus is added when the cleaned name *is* the query (:data:`EXACT_BONUS`)
   or starts with it (:data:`PREFIX_BONUS`). Below :data:`MIN_SCORE` (half the words) a file is
   left out.
3. A file whose text is stored points at its first chunk, so copies become one result as in the
   other searches; any other file (name only, no text, failed) is a result without a chunk.

Examples: ``budgt`` is ``budget`` with a letter missing, so it finds ``budget_2024.xlsx`` (1.0);
``budget 2024`` typed exactly scores 1 + 1.
"""

import sqlite3
from collections.abc import Sequence

from deepsearch.search.results import NAME_LOCATOR, FileHit, best_chunk_per_file
from deepsearch.store import name_index
from deepsearch.store.catalog import FileStatus
from deepsearch.store.filters import Scope
from deepsearch.text.names import clean_name
from deepsearch.text.normalize import get_normalizer

MIN_SCORE = 0.5
EXACT_BONUS = 1.0
PREFIX_BONUS = 0.5
MIN_PREFIX = 3
"""A query word this long or longer matches the words it starts (``budg`` finds ``budget``)."""
MIN_TYPO_WORD = 4
"""Shorter query words must match exactly or as a start: ``cv`` with one typo is anything."""
LONG_WORD = 8
"""Query words this long may have 2 typos; shorter ones 1."""
TEXT_STORED = frozenset({FileStatus.INDEXED, FileStatus.PENDING})
"""Files whose chunks are stored: a result points at the first one (``pending``: its vectors are
still to come, ADR-023)."""


class NameSearch:
    """Name search over an open index database. Needs no model."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def search(self, query: str, top: int = 10, *, scope: Scope | None = None) -> list[FileHit]:
        """The ``top`` files whose name best matches ``query``, best first."""
        if top < 1:
            raise ValueError(f"top must be at least 1, got {top}")
        ids = name_index.candidates(self._conn, query, scope=scope)
        if not ids:
            return []
        normalizer = get_normalizer(None, name_index.NAME_PREFIXES)
        wanted = normalizer.normalize(clean_name(query))
        wanted_words = normalizer.term_groups(query)
        by_chunk: list[tuple[int, float]] = []
        by_name: list[FileHit] = []
        for path, status, content_id in self._files(ids):
            score = name_score(path, wanted, wanted_words)
            if score < MIN_SCORE:
                continue
            first = self._first_chunk(content_id) if status in TEXT_STORED else None
            if first is not None:
                by_chunk.append((first, score))
            else:
                by_name.append(FileHit(path, score, 0, NAME_LOCATOR, 0, 0, ""))
        hits = best_chunk_per_file(self._conn, by_chunk, scope=scope) + by_name
        return sorted(hits, key=lambda hit: (-hit.score, hit.path))[:top]

    def _files(self, ids: list[int]) -> list[tuple[str, str, int | None]]:
        marks = ", ".join("?" * len(ids))
        rows = self._conn.execute(
            f"SELECT path, status, content_id FROM files WHERE id IN ({marks})", ids
        )
        return [(str(row[0]), str(row[1]), row[2]) for row in rows]

    def _first_chunk(self, content_id: int | None) -> int | None:
        if content_id is None:
            return None
        row = self._conn.execute(
            "SELECT id FROM chunks WHERE content_id = ? ORDER BY ordinal LIMIT 1", (content_id,)
        ).fetchone()
        return None if row is None else int(row[0])


def name_score(path: str, wanted: str, wanted_words: Sequence[Sequence[str]]) -> float:
    """How well a file's name matches the query (see the module docstring): 0 to 2.

    ``wanted_words``: the query's words, each with its forms (as typed, then a Hebrew word without
    its prefixes). A word counts once, whichever form matches; a form without the prefix must be a
    whole word of the name, because cutting letters off already makes it match more."""
    name = name_index.name_text(path)
    words = set(name_index.words_text(path).split())
    found = sum(
        any(word_matches(forms[0], word) for word in words) or not words.isdisjoint(forms[1:])
        for forms in wanted_words
    )
    word_share = found / len(wanted_words) if wanted_words else 0.0
    if wanted and name == wanted:
        bonus = EXACT_BONUS
    elif wanted and name.startswith(wanted):
        bonus = PREFIX_BONUS
    else:
        bonus = 0.0
    return word_share + bonus


def word_matches(term: str, word: str) -> bool:
    """Whether a query word matches a name word: the same, its start, or the same with a typo."""
    if term == word or (len(term) >= MIN_PREFIX and word.startswith(term)):
        return True
    if len(term) < MIN_TYPO_WORD:
        return False
    allowed = 2 if len(term) >= LONG_WORD else 1
    return abs(len(term) - len(word)) <= allowed and typo_distance(term, word) <= allowed


def typo_distance(a: str, b: str) -> int:
    """The fewest typos that turn ``a`` into ``b``: a letter added, missing, changed, or two
    neighbours swapped (each counts as one). The optimal string alignment distance, a version of
    Damerau-Levenshtein distance."""
    rows = [list(range(len(b) + 1))]
    for i in range(1, len(a) + 1):
        row = [i] + [0] * len(b)
        for j in range(1, len(b) + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            row[j] = min(rows[i - 1][j] + 1, row[j - 1] + 1, rows[i - 1][j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                row[j] = min(row[j], rows[i - 2][j - 2] + 1)
        rows.append(row)
    return rows[-1][-1]
