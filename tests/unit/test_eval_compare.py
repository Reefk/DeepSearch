"""Comparing two evaluation runs, and the quality gate."""

from typing import Any

import pytest

from deepsearch.eval.compare import CompareError, compare, drops, latency

QUERIES = [{"id": "en-001", "query": "q", "relevant": {"a.txt": 2}}]


def run(
    ndcg: float | None = 0.8,
    recall: float | None = 0.9,
    *,
    by_type: dict[str, dict[str, float | None]] | None = None,
    queries: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """The parts of a JSON report that comparing reads."""
    overall = {
        "ndcg_10": ndcg,
        "recall_10": recall,
        "mrr_10": 0.7,
        "recall_5": 0.6,
        "latency_p50_ms": 18.0,
        "latency_p95_ms": 25.0,
    }
    return {
        "name": "run",
        "overall": overall,
        "by_type": by_type if by_type is not None else {"keyword": dict(overall)},
        "queries": queries if queries is not None else QUERIES,
    }


def test_every_metric_is_listed_overall_then_per_type() -> None:
    a = run(by_type={"keyword": {"ndcg_10": 0.5}, "paraphrase": {"ndcg_10": 0.4}})
    b = run(0.85, by_type={"keyword": {"ndcg_10": 0.6}, "identifier": {"ndcg_10": 0.9}})

    changes = compare(a, b)

    first = changes[0]
    assert (first.group, first.metric, first.a, first.b, first.delta) == (
        "all",
        "ndcg_10",
        0.8,
        0.85,
        0.05,
    )
    assert [c.group for c in changes[4::4]] == ["identifier", "keyword", "paraphrase"]
    keyword = next(c for c in changes if c.group == "keyword" and c.metric == "ndcg_10")
    assert keyword.delta == pytest.approx(0.1)
    only_in_b = next(c for c in changes if c.group == "identifier" and c.metric == "ndcg_10")
    assert (only_in_b.a, only_in_b.delta) == (None, None)  # nothing to compare with


@pytest.mark.parametrize(
    ("ndcg_b", "recall_b", "failed"),
    [
        (0.8, 0.9, []),
        (0.78, 0.88, []),  # exactly 2 points down: allowed
        (0.779, 0.9, ["ndcg_10"]),
        (0.8, 0.85, ["recall_10"]),
        (0.5, 0.5, ["ndcg_10", "recall_10"]),
        (0.95, 0.99, []),  # better is never a failure
        (None, 0.9, []),  # nothing scored: nothing to gate
    ],
)
def test_the_gate_fails_only_when_ndcg_or_recall_falls_by_more_than_max_drop(
    ndcg_b: float | None, recall_b: float | None, failed: list[str]
) -> None:
    fallen = drops(compare(run(), run(ndcg_b, recall_b)), max_drop=0.02)
    assert [change.metric for change in fallen] == failed


def test_other_metrics_and_query_types_are_not_gated() -> None:
    a = run(by_type={"keyword": {"ndcg_10": 0.9}})
    b = run(by_type={"keyword": {"ndcg_10": 0.1}})
    b["overall"]["mrr_10"] = 0.1
    assert drops(compare(a, b), max_drop=0.02) == []


def test_max_drop_cant_be_negative() -> None:
    with pytest.raises(ValueError, match="can't be negative"):
        drops([], max_drop=-0.1)


@pytest.mark.parametrize(
    "queries",
    [
        [{"id": "en-002", "query": "q", "relevant": {"a.txt": 2}}],
        [{"id": "en-001", "query": "another query", "relevant": {"a.txt": 2}}],
        [{"id": "en-001", "query": "q", "relevant": {"a.txt": 1, "b.txt": 2}}],
        [*QUERIES, {"id": "en-002", "query": "q2", "relevant": {"b.txt": 2}}],
    ],
    ids=["other id", "other text", "other grades", "more queries"],
)
def test_runs_of_other_queries_or_grades_are_refused(queries: list[dict[str, Any]]) -> None:
    with pytest.raises(CompareError, match="different queries or grades"):
        compare(run(), run(queries=queries))


def test_a_file_that_isnt_a_report_is_refused() -> None:
    with pytest.raises(CompareError, match="run B is not an evaluation report"):
        compare(run(), {"something": "else"})


def test_latency_is_read_from_the_overall_summary() -> None:
    assert latency(run()) == (18.0, 25.0)
