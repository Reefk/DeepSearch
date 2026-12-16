"""Trust: signs that a query has no real answer in the index (Phase 7).

Fusion ranks files, but its scores can't tell a good match from the least-bad one: min-max scaling
is relative to each query, so the top fused result always scores near 1. The signs of "nothing
really matches" come from each search's own, raw scores instead (ROADMAP Phase 7):

* ``top_meaning``: the best cosine similarity in meaning search. Model-specific: each model has
  its own range, so a threshold on it is measured per model.
* ``top_words``: the best BM25 score in keyword search (None when no indexed word of the query is
  found at all, a strong sign by itself).
* ``gap_meaning``: how far the best cosine stands above the mean of the next ten. A query with no
  answer tends to give a *flat* list, where the top result is no better than the rest (research
  radar 2026-12-16: the top score alone is a weak sign in recent papers).
* ``agree``: whether meaning and keyword search put the same file first.

These are measured by ``eval`` first; the rule that hides weak results is chosen from the numbers.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from deepsearch.search.hybrid import MEANING, WORDS
from deepsearch.search.results import FileHit

GAP_DEPTH = 10
"""How many results after the first make up the "rest" that ``gap_meaning`` compares against."""


@dataclass(frozen=True, slots=True)
class Signals:
    """The raw-score signs for one query. None where a search didn't run or found nothing."""

    top_meaning: float | None
    top_words: float | None
    gap_meaning: float | None
    agree: bool | None
    """None unless both searches found something."""


def signals(lists: Mapping[str, Sequence[FileHit]]) -> Signals:
    """The signals from each search's own list, by source name (raw scores, best first)."""
    meaning = list(lists.get(MEANING, ()))
    words = list(lists.get(WORDS, ()))
    return Signals(
        top_meaning=meaning[0].score if meaning else None,
        top_words=words[0].score if words else None,
        gap_meaning=_gap(meaning),
        agree=meaning[0].path == words[0].path if meaning and words else None,
    )


def _gap(hits: Sequence[FileHit]) -> float | None:
    """The best score minus the mean of the next :data:`GAP_DEPTH`; None with fewer than two."""
    rest = [hit.score for hit in hits[1 : GAP_DEPTH + 1]]
    if not rest:
        return None
    return hits[0].score - sum(rest) / len(rest)
