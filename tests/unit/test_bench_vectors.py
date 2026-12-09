"""The vector index benchmark (scripts/bench_vectors.py) on tiny sizes, so it can't rot unseen.
Timing with every core busy is left out: it starts one process per core."""

import bench_vectors
import numpy as np
import pytest

from deepsearch.store import vectors


def test_exact_search_is_measured_at_every_size() -> None:
    result = bench_vectors.run([1000, 300], kinds=["exact"], hnsw_max=0, queries=10, busy=False)

    rows = result["rows"]
    assert [row["chunks"] for row in rows] == [300, 1000]  # sorted
    assert all(row["recall_at_10"] == 1.0 for row in rows)
    assert all(row["busy_p50_ms"] is None for row in rows)
    assert rows[1]["file_mb"] == pytest.approx((24 + 1000 * 776) / 1e6, abs=0.05)
    assert result["skipped"] == {}
    table = bench_vectors.markdown(result)
    assert "| exact | 1,000 |" in table


def test_hnsw_is_reported_as_skipped_when_usearch_is_blocked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(bench_vectors, "usearch_problem", lambda: "DLL load failed (blocked)")

    result = bench_vectors.run([200], kinds=["hnsw"], hnsw_max=200, queries=5, busy=False)

    assert result["rows"] == []
    assert "DLL load failed" in result["skipped"]["hnsw"]
    assert "hnsw: skipped" in bench_vectors.markdown(result)


def test_the_true_top_10_matches_comparing_with_every_vector() -> None:
    data = bench_vectors.text_like_vectors(250_000, dims=16)  # more than one block
    queries = bench_vectors.text_like_vectors(5, dims=16, seed=9)

    truth = bench_vectors.true_top_10(data, queries)

    rounded = data.astype(np.float16).astype(np.float32)
    expected = np.argsort(-(queries @ rounded.T), axis=1, kind="stable")[:, :10]
    np.testing.assert_array_equal(truth, expected)


def test_the_vectors_are_text_like_and_of_length_1() -> None:
    rows = bench_vectors.text_like_vectors(1000, dims=32)
    np.testing.assert_allclose(np.linalg.norm(rows, axis=1), 1, atol=1e-5)
    assert rows.dtype == np.float32


def test_memory_is_read_from_the_operating_system() -> None:
    assert bench_vectors.memory_bytes() > 10_000_000  # Python and numpy alone take more


def test_usearch_problem_is_the_one_the_indexes_use() -> None:
    assert bench_vectors.usearch_problem is vectors.usearch_problem
