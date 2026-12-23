"""Keyword search: the files whose words best match a query, ranked by BM25 (Phase 3).

1. The query goes through the same normalizer as the indexed text
   (:mod:`deepsearch.store.keywords`).
2. The keyword index returns the best-matching chunks: at most :data:`CANDIDATES` of them.
3. Chunks become files with the shared rule of :mod:`deepsearch.search.results` (best chunk per
   file, copies as one result, only ``indexed`` files, repeatable order), exactly as meaning
   search does, so the two lists can be combined.

No model is needed: keyword search works before the embeddings are done, and finds what a meaning
model can blur, like the identifier ``INV-2024-11``.
"""

import logging
import sqlite3

from deepsearch.search.results import FileHit, best_chunk_per_file
from deepsearch.store import keywords
from deepsearch.store.filters import Scope

log = logging.getLogger(__name__)

CANDIDATES = 200
"""How many of the best-matching chunks become files (ROADMAP Phase 3: BM25 over the top 200)."""


class LexicalSearch:
    """Keyword search over an open index database."""

    def __init__(self, conn: sqlite3.Connection, *, candidates: int = CANDIDATES) -> None:
        if candidates < 1:
            raise ValueError(f"candidates must be at least 1, got {candidates}")
        self._conn = conn
        self._candidates = candidates

    def search(
        self,
        query: str,
        top: int = 10,
        *,
        scope: Scope | None = None,
        photo_text: bool = False,
        every_word: bool = False,
    ) -> list[FileHit]:
        """The ``top`` files whose words best match ``query``, best first. A query without words
        finds nothing. Text read in photos is searched on its own, with ``photo_text``
        (:mod:`deepsearch.search.photo_text`). ``every_word``: only
        passages that have every word."""
        if top < 1:
            raise ValueError(f"top must be at least 1, got {top}")
        hits = keywords.match(
            self._conn,
            query,
            limit=max(self._candidates, top),
            scope=scope,
            photo_text=photo_text,
            every_word=every_word,
        )
        files = best_chunk_per_file(
            self._conn, ((hit.chunk_id, hit.score) for hit in hits), scope=scope
        )
        log.debug("Keyword search: %d files from %d chunks", len(files), len(hits))
        return files[:top]

    def coverage(self, query: str) -> float | None:
        """The share of ``query``'s words that are anywhere in the index
        (:func:`deepsearch.store.keywords.coverage`); None for a query without words."""
        return keywords.coverage(self._conn, query)
