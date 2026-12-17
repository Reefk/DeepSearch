"""Comparing two evaluation runs, and the quality gate."""

from typing import Any

import pytest

from deepsearch.eval.compare import METRICS, CompareError, compare, drops, latency, paired_bootstrap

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
    per_group = len(METRICS)
    assert [c.group for c in changes[per_group::per_group]] == [
        "identifier",
        "keyword",
        "paraphrase",
    ]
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
    b["overall"]["recall_50"] = 0.1  # the reranker's pool (Phase 8): reported, not gated
    a["overall"]["recall_50"] = 0.9
    assert drops(compare(a, b), max_drop=0.02) == []


def test_recall_at_50_is_compared_with_a_range() -> None:
    a = scored_run(A_SCORES)
    b = scored_run(A_SCORES)
    for qa, qb in zip(a["queries"], b["queries"], strict=True):
        qa["recall_50"], qb["recall_50"] = 0.5, 1.0
    a["overall"]["recall_50"], b["overall"]["recall_50"] = 0.5, 1.0

    pool = next(c for c in compare(a, b) if c.group == "all" and c.metric == "recall_50")

    assert pool.delta == 0.5
    assert pool.interval is not None and pool.interval.low == pool.interval.high == 0.5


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


# --- the paired bootstrap: is a change real? ---


def scored_run(ndcgs: list[float], types: list[str] | None = None) -> dict[str, Any]:
    """A report whose questions have the given nDCG@10 (the other metrics left out)."""
    types = types or ["paraphrase"] * len(ndcgs)
    queries = [
        {
            "id": f"en-{n:03d}",
            "query": f"q{n}",
            "relevant": {"a.txt": 2},
            "type": kind,
            "ndcg_10": v,
        }
        for n, (v, kind) in enumerate(zip(ndcgs, types, strict=True), start=1)
    ]
    mean = round(sum(ndcgs) / len(ndcgs), 4)
    return {**run(mean), "queries": queries}


def overall_ndcg(changes: list[Any]) -> Any:
    return next(c for c in changes if c.group == "all" and c.metric == "ndcg_10")


A_SCORES = [round(0.2 + 0.6 * ((n * 37) % 100) / 100, 4) for n in range(200)]  # spread, fixed


def test_a_real_gain_on_every_question_gives_a_range_away_from_zero() -> None:
    better = [v + 0.1 for v in A_SCORES]

    change = overall_ndcg(compare(scored_run(A_SCORES), scored_run(better)))

    assert change.interval is not None
    assert change.interval.questions == 200
    assert change.interval.low > 0
    assert change.interval.low <= 0.1 <= change.interval.high
    assert not change.interval.includes_zero


def test_ups_and_downs_that_cancel_out_give_a_range_around_zero() -> None:
    mixed = [v + (0.2 if n % 2 else -0.2) for n, v in enumerate(A_SCORES)]

    change = overall_ndcg(compare(scored_run(A_SCORES), scored_run(mixed)))

    assert change.interval is not None
    assert change.interval.includes_zero
    assert change.interval.low < 0 < change.interval.high


def test_the_same_seed_gives_the_same_range_and_a_type_uses_only_its_questions() -> None:
    types = ["keyword"] * 50 + ["paraphrase"] * 150
    a, b = scored_run(A_SCORES, types), scored_run([v + 0.05 for v in A_SCORES], types)

    first, second = compare(a, b, seed=7), compare(a, b, seed=7)

    assert [c.interval for c in first] == [c.interval for c in second]
    keyword = next(c for c in first if c.group == "keyword" and c.metric == "ndcg_10")
    assert keyword.interval is not None and keyword.interval.questions == 50


def test_no_change_gives_a_zero_range() -> None:
    change = overall_ndcg(compare(scored_run(A_SCORES), scored_run(A_SCORES)))
    assert change.interval is not None
    assert (change.interval.low, change.interval.high) == (0.0, 0.0)


def test_a_metric_missing_from_an_older_report_has_no_range() -> None:
    """Reports before nDCG@20 existed have no ndcg_20: shown as missing, not an error."""
    changes = compare(scored_run(A_SCORES), scored_run(A_SCORES))
    ndcg_20 = next(c for c in changes if c.group == "all" and c.metric == "ndcg_20")
    assert (ndcg_20.a, ndcg_20.b, ndcg_20.interval) == (None, None, None)


def test_the_bootstrap_needs_two_questions() -> None:
    assert paired_bootstrap([]) is None
    assert paired_bootstrap([0.3]) is None
    interval = paired_bootstrap([0.1, 0.3], resamples=1000)
    assert interval is not None and 0.1 <= interval.low <= interval.high <= 0.3
