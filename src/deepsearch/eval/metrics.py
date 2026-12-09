"""Search quality metrics for one query (ROADMAP Phase 2). The runner averages them over queries.

Each function takes the files search returned, **best first**, and the query's graded relevant
files (``{path: grade}``; 2 = the answer, 1 = partly relevant, not listed = 0). Grade 1 or 2 counts
as relevant. A query with no relevant file (``no_answer``) has no recall, MRR or nDCG: those
functions return ``None`` and the runner leaves such queries out of the averages.

* **Recall@k**: the share of the relevant files that appear in the top ``k``. "Did we find them?"
* **MRR@10** (mean reciprocal rank): 1 / the rank of the first relevant file, 0 if none is in the
  top 10. "How far down is the first good result?" Rank 1 -> 1.0, rank 2 -> 0.5, rank 4 -> 0.25.
* **nDCG@10** (normalized discounted cumulative gain): every relevant file in the top 10 earns its
  gain, ``2**grade - 1`` (3 for an answer, 1 for a partly relevant file), divided by
  ``log2(rank + 1)``, so lower ranks count less. Dividing by the best possible total (the ideal
  order) puts it between 0 and 1. It is the only one of the three that sees the grades and the
  whole order.

Ties are not decided here: search returns them in a fixed order (by path), and the metrics take
that order as given.
"""

import math
from collections.abc import Mapping, Sequence


def recall_at(k: int, ranked: Sequence[str], relevant: Mapping[str, int]) -> float | None:
    _check_k(k)
    wanted = _relevant_files(relevant)
    if not wanted:
        return None
    return len(wanted & set(ranked[:k])) / len(wanted)


def reciprocal_rank_at(k: int, ranked: Sequence[str], relevant: Mapping[str, int]) -> float | None:
    _check_k(k)
    wanted = _relevant_files(relevant)
    if not wanted:
        return None
    for rank, path in enumerate(ranked[:k], start=1):
        if path in wanted:
            return 1 / rank
    return 0.0


def ndcg_at(k: int, ranked: Sequence[str], relevant: Mapping[str, int]) -> float | None:
    _check_k(k)
    if not _relevant_files(relevant):
        return None
    seen: set[str] = set()
    gains: list[int] = []
    for path in ranked[:k]:
        gains.append(0 if path in seen else relevant.get(path, 0))  # a repeated file earns once
        seen.add(path)
    ideal = sorted((grade for grade in relevant.values() if grade > 0), reverse=True)[:k]
    return _dcg(gains) / _dcg(ideal)


def percentile(values: Sequence[float], q: float) -> float:
    """The value below which ``q`` percent of ``values`` fall, interpolating between the two
    closest (as numpy's default does): p50 is the median, p95 the slow end."""
    if not values:
        raise ValueError("no values")
    if not 0 <= q <= 100:
        raise ValueError(f"q must be between 0 and 100, got {q}")
    ordered = sorted(values)
    position = (len(ordered) - 1) * q / 100
    low = math.floor(position)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def _dcg(grades: Sequence[int]) -> float:
    return sum((2**grade - 1) / math.log2(rank + 1) for rank, grade in enumerate(grades, start=1))


def _relevant_files(relevant: Mapping[str, int]) -> set[str]:
    return {path for path, grade in relevant.items() if grade > 0}


def _check_k(k: int) -> None:
    if k < 1:
        raise ValueError(f"k must be at least 1, got {k}")
