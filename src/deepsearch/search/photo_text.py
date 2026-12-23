"""Photos found by the text in them (Phase 12, ADR-012), merged into the one result list.

A phone holds thousands of screenshots, and a short chat or receipt matches almost any question a
little. Ranked together with the documents, 1,000 made-up screenshots took nDCG@10 of the English
test questions from 0.91 to 0.80 (2026-12-23). So the two are searched apart:

* document search doesn't see photo text at all (``photo_text=False`` in
  :mod:`deepsearch.search.semantic` and :mod:`deepsearch.search.lexical`);
* photo text is searched by meaning and by words in lists of its own, fused by rank.

In the list of all types, a photo joins when its text has **every word** of the query, or when it is
**clearly closer in meaning** than the best document (:class:`Enough`). When the documents clearly
match, their first few stay first, as for photos found by what they show
(:class:`deepsearch.search.factory.WithPhotoText`). A search for photos takes every one found.
"""

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass, replace

from deepsearch.search.fusion import RRF_K
from deepsearch.search.hybrid import DEPTH, MEANING, WORDS
from deepsearch.search.lexical import LexicalSearch
from deepsearch.search.results import FileHit
from deepsearch.search.semantic import SemanticSearch
from deepsearch.store.filters import Scope, has_photo_text

MOST = 12
"""Photos that may join a list of all types: as many as its photo grid shows. A word that is in
hundreds of screenshots would crowd the documents out."""


@dataclass(frozen=True, slots=True)
class Enough:
    """When a photo's text is close enough in meaning to join without having every word."""

    sure: float | None
    """The model's score of a clear match (:func:`deepsearch.search.trust.sure_for`); None: not
    measured, only the best document counts."""
    margin: float
    """How much closer it must be (:data:`deepsearch.search.trust.PHOTO_TEXT_MARGIN`)."""

    def floor(self, best_document: float | None) -> float:
        known = [score for score in (self.sure, best_document) if score is not None]
        return max(known) + self.margin if known else float("-inf")


class PhotoTextSearch:
    """Searches the text read in photos only."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        *,
        meaning: SemanticSearch | None,
        words: LexicalSearch | None,
        enough: Enough | None,
    ) -> None:
        self._conn = conn
        self._meaning = meaning
        self._words = words
        self._enough = enough

    def find(
        self, query: str, *, scope: Scope | None, best_document: float | None, every: bool
    ) -> list[FileHit]:
        """The photos that join the results, best first; all that were found with ``every``."""
        if not has_photo_text(self._conn):
            return []
        lists: dict[str, list[FileHit]] = {}
        if self._meaning is not None and self._enough is not None:
            floor = float("-inf") if every else self._enough.floor(best_document)
            close = self._meaning.search(query, DEPTH, scope=scope, photo_text=True)
            lists[MEANING] = [hit for hit in close if hit.score >= floor]
        if self._words is not None:
            lists[WORDS] = self._words.search(
                query, DEPTH, scope=scope, photo_text=True, every_word=not every
            )
        found = _fused(lists)
        return found if every else found[:MOST]


def _fused(lists: dict[str, list[FileHit]]) -> list[FileHit]:
    """The photos of both lists by reciprocal rank fusion, each with its first list's passage."""
    hits: dict[str, FileHit] = {}
    for name, found in lists.items():
        for rank, hit in enumerate(found, start=1):
            known = hits.get(hit.path)
            score = 1 / (RRF_K + rank)
            hits[hit.path] = (
                replace(hit, score=score, matched_by=(name,))
                if known is None
                else replace(known, score=known.score + score, matched_by=(*known.matched_by, name))
            )
    return sorted(hits.values(), key=lambda hit: (-hit.score, hit.path))


def merged(documents: Sequence[FileHit], photos: Sequence[FileHit], keep: int) -> list[FileHit]:
    """One list by rank, the first ``keep`` documents first. A photo found before (by its name)
    shows its text instead, and counts for both."""
    scores = {hit.path: 1 / (RRF_K + rank) for rank, hit in enumerate(documents, start=1)}
    hits = {hit.path: hit for hit in documents}
    for rank, photo in enumerate(photos, start=1):
        scores[photo.path] = scores.get(photo.path, 0.0) + 1 / (RRF_K + keep + rank)
        before = hits[photo.path].matched_by if photo.path in hits else ()
        why = tuple(dict.fromkeys((*before, *photo.matched_by)))
        hits[photo.path] = replace(photo, matched_by=why)
    first = [hit.path for hit in documents[:keep]]
    rest = sorted(set(hits) - set(first), key=lambda path: (-scores[path], path))
    # The kept documents get at least the score of the file after them: scores go down the list.
    floor = scores[rest[0]] if rest else 0.0
    return [
        *(replace(hits[path], score=max(scores[path], floor)) for path in first),
        *(replace(hits[path], score=scores[path]) for path in rest),
    ]
