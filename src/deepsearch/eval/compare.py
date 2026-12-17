"""Compare two evaluation runs (their JSON reports): what changed, and did quality drop?

``compare`` lists every metric overall and per query type, with run A's value, run B's and the
change (B - A). ``drops`` is the quality gate (ROADMAP Phase 2): the gated metrics, nDCG@10 and
Recall@10 overall, may not fall by more than ``max_drop`` (0.02 = 2 points). A run on other
queries can't be compared fairly, so that is refused.

**Is a change real?** (ROADMAP Phase 5.) Each change also gets a 95% range from a *paired
bootstrap*: the per-question differences (B - A on the same question) are drawn again at random,
with replacement, many times; the middle 95% of the averages of those draws is the range. With a
few dozen questions a change of a few hundredths can be chance; when the range includes 0, the
change may be noise.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

METRICS = ("ndcg_10", "recall_10", "mrr_10", "recall_5", "ndcg_20", "recall_50")
GATED = ("ndcg_10", "recall_10")
LABELS = {
    "ndcg_10": "nDCG@10",
    "recall_10": "Recall@10",
    "mrr_10": "MRR@10",
    "recall_5": "Recall@5",
    "ndcg_20": "nDCG@20",
    "recall_50": "Recall@50",
}
RESAMPLES = 10_000
"""Bootstrap draws per change. More draws only steady the range's ends; they don't narrow it."""
_CHUNK = 500  # draws made at once: bounds the memory (500 x 3,000 questions ~ 12 MB)


@dataclass(frozen=True, slots=True)
class Interval:
    """The 95% range of a change, from a paired bootstrap over ``questions``."""

    low: float
    high: float
    questions: int

    @property
    def includes_zero(self) -> bool:
        return self.low <= 0 <= self.high


class CompareError(ValueError):
    """The two runs can't be compared."""


@dataclass(frozen=True, slots=True)
class Change:
    group: str
    """``all``, or a query type such as ``paraphrase``."""
    metric: str
    a: float | None
    b: float | None
    interval: Interval | None = None
    """None when fewer than 2 questions have the metric in both runs (e.g. a report written before
    the metric was added)."""

    @property
    def delta(self) -> float | None:
        return None if self.a is None or self.b is None else round(self.b - self.a, 4)


def compare(
    a: Mapping[str, Any], b: Mapping[str, Any], *, resamples: int = RESAMPLES, seed: int = 0
) -> list[Change]:
    """Every metric overall, then per query type. The same ``seed`` gives the same ranges."""
    _check_comparable(a, b)
    queries_b = {query["id"]: query for query in b["queries"]}
    pairs = [(query, queries_b[query["id"]]) for query in a["queries"]]

    def change(group: str, metric: str, value_a: float | None, value_b: float | None) -> Change:
        in_group = [pair for pair in pairs if group == "all" or pair[0].get("type") == group]
        diffs = [
            qb[metric] - qa[metric]
            for qa, qb in in_group
            if qa.get(metric) is not None and qb.get(metric) is not None
        ]
        return Change(group, metric, value_a, value_b, paired_bootstrap(diffs, resamples, seed))

    changes = [
        change("all", metric, a["overall"].get(metric), b["overall"].get(metric))
        for metric in METRICS
    ]
    for group in sorted(set(a["by_type"]) | set(b["by_type"])):
        for metric in METRICS:
            changes.append(
                change(
                    group,
                    metric,
                    a["by_type"].get(group, {}).get(metric),
                    b["by_type"].get(group, {}).get(metric),
                )
            )
    return changes


def paired_bootstrap(
    diffs: Sequence[float], resamples: int = RESAMPLES, seed: int = 0
) -> Interval | None:
    """The 95% range of the mean of ``diffs`` (one B - A difference per question): the 2.5th and
    97.5th percentiles of the means of ``resamples`` random draws of the questions, with
    replacement. None with fewer than 2 questions: there is nothing to resample."""
    if len(diffs) < 2:
        return None
    values = np.asarray(diffs, dtype=np.float64)
    rng = np.random.default_rng(seed)
    means = np.empty(resamples)
    for start in range(0, resamples, _CHUNK):
        count = min(_CHUNK, resamples - start)
        picks = rng.integers(0, len(values), size=(count, len(values)))
        means[start : start + count] = values[picks].mean(axis=1)
    low, high = np.percentile(means, [2.5, 97.5])
    return Interval(round(float(low), 4), round(float(high), 4), len(values))


def drops(changes: Sequence[Change], max_drop: float) -> list[Change]:
    """The gated overall metrics that fell by more than ``max_drop``."""
    if max_drop < 0:
        raise ValueError(f"max_drop can't be negative, got {max_drop}")
    return [
        change
        for change in changes
        if change.group == "all"
        and change.metric in GATED
        and change.delta is not None
        and change.delta < -max_drop - 1e-9  # exactly max_drop is allowed
    ]


def latency(run: Mapping[str, Any]) -> tuple[float, float]:
    return run["overall"]["latency_p50_ms"], run["overall"]["latency_p95_ms"]


def _check_comparable(a: Mapping[str, Any], b: Mapping[str, Any]) -> None:
    for run, label in ((a, "A"), (b, "B")):
        if not isinstance(run.get("overall"), dict) or "queries" not in run:
            raise CompareError(f"run {label} is not an evaluation report (its .json file)")
    if _questions(a) != _questions(b):
        raise CompareError(
            f"the two runs used different queries or grades ({len(a['queries'])} and "
            f"{len(b['queries'])} queries); compare runs of the same queries file"
        )


def _questions(run: Mapping[str, Any]) -> dict[str, tuple[str, dict[str, int]]]:
    """What decides the scores besides search itself: each query's text and graded files."""
    return {query["id"]: (query["query"], query["relevant"]) for query in run["queries"]}
