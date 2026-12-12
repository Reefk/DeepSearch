"""Fusion: one ranked list of files from several (meaning search, keyword search; Phase 3).

The two searches score on different scales (cosine similarity around 0.3-0.9, BM25 anything from
0 up), so their raw scores can't simply be added. Three ways to combine them, behind one
interface, so the evaluation can compare them (ADR-006):

* :class:`RRF` (reciprocal rank fusion): each list adds ``weight / (k + rank)``. Uses only the
  ranks, so the scales never matter. The common default (Elasticsearch, Azure AI Search).
* :class:`ZScore`: each list's scores become z-scores (how many standard deviations above that
  list's mean), then a weighted sum. The per-list normalization is an idea from Mesa (MIT); this
  code is our own.
* :class:`Linear`: each list's scores are scaled to 0..1 (min-max), then a weighted sum: a convex
  combination, which beats RRF once its weight is tuned on ~40 graded queries (Bruch et al.,
  2023).

Rules shared by all three:

* A file is identified by its path (copies are already one result, ADR-016).
* A file missing from a list counts as that list's lowest value: it wasn't good enough to be in it.
  When every file in a list scored the same (one result, say: a name that matches one file), a
  missing file counts one unit lower, or it would tie with the files the list found.
  Except where the list *can't* hold it: a file without text (kept by name only, say) is never in
  meaning or keyword search, so its score comes from the lists that found it, scaled up to the
  full weight, as if it did as well everywhere. Otherwise an exact name match on a photo could
  never beat a text file that merely mentions the photo (found in the Phase 3 ablation).
* The result keeps the chunk from the list where the file ranked best (the first list on a tie),
  and says which lists found it in ``FileHit.matched_by`` (the match explanation: "words",
  "meaning" or both).
* Equal fused scores are ordered by path, so results repeat exactly.
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Protocol

from deepsearch.search.results import FileHit

RRF_K = 60
"""RRF's damping constant: the standard value from the original paper (Cormack et al., 2009)."""


class Fusion(Protocol):
    """Combines ranked lists of files, given by source name in a fixed order."""

    def fuse(self, lists: Mapping[str, Sequence[FileHit]]) -> list[FileHit]:
        """One list, best first. Each input list must be ranked best first."""
        ...


def _weight(weights: Mapping[str, float], source: str) -> float:
    return weights.get(source, 1.0)


@dataclass(frozen=True, slots=True)
class RRF:
    k: int = RRF_K
    weights: Mapping[str, float] = field(default_factory=dict[str, float])
    """Per source; a source not listed weighs 1."""

    def fuse(self, lists: Mapping[str, Sequence[FileHit]]) -> list[FileHit]:
        scores: dict[str, float] = {}
        for source, hits in lists.items():
            weight = _weight(self.weights, source)
            for rank, hit in enumerate(hits, 1):
                scores[hit.path] = scores.get(hit.path, 0.0) + weight / (self.k + rank)
        return _combine(lists, _scale_textless(lists, self.weights, scores))


@dataclass(frozen=True, slots=True)
class ZScore:
    weights: Mapping[str, float] = field(default_factory=dict[str, float])
    """Per source; a source not listed weighs 1."""

    def fuse(self, lists: Mapping[str, Sequence[FileHit]]) -> list[FileHit]:
        return _weighted_sum(lists, self.weights, _z_scores)


@dataclass(frozen=True, slots=True)
class Linear:
    weights: Mapping[str, float] = field(default_factory=dict[str, float])
    """Per source; a source not listed weighs 1."""

    def fuse(self, lists: Mapping[str, Sequence[FileHit]]) -> list[FileHit]:
        return _weighted_sum(lists, self.weights, _min_max)


def _z_scores(values: Sequence[float]) -> list[float]:
    """How far each value is above the mean, in standard deviations; all 0 when they are equal."""
    mean = sum(values) / len(values)
    spread = math.sqrt(sum((value - mean) ** 2 for value in values) / len(values))
    return [0.0 if spread == 0 else (value - mean) / spread for value in values]


def _min_max(values: Sequence[float]) -> list[float]:
    """Each value scaled to 0..1 between the list's lowest and highest; all 1 when they are equal
    (each is the best seen)."""
    low, high = min(values), max(values)
    return [1.0 if high == low else (value - low) / (high - low) for value in values]


def _weighted_sum(
    lists: Mapping[str, Sequence[FileHit]],
    weights: Mapping[str, float],
    normalize: "_Normalize",
) -> list[FileHit]:
    normalized: dict[str, dict[str, float]] = {}
    missing: dict[str, float] = {}
    for source, hits in lists.items():
        if hits:
            values = normalize([hit.score for hit in hits])
            normalized[source] = {hit.path: value for hit, value in zip(hits, values, strict=True)}
            missing[source] = _missing_value(values)
    paths = {path for per_path in normalized.values() for path in per_path}
    textless = _textless(lists)
    scores = {
        path: sum(
            _weight(weights, source) * per_path.get(path, missing[source])
            for source, per_path in normalized.items()
            if path not in textless or path in per_path  # only the lists that can hold it
        )
        for path in paths
    }
    return _combine(lists, _scale_textless(lists, weights, scores))


def _missing_value(values: Sequence[float]) -> float:
    """What a file missing from a list counts as: the list's lowest value, or one unit lower when
    all its values are equal (min-max: 0 below 1; z-score: -1 below 0), so a list with one result
    still lifts that result above the files it didn't find."""
    low = min(values)
    return low - 1.0 if low == max(values) else low


def _textless(lists: Mapping[str, Sequence[FileHit]]) -> set[str]:
    """The files without text: only name search can find them."""
    return {hit.path for hits in lists.values() for hit in hits if not hit.has_text}


def _scale_textless(
    lists: Mapping[str, Sequence[FileHit]], weights: Mapping[str, float], scores: dict[str, float]
) -> dict[str, float]:
    """Each file without text scored over all the lists' weight, not only the lists that could
    hold it (see the module docstring)."""
    textless = _textless(lists)
    if not textless:
        return scores
    total = sum(_weight(weights, source) for source, hits in lists.items() if hits)
    for path in textless:
        held = sum(
            _weight(weights, source)
            for source, hits in lists.items()
            if any(hit.path == path for hit in hits)
        )
        if held > 0:
            scores[path] *= total / held
    return scores


class _Normalize(Protocol):
    def __call__(self, values: Sequence[float], /) -> list[float]: ...


def _combine(lists: Mapping[str, Sequence[FileHit]], scores: Mapping[str, float]) -> list[FileHit]:
    """The fused files: each with its fused score, the chunk from the list where it ranked best,
    and the lists that found it."""
    best: dict[str, tuple[int, FileHit]] = {}  # path -> (rank, hit) in its best list
    found_by: dict[str, list[str]] = {}
    for source, hits in lists.items():
        for rank, hit in enumerate(hits, 1):
            found_by.setdefault(hit.path, []).append(source)
            if hit.path not in best or rank < best[hit.path][0]:
                best[hit.path] = (rank, hit)
    fused = [
        replace(hit, score=scores[path], matched_by=tuple(found_by[path]))
        for path, (_, hit) in best.items()
    ]
    return sorted(fused, key=lambda hit: (-hit.score, hit.path))
