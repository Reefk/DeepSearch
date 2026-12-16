"""Where a "no answer" threshold could go (eval/no_answer.py), on hand-computed examples."""

import pytest

from deepsearch.eval.no_answer import Cut, agreement, best_cut
from deepsearch.eval.runner import QueryResult


def query(
    query_id: str, ndcg: float | None, meaning: float | None, agree: bool | None = None
) -> QueryResult:
    """``ndcg`` None means a ``no_answer`` query."""
    return QueryResult(
        id=query_id,
        query="q",
        lang="en",
        type="no_answer" if ndcg is None else "keyword",
        author="claude",
        relevant={} if ndcg is None else {"x": 2},
        found=[],
        top_score=1.0,
        recall_5=None if ndcg is None else ndcg,
        recall_10=None if ndcg is None else ndcg,
        mrr_10=None if ndcg is None else ndcg,
        ndcg_10=ndcg,
        latency_ms=1.0,
        top_meaning=meaning,
        agree=agree,
    )


QUERIES = [
    query("en-001", 1.0, 0.8),
    query("en-002", 0.5, 0.6),
    query("en-003", 1.0, 0.7),
    query("en-004", None, 0.3),
    query("en-005", None, 0.5),
    query("en-006", None, None),  # meaning search found nothing: hidden by any threshold
]


def meaning(q: QueryResult) -> float | None:
    return q.top_meaning


def test_the_highest_threshold_within_budget_wins() -> None:
    # Midpoints 0.3, 0.4, 0.55, 0.65, 0.75: at 0.65 en-002 (nDCG 0.5) would be hidden, costing
    # 0.5 / 3 answerable = 0.167 > 0.01, so 0.55 is the last one in budget.
    assert best_cut(QUERIES, meaning) == Cut(
        threshold=0.55, hidden=3, precision=1.0, recall=1.0, ndcg_lost=0.0
    )


def test_a_bigger_budget_allows_hiding_an_answer() -> None:
    cut = best_cut(QUERIES, meaning, budget=0.2)
    assert cut == Cut(threshold=0.65, hidden=4, precision=0.75, recall=1.0, ndcg_lost=0.1667)


def test_the_lowest_threshold_still_hides_a_missing_signal() -> None:
    tight = [*QUERIES[:3], query("en-004", None, 0.9), query("en-006", None, None)]
    # en-004 scores above every answer: only the query without a signal can be caught.
    assert best_cut(tight, meaning) == Cut(
        threshold=0.6, hidden=1, precision=1.0, recall=0.5, ndcg_lost=0.0
    )


@pytest.mark.parametrize(
    "queries",
    [
        QUERIES[:3],  # no query without an answer
        QUERIES[3:],  # no query with one
        [query("en-001", 1.0, None), query("en-004", None, None)],  # no signal at all
    ],
)
def test_nothing_to_measure_gives_none(queries: list[QueryResult]) -> None:
    assert best_cut(queries, meaning) is None


def test_agreement_is_split_by_answer() -> None:
    queries = [
        query("en-001", 1.0, 0.8, agree=True),
        query("en-002", 0.5, 0.6, agree=False),
        query("en-003", 1.0, 0.7),  # unknown: not counted
        query("en-004", None, 0.3, agree=False),
    ]
    assert agreement(queries) == (0.5, 0.0)
    assert agreement(queries[:3]) == (0.5, None)
