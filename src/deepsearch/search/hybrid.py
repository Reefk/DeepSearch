"""Hybrid search: several searches, combined by a :class:`Fusion` (Phase 3).

Each search returns its best :data:`DEPTH` files (or ``top``, if more are asked for), and the
fusion ranks them together. Meaning search finds "the bill from November" when the file says
"invoice"; keyword search finds ``INV-2024-11`` exactly; name search finds
``Invoice_November.pdf`` from "invoice nov", even a zip whose text can't be read. Together each
covers the others' misses.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from deepsearch.search.fusion import Fusion
from deepsearch.search.results import FileHit
from deepsearch.search.routing import Router
from deepsearch.store.filters import Scope

DEPTH = 50
"""Files taken from each search before fusion: a starting value, checked in the ablation (a
deeper list costs time and rarely changes the top 10)."""

MEANING = "meaning"
WORDS = "words"
NAME = "name"
PHOTO_TEXT = "photo_text"
"""Photos found by the text in them (Phase 12, :mod:`deepsearch.search.photo_text`)."""
PHOTO = "photo"
"""Photos found by what they show (Phase 10, :mod:`deepsearch.search.photos`)."""


class Searcher(Protocol):
    """Anything that ranks files for a query: meaning, keyword, name or hybrid search. With
    ``scope``, only the files in it are ranked (Phase 11, :mod:`deepsearch.store.filters`)."""

    def search(self, query: str, top: int = 10, *, scope: Scope | None = None) -> list[FileHit]: ...


class HybridSearch:
    """Searches given by name (:data:`MEANING`, :data:`WORDS`, :data:`NAME`), fused into one
    list; each result says which of them found it. With a ``router``, the fusion is chosen per
    query (a code weighs keywords more, :mod:`deepsearch.search.routing`); ``fusion`` is used
    otherwise."""

    def __init__(
        self,
        searchers: Mapping[str, Searcher],
        fusion: Fusion,
        *,
        depth: int = DEPTH,
        router: Router | None = None,
    ) -> None:
        if not searchers:
            raise ValueError("hybrid search needs at least one search")
        if depth < 1:
            raise ValueError(f"depth must be at least 1, got {depth}")
        self._searchers = dict(searchers)
        self._fusion = fusion
        self._depth = depth
        self._router = router

    @property
    def meaning(self) -> Searcher | None:
        """The meaning search inside, if any (reports name its vector index)."""
        return self._searchers.get(MEANING)

    @property
    def words(self) -> Searcher | None:
        """The keyword search inside, if any (it tells which query words the index has)."""
        return self._searchers.get(WORDS)

    def search(self, query: str, top: int = 10, *, scope: Scope | None = None) -> list[FileHit]:
        """The ``top`` files for ``query``, best first, each saying which search found it."""
        return self.ranked(query, top, scope=scope).hits

    def ranked(self, query: str, top: int = 10, *, scope: Scope | None = None) -> "Ranked":
        """Like :meth:`search`, and each search's own list too, with its raw scores (fusion
        replaces them; the "no answer" signs need them, :mod:`deepsearch.search.trust`)."""
        if top < 1:
            raise ValueError(f"top must be at least 1, got {top}")
        depth = max(self._depth, top)
        lists: dict[str, Sequence[FileHit]] = {
            name: searcher.search(query, depth, scope=scope)
            for name, searcher in self._searchers.items()
        }
        fusion, route = self._fusion, None
        if self._router is not None:
            best = next((hit.text for hit in lists.get(MEANING, ()) if hit.has_text), None)
            chosen = self._router.route(query, best)
            fusion, route = chosen.fusion, chosen.kind
        return Ranked(hits=fusion.fuse(lists)[:top], lists=lists, route=route)


@dataclass(frozen=True, slots=True)
class Ranked:
    """A search's results, and the lists they were fused from."""

    hits: list[FileHit]
    """The files, best first."""
    lists: Mapping[str, Sequence[FileHit]]
    """Each search's own list, by name (:data:`MEANING`, :data:`WORDS`, :data:`NAME`), with its
    raw scores: cosine for meaning, BM25 for words."""
    coverage: float | None = None
    """The share of the query's words found anywhere in the index (set by
    :func:`deepsearch.search.factory.ranked`); None without keyword search."""
    route: str | None = None
    """The query's kind, if it was routed (``code``, ``cross`` or ``plain``,
    :mod:`deepsearch.search.routing`); None when every query is fused alike."""
    photo_query: str | None = None
    """The English words photo search looked for, when the query was translated (Phase 10,
    :class:`deepsearch.search.photos.PhotoHits`); None otherwise."""
