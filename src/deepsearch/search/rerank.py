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
   (:mod:`deepsearch.search.results`). The result then points at that passage.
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

    def ranked(self, query: str, top: int = 10) -> Ranked: ...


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
    ) -> None:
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

    @property
    def base(self) -> RankedSearch:
        return self._base

    @property
    def words(self) -> Searcher | None:
        return self._base.words

    @property
    def reranker(self) -> Reranker:
        return self._reranker

    def search(self, query: str, top: int = 10) -> list[FileHit]:
        return self.ranked(query, top).hits

    def ranked(self, query: str, top: int = 10) -> Ranked:
        """The fast search's results with its top ``candidates`` re-ordered; ``top`` of them."""
        found = self._base.ranked(query, max(top, self._candidates))
        hits = rerank(
            query,
            found.hits,
            found,
            self._reranker,
            candidates=self._candidates,
            per_file=self._per_file,
            passage_chars=self._passage_chars,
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
) -> list[FileHit]:
    """``hits`` with the files with text among the top ``candidates`` re-ordered by their best
    passage's reranker score; the rest in place (steps 2 and 3)."""
    chosen = candidates_of(hits, found, candidates=candidates, per_file=per_file)
    if not chosen:
        return list(hits)
    texts = [
        _passage(passage.text, query, passage_chars)
        for candidate in chosen
        for passage in candidate.passages
    ]
    scores = iter(reranker.score(query, texts))
    best: list[tuple[float, int, FileHit]] = []
    for rank, candidate in enumerate(chosen):
        scored = [(next(scores), passage) for passage in candidate.passages]
        top_score, top_passage = max(scored, key=lambda pair: pair[0])  # the first on a tie
        best.append((top_score, rank, _pointing_at(candidate.hit, top_passage)))
    reordered = iter(hit for _, _, hit in sorted(best, key=lambda item: (-item[0], item[1])))
    moved = {candidate.hit.path for candidate in chosen}
    return [
        next(reordered) if index < candidates and hit.path in moved else hit
        for index, hit in enumerate(hits)
    ]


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
