"""Name search: the files whose name matches the query, typos and parts of words included
(Phase 3).

1. The name index (:mod:`deepsearch.store.name_index`) gives the files that share a word or a
   3-letter piece with the query.
2. Each is scored: the share of the query's pieces found in the name (or of its words found in the
   name, extension and closest folders, whichever is higher), plus a bonus when the cleaned name
   *is* the query (:data:`EXACT_BONUS`) or starts with it (:data:`PREFIX_BONUS`). Below
   :data:`MIN_SCORE` a file is left out: one shared piece is not a match.
3. A file whose text is indexed points at its first chunk, so copies become one result as in the
   other searches; any other file (name only, no text, failed) is a result without a chunk.

Examples: ``budgt`` shares 2 of its 3 pieces (``bud``, ``udg``) with ``budget_2024``: 0.67, found.
``budget 2024`` typed exactly scores 1 + 1.
"""

import sqlite3

from deepsearch.search.results import FileHit, best_chunk_per_file
from deepsearch.store import name_index
from deepsearch.store.catalog import FileStatus
from deepsearch.text.names import clean_name
from deepsearch.text.normalize import get_normalizer

MIN_SCORE = 0.5
EXACT_BONUS = 1.0
PREFIX_BONUS = 0.5
NAME_LOCATOR = "name"
"""``FileHit.locator_kind`` of a result found by name that has no chunk to show."""


class NameSearch:
    """Name search over an open index database. Needs no model."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def search(self, query: str, top: int = 10) -> list[FileHit]:
        """The ``top`` files whose name best matches ``query``, best first."""
        if top < 1:
            raise ValueError(f"top must be at least 1, got {top}")
        ids = name_index.candidates(self._conn, query)
        if not ids:
            return []
        normalizer = get_normalizer(None)
        wanted = normalizer.normalize(clean_name(query))
        wanted_pieces = name_index.pieces(wanted)
        wanted_terms = set(normalizer.terms(query))
        by_chunk: list[tuple[int, float]] = []
        by_name: list[FileHit] = []
        for path, status, content_id in self._files(ids):
            if status == FileStatus.PENDING:  # unfinished: shown once it is indexed
                continue
            score = name_score(path, wanted, wanted_pieces, wanted_terms)
            if score < MIN_SCORE:
                continue
            first = self._first_chunk(content_id) if status == FileStatus.INDEXED else None
            if first is not None:
                by_chunk.append((first, score))
            else:
                by_name.append(FileHit(path, score, 0, NAME_LOCATOR, 0, 0, ""))
        hits = best_chunk_per_file(self._conn, by_chunk) + by_name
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


def name_score(path: str, wanted: str, wanted_pieces: set[str], wanted_terms: set[str]) -> float:
    """How well a file's name matches the query (see the module docstring): 0 to 2."""
    name = name_index.name_text(path)
    pieces = name_index.pieces(name)
    piece_share = len(wanted_pieces & pieces) / len(wanted_pieces) if wanted_pieces else 0.0
    words = set(name_index.words_text(path).split())
    word_share = len(wanted_terms & words) / len(wanted_terms) if wanted_terms else 0.0
    if wanted and name == wanted:
        bonus = EXACT_BONUS
    elif wanted and name.startswith(wanted):
        bonus = PREFIX_BONUS
    else:
        bonus = 0.0
    return max(piece_share, word_share) + bonus
