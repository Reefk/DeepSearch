"""LazyEmbedder (models/lazy.py): the ruler at once, the network at the first vector."""

import pytest

from deepsearch.models.embedder import Embedder, Passage
from deepsearch.models.fake import FakeEmbedder
from deepsearch.models.lazy import LazyEmbedder
from deepsearch.models.registry import ModelError

DIMS = 64


def lazy(loads: list[int], dims: int = DIMS) -> LazyEmbedder:
    model = FakeEmbedder(DIMS)

    def load() -> Embedder:
        loads.append(1)
        return model

    return LazyEmbedder(model.spec, dims, model.count_tokens, load)


def test_counting_tokens_loads_nothing() -> None:
    loads: list[int] = []
    embedder = lazy(loads)

    assert embedder.count_tokens("one two three") == FakeEmbedder(DIMS).count_tokens(
        "one two three"
    )
    assert embedder.dims == DIMS
    assert not embedder.loaded
    assert loads == []


def test_the_first_vector_loads_the_model_once() -> None:
    loads: list[int] = []
    embedder = lazy(loads)

    first = embedder.embed_documents([Passage("soup")])
    embedder.embed_queries(["soup"])

    assert embedder.loaded
    assert loads == [1]
    assert (first == FakeEmbedder(DIMS).embed_documents([Passage("soup")])).all()


def test_a_model_with_other_vectors_is_refused() -> None:
    loads: list[int] = []
    model = FakeEmbedder(32)
    embedder = LazyEmbedder(model.spec, model.dims, model.count_tokens, lambda: FakeEmbedder(16))

    with pytest.raises(ModelError, match="size 16"):
        embedder.embed_queries(["soup"])
    assert loads == []
