"""Hybrid search: meaning search and keyword search, combined by a :class:`Fusion` (Phase 3).

Each search returns its best :data:`DEPTH` files (or ``top``, if more are asked for), and the
fusion ranks them together. Meaning search finds "the bill from November" when the file says
"invoice"; keyword search finds ``INV-2024-11`` exactly. Together each covers the other's misses.
"""

from collections.abc import Sequence
from typing import Protocol

from deepsearch.search.fusion import Fusion
from deepsearch.search.results import FileHit

DEPTH = 50
"""Files taken from each search before fusion: a starting value, checked in the ablation (a
deeper list costs time and rarely changes the top 10)."""

MEANING = "meaning"
WORDS = "words"


class Searcher(Protocol):
    """Anything that ranks files for a query: meaning, keyword or hybrid search."""

    def search(self, query: str, top: int = 10) -> list[FileHit]: ...


class HybridSearch:
    def __init__(
        self, meaning: Searcher, words: Searcher, fusion: Fusion, *, depth: int = DEPTH
    ) -> None:
        if depth < 1:
            raise ValueError(f"depth must be at least 1, got {depth}")
        self._meaning = meaning
        self._words = words
        self._fusion = fusion
        self._depth = depth

    @property
    def meaning(self) -> Searcher:
        """The meaning search inside (reports name its vector index)."""
        return self._meaning

    def search(self, query: str, top: int = 10) -> list[FileHit]:
        """The ``top`` files for ``query``, best first, each saying which search found it."""
        if top < 1:
            raise ValueError(f"top must be at least 1, got {top}")
        depth = max(self._depth, top)
        lists: dict[str, Sequence[FileHit]] = {
            MEANING: self._meaning.search(query, depth),
            WORDS: self._words.search(query, depth),
        }
        return self._fusion.fuse(lists)[:top]
