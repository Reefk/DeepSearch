"""Compare two evaluation runs (their JSON reports): what changed, and did quality drop?

``compare`` lists every metric overall and per query type, with run A's value, run B's and the
change (B - A). ``drops`` is the quality gate (ROADMAP Phase 2): the gated metrics, nDCG@10 and
Recall@10 overall, may not fall by more than ``max_drop`` (0.02 = 2 points). A run on other
queries can't be compared fairly, so that is refused.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

METRICS = ("ndcg_10", "recall_10", "mrr_10", "recall_5")
GATED = ("ndcg_10", "recall_10")
LABELS = {
    "ndcg_10": "nDCG@10",
    "recall_10": "Recall@10",
    "mrr_10": "MRR@10",
    "recall_5": "Recall@5",
}


class CompareError(ValueError):
    """The two runs can't be compared."""


@dataclass(frozen=True, slots=True)
class Change:
    group: str
    """``all``, or a query type such as ``paraphrase``."""
    metric: str
    a: float | None
    b: float | None

    @property
    def delta(self) -> float | None:
        return None if self.a is None or self.b is None else round(self.b - self.a, 4)


def compare(a: Mapping[str, Any], b: Mapping[str, Any]) -> list[Change]:
    _check_comparable(a, b)
    changes = [
        Change("all", metric, a["overall"][metric], b["overall"][metric]) for metric in METRICS
    ]
    types = sorted(set(a["by_type"]) | set(b["by_type"]))
    for group in types:
        for metric in METRICS:
            changes.append(
                Change(
                    group,
                    metric,
                    a["by_type"].get(group, {}).get(metric),
                    b["by_type"].get(group, {}).get(metric),
                )
            )
    return changes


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
