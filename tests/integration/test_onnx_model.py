"""The ONNX engine with a real model: the CI model (multilingual-e5-small) from its own ONNX file
(32-bit), against the same model on PyTorch.

Both engines run the same network with the same numbers, so their vectors must match almost
exactly; that proves the ONNX engine's own steps (tokens, padding, token types, mean pooling,
prompts) are right. Speed and int8 quality are measured on the evaluation sets, not here.

Needs both downloaded once: ``DEEPSEARCH_MODELS__EMBEDDER=intfloat/multilingual-e5-small python
-m deepsearch models download`` (the ONNX file, the default engine), and the same with
``DEEPSEARCH_MODELS__BACKEND=torch`` (CI does both in its integration job).
"""

import numpy as np
import pytest

from deepsearch.models.embedder import Passage
from deepsearch.models.onnx import OnnxEmbedder, load_token_counter
from deepsearch.models.registry import get_model
from deepsearch.models.sentence_transformer import SentenceTransformerEmbedder

E5 = get_model("intfloat/multilingual-e5-small")
TEXTS = [
    "The meeting moved to Tuesday.",
    "Invoice INV-2024-11 for office chairs",
    "מתכון לעוגת שוקולד ללא גלוטן",  # Hebrew: a gluten-free chocolate cake recipe
    "a dog running in a field " * 40,  # long, so the batch has padding
    "short",
]


@pytest.fixture(scope="module")
def onnx_e5() -> OnnxEmbedder:
    return OnnxEmbedder.load(E5, onnx_file="onnx/model.onnx")


@pytest.fixture(scope="module")
def torch_e5() -> SentenceTransformerEmbedder:
    return SentenceTransformerEmbedder.load(E5, device="cpu")


def test_documents_match_pytorch(
    onnx_e5: OnnxEmbedder, torch_e5: SentenceTransformerEmbedder
) -> None:
    passages = [Passage(text) for text in TEXTS] + [Passage("notes", title="work (2024)")]
    from_onnx = onnx_e5.embed_documents(passages)
    from_torch = torch_e5.embed_documents(passages)

    assert from_onnx.shape == (len(passages), 384)
    assert from_onnx.dtype == np.float32
    assert (from_onnx * from_torch).sum(axis=1).min() > 0.999  # cosine; 1 = the same direction


def test_queries_match_pytorch(
    onnx_e5: OnnxEmbedder, torch_e5: SentenceTransformerEmbedder
) -> None:
    queries = ["how do I fix my car", "עוגה בלי גלוטן"]
    cosine = (onnx_e5.embed_queries(queries) * torch_e5.embed_queries(queries)).sum(axis=1)
    assert cosine.min() > 0.999


def test_tokens_are_counted_as_pytorch_counts_them(
    onnx_e5: OnnxEmbedder, torch_e5: SentenceTransformerEmbedder
) -> None:
    for text in [*TEXTS, "word " * 1000]:  # beyond the model's 512-token limit too
        assert onnx_e5.count_tokens(text) == torch_e5.count_tokens(text)


def test_search_by_meaning_without_shared_words(onnx_e5: OnnxEmbedder) -> None:
    documents = [
        "Repairing an automobile engine, step by step.",
        "A recipe for tomato soup with fresh basil.",
        "Quarterly tax filing deadlines for small businesses.",
    ]
    query = onnx_e5.embed_queries(["how do I fix my car"])
    scores = onnx_e5.embed_documents([Passage(text) for text in documents]) @ query[0]
    assert int(np.argmax(scores)) == 0, scores


def test_the_tokenizer_alone_counts_as_the_loaded_model(onnx_e5: OnnxEmbedder) -> None:
    """The indexing worker cuts chunks with the tokenizer before the network loads (ADR-023):
    the chunks must come out the same as with the whole model."""
    count = load_token_counter(E5, "onnx/model.onnx")

    for text in [*TEXTS, "word " * 1000]:
        assert count(text) == onnx_e5.count_tokens(text)
