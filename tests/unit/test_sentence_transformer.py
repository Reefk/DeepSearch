"""SentenceTransformerEmbedder with a stand-in model: prompts, sizes, normalization, token counts.

The real model is tested in tests/integration/test_e5_model.py.
"""

import subprocess
import sys
from typing import Any

import numpy as np
import pytest

from deepsearch.models.embedder import Embedder, Passage, shorten
from deepsearch.models.registry import ModelError, ModelSpec
from deepsearch.models.sentence_transformer import SentenceTransformerEmbedder

SPEC = ModelSpec(
    name="test/model",
    revision="a" * 40,
    dims=8,
    max_tokens=512,
    query_template="query: {text}",
    document_template="passage: {text}",
    titled_document_template="passage: {title}\n\n{text}",
    license="MIT",
    commercial_use=True,
    matryoshka_dims=(4,),
)


class StandInTokenizer:
    def __init__(self) -> None:
        self.options: list[dict[str, Any]] = []

    def __call__(self, text: str, **options: Any) -> dict[str, list[int]]:
        self.options.append(options)
        return {"input_ids": list(range(len(text.split())))}  # one token per word


class StandInModel:
    """Records what it is asked to encode; returns float64 vectors that are not normalized."""

    def __init__(self, dims: int = 8) -> None:
        self.dims = dims
        self.tokenizer = StandInTokenizer()
        self.calls: list[tuple[list[str], dict[str, Any]]] = []

    def get_embedding_dimension(self) -> int | None:
        return self.dims

    def encode(self, inputs: list[str], **options: Any) -> Any:
        self.calls.append((list(inputs), options))
        return np.array([[len(text) + i for i in range(self.dims)] for text in inputs], dtype=float)


def make(dims: int | None = None, batch_size: int = 32) -> tuple[SentenceTransformerEmbedder, Any]:
    model = StandInModel()
    return SentenceTransformerEmbedder(SPEC, model, dims=dims, batch_size=batch_size), model


def test_it_is_an_embedder() -> None:
    embedder: Embedder = make()[0]
    assert embedder.spec is SPEC
    assert embedder.dims == 8


def test_queries_get_the_query_prompt() -> None:
    embedder, model = make()
    embedder.embed_queries(["red apples", "pears"])
    assert model.calls[0][0] == ["query: red apples", "query: pears"]


def test_documents_get_the_document_prompt_and_their_title() -> None:
    embedder, model = make()
    embedder.embed_documents([Passage("Body text."), Passage("First chunk.", title="report (Q3)")])
    assert model.calls[0][0] == ["passage: Body text.", "passage: report (Q3)\n\nFirst chunk."]


def test_the_library_does_not_normalize_shows_no_progress_and_gets_the_batch_size() -> None:
    embedder, model = make(batch_size=7)
    embedder.embed_queries(["a"])
    options = model.calls[0][1]
    assert options["normalize_embeddings"] is False  # we normalize after any Matryoshka cut
    assert options["show_progress_bar"] is False
    assert options["convert_to_numpy"] is True
    assert options["batch_size"] == 7


def test_vectors_are_float32_with_length_1() -> None:
    embedder, _ = make()
    vectors = embedder.embed_documents([Passage("one"), Passage("two words")])
    assert vectors.dtype == np.float32
    assert vectors.shape == (2, 8)
    np.testing.assert_allclose(np.linalg.norm(vectors, axis=1), 1, rtol=1e-6)


def test_a_matryoshka_size_cuts_the_vector_and_normalizes_again() -> None:
    full, _ = make()
    short, _ = make(dims=4)
    texts = ["short text", "a somewhat longer text"]
    expected = shorten(full.embed_queries(texts), 4)
    vectors = short.embed_queries(texts)
    assert vectors.shape == (2, 4)
    np.testing.assert_allclose(vectors, expected, rtol=1e-6)


def test_a_size_the_model_was_not_trained_for_is_refused() -> None:
    with pytest.raises(ModelError, match="size 8, 4, not 5"):
        make(dims=5)


def test_a_model_that_makes_other_sizes_than_the_registry_says_is_refused() -> None:
    with pytest.raises(ModelError, match="makes vectors of size 16, but the registry says 8"):
        SentenceTransformerEmbedder(SPEC, StandInModel(dims=16))


def test_batch_size_must_be_positive() -> None:
    with pytest.raises(ValueError, match="batch_size"):
        make(batch_size=0)


def test_nothing_to_embed_gives_an_empty_array_without_calling_the_model() -> None:
    embedder, model = make(dims=4)
    assert embedder.embed_queries([]).shape == (0, 4)
    assert embedder.embed_documents([]).dtype == np.float32
    assert model.calls == []


def test_tokens_are_counted_without_special_tokens_or_warnings() -> None:
    embedder, model = make()
    assert embedder.count_tokens("three short words") == 3
    assert model.tokenizer.options == [{"add_special_tokens": False, "verbose": False}]


def test_importing_the_module_does_not_import_torch() -> None:
    """torch takes seconds to import: only loading a model may pay for it."""
    code = (
        "import sys, deepsearch.models.sentence_transformer, deepsearch.cli.app\n"
        "heavy = ('torch', 'sentence_transformers', 'transformers')\n"
        "loaded = [name for name in heavy if name in sys.modules]\n"
        "assert not loaded, loaded\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr
