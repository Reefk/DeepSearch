"""The vector-size benchmark's own logic (the real runs are by hand, on a built index)."""

import numpy as np
from bench_vector_size import (
    CHUNKS_PER_GB,
    Variant,
    as_binary,
    as_int8,
    markdown,
    measure,
    rank_files,
    variants,
)

from deepsearch.eval.queries import EvalQuery


def test_int8_moves_no_number_by_more_than_half_a_step() -> None:
    vectors = np.random.default_rng(0).normal(size=(20, 64)).astype(np.float32)

    back = as_int8(vectors)

    step = np.abs(vectors).max(axis=1, keepdims=True) / 127
    assert np.all(np.abs(back - vectors) <= step / 2 + 1e-6)


def test_int8_keeps_an_all_zero_vector_at_zero() -> None:
    assert not as_int8(np.zeros((1, 4), dtype=np.float32)).any()


def test_binary_keeps_only_the_sign() -> None:
    vectors = np.array([[0.5, -0.1, 0.0, -3.0]], dtype=np.float32)

    assert as_binary(vectors).tolist() == [[1.0, -1.0, 1.0, -1.0]]


def test_a_file_scores_as_its_best_chunk_and_ties_go_by_path() -> None:
    scores = np.array([0.2, 0.9, 0.5, 0.5, 0.1], dtype=np.float32)
    files = ["a", "b", "c", "a", "d"]

    assert rank_files(scores, files, top=3) == ["b", "a", "c"]


def test_sizes_count_the_scale_of_int8_and_the_bits_of_binary() -> None:
    assert Variant(256, "float16").bytes_per_vector == 512
    assert Variant(256, "int8").bytes_per_vector == 260
    assert Variant(256, "binary").bytes_per_vector == 32
    assert Variant(1, "binary").bytes_per_vector == 1
    assert Variant(256, "int8").mb_per_gb == (260 + 8) * CHUNKS_PER_GB / 1_000_000


def test_every_length_up_to_the_full_one_is_tried_with_each_precision() -> None:
    lengths = [variant.dims for variant in variants(1024, [512, 256, 2048])]

    assert lengths == [1024] * 3 + [512] * 3 + [256] * 3


def test_a_measured_row_scores_the_queries_like_deepsearch_eval() -> None:
    chunks = np.eye(3, dtype=np.float32)  # chunk i points along axis i
    files = ["x.txt", "y.txt", "z.txt"]
    queries = np.array([[0, 1, 0], [0.6, 0.8, 0]], dtype=np.float32)
    graded = [
        EvalQuery("en-001", "q1", "en", "keyword", "claude", {"y.txt": 2}),
        EvalQuery("en-002", "q2", "en", "keyword", "claude", {"x.txt": 2}),
    ]

    row = measure(chunks, files, queries, graded, Variant(3, "float16"))

    assert row.recall_10 == 1.0  # both answers are in a top 10 of three files
    assert row.mrr_10 == 0.75  # first at rank 1, second at rank 2 (behind y.txt)
    assert "| 3 | float16 |" in markdown("t", "m", 3, 2, [row])
