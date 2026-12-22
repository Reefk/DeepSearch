"""Reranking: the fast search's best files, re-ordered by a reranker (Phase 8).

The fast search (meaning + keywords + names, fused) finds the candidates; a reranker
(:mod:`deepsearch.models.reranker`) then reads the query together with each candidate's text and
re-orders them. It is slow (the model runs once per passage, at search time), so it only sees the
top ``candidates`` files.

1. **Which text.** A file is a list of chunks, and different searches may have liked different
   ones. Each candidate brings the chunk it was fused with and the best chunk of every other
   search that found it, at most ``per_file`` different ones (meaning first, then keywords). With
   ``passage_chars``, each chunk is cut to the window around the query's words (the snippet's
   rule, :mod:`deepsearch.text.snippets`): fewer tokens, so faster.
2. **One score per file:** its best passage's score, as the fast search does with chunks
   (:mod:`deepsearch.search.results`). The result then points at that passage. With ``weight``
   below 1, that score is blended with the fast search's own: both are scaled to 0..1 over the
   candidates (min-max, as hybrid search's fusion does) and mixed, ``weight`` for the reranker.
   The reranker alone (1.0) lost points in the first measurement (codes above all, Phase 8):
   the fast search knows things it doesn't, such as file names and exact codes.
3. **Who moves.** Only files with text can be reranked. A file found by its name alone (no text)
   keeps its place, and the reranked files fill the other places of the top ``candidates``;
   everything below them stays in the fast search's order. A tie keeps the fast order.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Protocol

from deepsearch.models.reranker import Reranker
from deepsearch.search.hybrid import MEANING, WORDS, Ranked, Searcher
from deepsearch.search.results import FileHit
from deepsearch.store.filters import Scope
from deepsearch.text.snippets import make_snippet

CANDIDATES = 20
"""Files re-read by default: a starting value for the measurement (ROADMAP: 20-50, set by the
time it takes on a CPU)."""
PER_FILE = 2
"""Passages per file: the fused one and the other search's best, if different."""
_ORDER = (MEANING, WORDS)


class RankedSearch(Protocol):
    """A search that also returns the lists behind its results (:class:`HybridSearch`)."""

    @property
    def words(self) -> Searcher | None: ...

    def ranked(self, query: str, top: int = 10, *, scope: Scope | None = None) -> Ranked: ...


@dataclass(frozen=True, slots=True)
class Candidate:
    """One file the reranker reads, with the passages it reads for it."""

    hit: FileHit
    passages: tuple[FileHit, ...]
    """Hits of the same file pointing at different chunks; the first is the fused one."""


class RerankedSearch:
    """``base``'s results, the top ``candidates`` re-ordered by ``reranker``."""

    def __init__(
        self,
        base: RankedSearch,
        reranker: Reranker,
        *,
        candidates: int = CANDIDATES,
        per_file: int = PER_FILE,
        passage_chars: int | None = None,
        weight: float = 1.0,
    ) -> None:
        if not 0 <= weight <= 1:
            raise ValueError(f"weight must be between 0 and 1, got {weight}")
        if candidates < 1 or per_file < 1:
            raise ValueError(
                f"candidates and per_file must be at least 1: {candidates}, {per_file}"
            )
        if passage_chars is not None and passage_chars < 50:
            raise ValueError(f"passage_chars must be at least 50, got {passage_chars}")
        self._base = base
        self._reranker = reranker
        self._candidates = candidates
        self._per_file = per_file
        self._passage_chars = passage_chars
        self._weight = weight

    @property
    def base(self) -> RankedSearch:
        return self._base

    @property
    def words(self) -> Searcher | None:
        return self._base.words

    @property
    def reranker(self) -> Reranker:
        return self._reranker

    def search(self, query: str, top: int = 10, *, scope: Scope | None = None) -> list[FileHit]:
        return self.ranked(query, top, scope=scope).hits

    def ranked(self, query: str, top: int = 10, *, scope: Scope | None = None) -> Ranked:
        """The fast search's results with its top ``candidates`` re-ordered; ``top`` of them."""
        found = self._base.ranked(query, max(top, self._candidates), scope=scope)
        hits = rerank(
            query,
            found.hits,
            found,
            self._reranker,
            candidates=self._candidates,
            per_file=self._per_file,
            passage_chars=self._passage_chars,
            weight=self._weight,
        )
        return replace(found, hits=hits[:top])


