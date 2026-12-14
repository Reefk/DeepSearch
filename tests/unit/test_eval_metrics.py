"""The search quality metrics, checked against hand calculations (ROADMAP Phase 2)."""

import math

import numpy as np
import pytest

from deepsearch.eval.metrics import ndcg_at, percentile, recall_at, reciprocal_rank_at

# a.pdf is the answer (2), b.md partly relevant (1), c.txt another answer (2).
RELEVANT = {"a.pdf": 2, "b.md": 1, "c.txt": 2}


# --- Recall@k ---


def test_recall_is_the_share_of_relevant_files_in_the_top_k() -> None:
    ranked = ["x", "a.pdf", "y", "b.md"]
    assert recall_at(2, ranked, RELEVANT) == pytest.approx(1 / 3)
    assert recall_at(4, ranked, RELEVANT) == pytest.approx(2 / 3)
    assert recall_at(10, ranked, RELEVANT) == pytest.approx(2 / 3)  # fewer results than k


def test_recall_with_a_single_relevant_file() -> None:
    assert recall_at(10, ["x", "a.pdf"], {"a.pdf": 2}) == 1.0
    assert recall_at(1, ["x", "a.pdf"], {"a.pdf": 2}) == 0.0


# --- MRR@10 ---


@pytest.mark.parametrize(
    ("ranked", "expected"),
    [
        (["a.pdf", "x"], 1.0),
        (["x", "b.md"], 0.5),  # partly relevant counts as relevant
        (["x", "y", "z", "c.txt"], 0.25),
        (["x", "y"], 0.0),
        ([], 0.0),
        ([f"x{n}" for n in range(10)] + ["a.pdf"], 0.0),  # rank 11 is past the cut
    ],
)
def test_reciprocal_rank_is_one_over_the_rank_of_the_first_relevant_file(
    ranked: list[str], expected: float
) -> None:
    assert reciprocal_rank_at(10, ranked, RELEVANT) == pytest.approx(expected)


# --- nDCG@10 ---


def test_ndcg_by_hand() -> None:
    """Gains 2**grade - 1: the answer earns 3, partly relevant 1; rank r divides by log2(r + 1)."""
    ranked = ["b.md", "a.pdf", "x"]
    relevant = {"a.pdf": 2, "b.md": 1}

    dcg = 1 / math.log2(2) + 3 / math.log2(3)  # 1 + 1.8928 = 2.8928
    ideal = 3 / math.log2(2) + 1 / math.log2(3)  # 3 + 0.6309 = 3.6309
    assert ndcg_at(10, ranked, relevant) == pytest.approx(dcg / ideal)
    assert ndcg_at(10, ranked, relevant) == pytest.approx(0.7967, abs=1e-4)


def test_ndcg_is_1_for_the_ideal_order_and_0_without_relevant_results() -> None:
    assert ndcg_at(10, ["a.pdf", "c.txt", "b.md", "x"], RELEVANT) == pytest.approx(1.0)
    assert ndcg_at(10, ["c.txt", "a.pdf", "b.md"], RELEVANT) == pytest.approx(1.0)  # equal grades
    assert ndcg_at(10, ["x", "y"], RELEVANT) == 0.0


def test_ndcg_with_a_single_relevant_file_at_rank_2() -> None:
    assert ndcg_at(10, ["x", "a.pdf"], {"a.pdf": 2}) == pytest.approx(1 / math.log2(3))


def test_ndcg_counts_only_the_top_k_in_both_orders() -> None:
    """The ideal order is cut at k too, so finding the best k is a perfect score."""
    many = {f"f{n}": 2 for n in range(15)}
    assert ndcg_at(10, [f"f{n}" for n in range(10)], many) == pytest.approx(1.0)


def test_a_file_repeated_in_the_results_earns_once() -> None:
    assert ndcg_at(10, ["a.pdf", "a.pdf"], {"a.pdf": 2, "c.txt": 2}) == pytest.approx(
        3 / (3 + 3 / math.log2(3))
    )


def test_tied_results_are_scored_in_the_order_given() -> None:
    """Search breaks ties by path, so the same query always gives the same order and score."""
    relevant = {"a.pdf": 2}
    assert ndcg_at(10, ["a.pdf", "b.md"], relevant) == 1.0
    assert ndcg_at(10, ["b.md", "a.pdf"], relevant) == pytest.approx(1 / math.log2(3))


# --- Queries without an answer, and bad input ---


@pytest.mark.parametrize("metric", [recall_at, reciprocal_rank_at, ndcg_at])
def test_a_query_without_relevant_files_has_no_score(metric: object) -> None:
    assert callable(metric)
    assert metric(10, ["x", "y"], {}) is None


@pytest.mark.parametrize("metric", [recall_at, reciprocal_rank_at, ndcg_at])
def test_k_must_be_at_least_1(metric: object) -> None:
    assert callable(metric)
    with pytest.raises(ValueError, match="k must be at least 1"):
        metric(0, ["a.pdf"], RELEVANT)


# --- Percentiles (latency) ---


def test_percentiles_by_hand() -> None:
    times = [4.0, 1.0, 3.0, 2.0]
    assert percentile(times, 50) == 2.5  # the median of an even count: halfway between 2 and 3
    assert percentile(times, 95) == pytest.approx(3.85)  # 95% of the way from the 1st to the 4th
    assert percentile(times, 0) == 1.0
    assert percentile(times, 100) == 4.0
    assert percentile([7.0], 95) == 7.0


def test_percentiles_match_numpy() -> None:
    times = np.random.default_rng(0).exponential(20, 101).tolist()
    for q in (50, 90, 95, 99):
        assert percentile(times, q) == pytest.approx(float(np.percentile(times, q)))


def test_percentile_needs_values_and_a_valid_q() -> None:
    with pytest.raises(ValueError, match="no values"):
        percentile([], 50)
    with pytest.raises(ValueError, match="between 0 and 100"):
        percentile([1.0], 101)


def test_ndcg_at_20_counts_a_file_that_ndcg_at_10_misses() -> None:
    """Kol-Zchut publishes NDCG@20: an answer at rank 15 counts there, not in the top 10."""
    ranked = [f"other-{n}" for n in range(14)] + ["answer", "other-14"]
    relevant = {"answer": 2}

    assert ndcg_at(10, ranked, relevant) == 0.0
    assert ndcg_at(20, ranked, relevant) == pytest.approx(1 / math.log2(16))
