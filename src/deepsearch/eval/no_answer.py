"""Where a "no answer" threshold could go, measured on the evaluation queries (Phase 7).

A threshold hides every result of a query whose signal is below it, and the app says "No results
found". For each signal (:mod:`deepsearch.search.trust`) this finds the **highest** threshold that
costs the answerable queries at most :data:`NDCG_BUDGET` of nDCG@10 (an answerable query that gets
hidden scores 0), and reports how well that threshold finds the ``no_answer`` queries:

* **precision**: of the queries it hides, the share that really have no answer;
* **recall**: of the queries with no answer, the share it hides.

A query where the signal is missing (that search found nothing) is hidden by any threshold.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from itertools import pairwise

from deepsearch.eval.runner import QueryResult

NDCG_BUDGET = 0.01
"""The most nDCG@10 a threshold may cost the answerable queries (ROADMAP Phase 7 acceptance)."""

SIGNALS: dict[str, Callable[[QueryResult], float | None]] = {
    "fused top score": lambda q: q.top_score,
    "top meaning (cosine)": lambda q: q.top_meaning,
    "top words (BM25)": lambda q: q.top_words,
    "meaning gap": lambda q: q.gap_meaning,
    "word coverage": lambda q: q.coverage,
}
"""The numeric signals, by the name a report shows. The fused score is there to compare: it is
relative per query, so it shouldn't separate the two groups well."""


@dataclass(frozen=True, slots=True)
class Cut:
    """One threshold on one signal, and what it would do."""

    threshold: float
    hidden: int
    """Queries hidden: their signal is below the threshold (or missing)."""
    precision: float | None
    """None when it hides nothing."""
    recall: float
    ndcg_lost: float
    """nDCG@10 the answerable queries lose on average."""


def best_cut(
    queries: Sequence[QueryResult],
    signal: Callable[[QueryResult], float | None],
    *,
    budget: float = NDCG_BUDGET,
) -> Cut | None:
    """The highest threshold on ``signal`` that loses at most ``budget`` nDCG@10; None without
    both answerable and ``no_answer`` queries, or when no query has the signal."""
    answerable = [q for q in queries if q.ndcg_10 is not None]
    unanswerable = [q for q in queries if q.ndcg_10 is None]
    values = sorted({value for q in queries if (value := signal(q)) is not None})
    if not answerable or not unanswerable or not values:
        return None
    # Hiding "below t" only changes between two neighbouring values: try the midpoints, from the
    # lowest up; nDCG lost only grows with the threshold, so stop at the first over budget.
    candidates = [values[0]] + [(a + b) / 2 for a, b in pairwise(values)]
    best = None
    for threshold in candidates:
        cut = _cut(answerable, unanswerable, signal, threshold)
        if cut.ndcg_lost > budget:
            break
        best = cut
    return best


def _cut(
    answerable: Sequence[QueryResult],
    unanswerable: Sequence[QueryResult],
    signal: Callable[[QueryResult], float | None],
    threshold: float,
) -> Cut:
    def hidden(q: QueryResult) -> bool:
        value = signal(q)
        return value is None or value < threshold

    hidden_answerable = [q for q in answerable if hidden(q)]
    caught = sum(1 for q in unanswerable if hidden(q))
    total_hidden = len(hidden_answerable) + caught
    lost = sum(q.ndcg_10 or 0.0 for q in hidden_answerable) / len(answerable)
    return Cut(
        threshold=round(threshold, 4),
        hidden=total_hidden,
        precision=round(caught / total_hidden, 4) if total_hidden else None,
        recall=round(caught / len(unanswerable), 4),
        ndcg_lost=round(lost, 4),
    )


def rule_scores(queries: Sequence[QueryResult]) -> tuple[int, float | None, float] | None:
    """What the run's rule did (``QueryResult.hidden``): queries hidden, precision and recall;
    None when the run had no rule or no query without an answer."""
    judged = [q for q in queries if q.hidden is not None]
    unanswerable = [q for q in judged if q.ndcg_10 is None]
    if not judged or not unanswerable:
        return None
    hidden = [q for q in judged if q.hidden]
    caught = sum(1 for q in hidden if q.ndcg_10 is None)
    precision = round(caught / len(hidden), 4) if hidden else None
    return len(hidden), precision, round(caught / len(unanswerable), 4)


def agreement(queries: Sequence[QueryResult]) -> tuple[float | None, float | None]:
    """How often meaning and keyword search put the same file first: among queries with an
    answer, and among queries without (None where no query of the group has the signal)."""

    def share(group: Sequence[QueryResult]) -> float | None:
        known = [q.agree for q in group if q.agree is not None]
        return round(sum(known) / len(known), 4) if known else None

    return (
        share([q for q in queries if q.ndcg_10 is not None]),
        share([q for q in queries if q.ndcg_10 is None]),
    )
