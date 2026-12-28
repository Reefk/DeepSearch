"""The real default model (multilingual-e5-small), loaded offline from the local cache.

Needs the model downloaded once: ``python -m deepsearch models download``. CI does that in its
integration job (with the Hugging Face cache kept between runs), then runs these tests with
``HF_HUB_OFFLINE=1``, so a test that tried to reach the network would fail.
"""

import dataclasses

import numpy as np
import pytest

from deepsearch.models.embedder import Passage
from deepsearch.models.registry import ModelError, get_model
from deepsearch.models.sentence_transformer import SentenceTransformerEmbedder

E5 = get_model("intfloat/multilingual-e5-small")


@pytest.fixture(scope="module")
def e5() -> SentenceTransformerEmbedder:
    return SentenceTransformerEmbedder.load(E5, device="cpu")


def test_vectors_have_the_registry_size_and_length_1(e5: SentenceTransformerEmbedder) -> None:
    vectors = e5.embed_documents([Passage("The meeting moved to Tuesday."), Passage("Hello")])
    assert vectors.shape == (2, 384)
    assert vectors.dtype == np.float32
    np.testing.assert_allclose(np.linalg.norm(vectors, axis=1), 1, rtol=1e-5)


def test_search_by_meaning_without_shared_words(e5: SentenceTransformerEmbedder) -> None:
    documents = [
        "Repairing an automobile engine, step by step.",
        "A recipe for tomato soup with fresh basil.",
        "Quarterly tax filing deadlines for small businesses.",
    ]
    query = e5.embed_queries(["how do I fix my car"])
    scores = e5.embed_documents([Passage(text) for text in documents]) @ query[0]
    assert int(np.argmax(scores)) == 0, scores


def test_prompts_and_titles_change_the_vector(e5: SentenceTransformerEmbedder) -> None:
    text = "Invoice INV-2024-11 for office chairs"
    as_query = e5.embed_queries([text])[0]
    as_document = e5.embed_documents([Passage(text)])[0]
    with_title = e5.embed_documents([Passage(text, title="invoices (2024)")])[0]
    assert not np.allclose(as_query, as_document, atol=1e-3)
    assert not np.allclose(as_document, with_title, atol=1e-3)


def test_the_same_text_gives_the_same_vector_alone_or_in_a_batch(
    e5: SentenceTransformerEmbedder,
) -> None:
    alone = e5.embed_documents([Passage("short")])
    batch = e5.embed_documents([Passage("short"), Passage("a much longer text " * 20)])
    np.testing.assert_allclose(alone[0], batch[0], atol=1e-5)


def test_tokens_are_counted_in_full_beyond_the_model_limit(e5: SentenceTransformerEmbedder) -> None:
    assert e5.count_tokens("") == 0
    # "<s> the meeting </s>" for the model: the start and end markers are not counted.
    assert e5.count_tokens("the meeting") == 2
    assert e5.count_tokens("word " * 2000) > E5.max_tokens


def test_a_model_that_is_not_downloaded_gives_a_clear_error() -> None:
    missing = dataclasses.replace(E5, revision="0" * 40)  # a version that is not in the cache
    with pytest.raises(ModelError, match=r"is not downloaded.*connected to the internet"):
        SentenceTransformerEmbedder.load(missing, device="cpu")
