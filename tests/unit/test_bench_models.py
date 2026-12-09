"""The model benchmark script's own logic (no real model: the timing runs are by hand)."""

import pytest
from bench_models import full_chunks, markdown

from deepsearch.models.fake import FakeEmbedder

WORDS = [f"word{i}" for i in range(50)]


def test_every_chunk_has_at_least_the_asked_tokens_and_text_wraps_around() -> None:
    embedder = FakeEmbedder(8)  # counts one token per word

    chunks = full_chunks(embedder, WORDS, count=4, tokens=20)

    assert len(chunks) == 4
    assert all(embedder.count_tokens(chunk) == 20 for chunk in chunks)
    assert chunks[0].split()[0] == "word0"
    assert chunks[1].split()[0] == "word20"
    assert chunks[2].split()[0] == "word0"  # only 10 words were left: start again


def test_a_corpus_shorter_than_one_chunk_is_refused() -> None:
    with pytest.raises(ValueError, match="fewer than 400 tokens"):
        full_chunks(FakeEmbedder(8), WORDS, count=1, tokens=400)


def test_the_table_has_a_row_per_model_and_shows_failures() -> None:
    row = {
        "model": "a/model",
        "dims": 768,
        "disk_mb": 1200,
        "load_s": 2.5,
        "memory_mb": 1300,
        "memory_indexing_mb": 1800,
        "chunks_per_s": 6.1,
        "query_p50_ms": 20.0,
        "query_p95_ms": 25.0,
        "ndcg_10": 0.9512,
        "recall_10": 1.0,
    }

    table = markdown("laptop", [row, {"model": "b/model", "error": "a | b"}], 400)

    assert (
        "| a/model | 768 | 1200 | 2.5 | 1300 | 1800 | 6.1 | 20.0 / 25.0 | 0.951 | 1.000 |" in table
    )
    assert "| b/model | failed: a \\| b |" in table