def candidates_of(
    hits: Sequence[FileHit], found: Ranked, *, candidates: int, per_file: int
) -> list[Candidate]:
    """The files with text among the top ``candidates``, each with its passages (step 1)."""
    by_list = {name: {hit.path: hit for hit in found.lists.get(name, ())} for name in _ORDER}
    chosen: list[Candidate] = []
    for hit in hits[:candidates]:
        if not hit.has_text:
            continue
        passages = [hit]
        for name in _ORDER:
            other = by_list[name].get(hit.path)
            if other is not None and other.has_text and other.chunk_id not in _chunks(passages):
                passages.append(other)
        chosen.append(Candidate(hit, tuple(passages[:per_file])))
    return chosen


def rerank(
    query: str,
    hits: Sequence[FileHit],
    found: Ranked,
    reranker: Reranker,
    *,
    candidates: int = CANDIDATES,
    per_file: int = PER_FILE,
    passage_chars: int | None = None,
    weight: float = 1.0,
) -> list[FileHit]:
    """``hits`` with the files with text among the top ``candidates`` re-ordered by their best
    passage's reranker score, blended with the fast score by ``weight``; the rest in place
    (steps 2 and 3)."""
    if not 0 <= weight <= 1:
        raise ValueError(f"weight must be between 0 and 1, got {weight}")
    chosen = candidates_of(hits, found, candidates=candidates, per_file=per_file)
    if not chosen:
        return list(hits)
    texts = [
        _passage(passage.text, query, passage_chars)
        for candidate in chosen
        for passage in candidate.passages
    ]
    scores = iter(reranker.score(query, texts))
    best: list[tuple[float, FileHit]] = []
    for candidate in chosen:
        scored = [(next(scores), passage) for passage in candidate.passages]
        top_score, top_passage = max(scored, key=lambda pair: pair[0])  # the first on a tie
        best.append((top_score, _pointing_at(candidate.hit, top_passage)))
    reranked = _scaled([score for score, _ in best])
    fast = _scaled([candidate.hit.score for candidate in chosen])
    blended = [weight * r + (1 - weight) * f for r, f in zip(reranked, fast, strict=True)]
    order = sorted(range(len(best)), key=lambda i: (-blended[i], i))  # a tie keeps the fast order
    reordered = iter(best[i][1] for i in order)
    moved = {candidate.hit.path for candidate in chosen}
    return [
        next(reordered) if index < candidates and hit.path in moved else hit
        for index, hit in enumerate(hits)
    ]


def _scaled(values: Sequence[float]) -> list[float]:
    """Min-max to 0..1; all equal: all 0 (nothing to tell them apart)."""
    low, high = min(values), max(values)
    if high == low:
        return [0.0] * len(values)
    return [(value - low) / (high - low) for value in values]


def _passage(text: str, query: str, chars: int | None) -> str:
    if chars is None or len(text) <= chars:
        return text
    return make_snippet(text, query, limit=chars).text


def _pointing_at(hit: FileHit, passage: FileHit) -> FileHit:
    """``hit`` (its score, copies and the searches that found it) with ``passage``'s chunk."""
    if passage.chunk_id == hit.chunk_id:
        return hit
    return replace(
        hit,
        chunk_id=passage.chunk_id,
        locator_kind=passage.locator_kind,
        locator_start=passage.locator_start,
        locator_end=passage.locator_end,
        text=passage.text,
    )


def _chunks(passages: Sequence[FileHit]) -> set[int]:
    return {passage.chunk_id for passage in passages}
