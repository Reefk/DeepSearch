"""OnnxEmbedder with a stand-in network and tokenizer: prompts, batches, order, pooling, sizes.

No download and no onnxruntime here. The real engine is checked against the PyTorch one in
tests/integration/test_onnx_model.py.
"""

import dataclasses
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import huggingface_hub
import numpy as np
import pytest

from deepsearch.models import onnx
from deepsearch.models.embedder import Embedder, Passage
from deepsearch.models.onnx import OnnxEmbedder, Pooling, pool
from deepsearch.models.registry import ModelError, ModelSpec
from deepsearch.models.sentence_transformer import SentenceTransformerEmbedder

DIMS = 8
SPEC = ModelSpec(
    name="test/model",
    revision="a" * 40,
    dims=DIMS,
    max_tokens=16,
    query_template="query: {text}",
    document_template="{text}",
    titled_document_template="{title}\n\n{text}",
    license="MIT",
    commercial_use=True,
    matryoshka_dims=(4,),
)
START, END, PAD = 1, 2, 9


class StandInTokenizer:
    """One token per word (its length + 10), between a start and an end marker."""

    pad_token_id = PAD

    def __init__(self) -> None:
        self.calls: list[tuple[Any, dict[str, Any]]] = []

    def __call__(self, text: Any, **options: Any) -> dict[str, Any]:
        self.calls.append((text, options))
        if isinstance(text, str):  # count_tokens: no markers
            return {"input_ids": [len(word) + 10 for word in text.split()]}
        rows = [[START, *(len(word) + 10 for word in t.split()), END] for t in text]
        if options.get("truncation"):
            rows = [row[: options["max_length"]] for row in rows]
        return {"input_ids": rows}


class StandInSession:
    """Each token's vector depends on the token and on its text (the sum of the text's real
    tokens), so the first token's vector still tells texts apart, like a real network."""

    def __init__(
        self, inputs: tuple[str, ...] = ("input_ids", "attention_mask"), width: int = DIMS
    ) -> None:
        self.inputs = inputs
        self.width = width
        self.feeds: list[dict[str, Any]] = []

    def get_inputs(self) -> list[Any]:
        return [SimpleNamespace(name=name) for name in self.inputs]

    def get_outputs(self) -> list[Any]:
        return [
            SimpleNamespace(name="token_embeddings", shape=["batch", "tokens", self.width]),
            SimpleNamespace(name="sentence_embedding", shape=["batch", self.width]),
        ]

    def run(self, output_names: list[str], input_feed: dict[str, Any]) -> list[Any]:
        assert output_names == ["token_embeddings"]
        self.feeds.append(input_feed)
        ids, mask = input_feed["input_ids"], input_feed["attention_mask"]
        per_text = (ids * mask).sum(axis=1)[:, None, None]
        tokens = ids[:, :, None] + np.arange(self.width)[None, None, :]
        return [(per_text + tokens).astype(np.float64)]


def make(
    *, pooling: Pooling = "cls", dims: int | None = None, batch_size: int = 32, **session: Any
) -> tuple[OnnxEmbedder, StandInSession, StandInTokenizer]:
    network, tokenizer = StandInSession(**session), StandInTokenizer()
    embedder = OnnxEmbedder(
        SPEC, network, tokenizer, pooling=pooling, dims=dims, batch_size=batch_size
    )
    return embedder, network, tokenizer


TEXTS = ["a", "three short words", "two words", "one very long text with many words in it"]


def test_it_is_an_embedder() -> None:
    embedder: Embedder = make()[0]
    assert embedder.spec is SPEC
    assert embedder.dims == DIMS


def test_queries_get_the_query_prompt_and_documents_their_title() -> None:
    embedder, _, tokenizer = make()
    embedder.embed_queries(["red apples"])
    embedder.embed_documents([Passage("text", title="notes (work)")])
    assert tokenizer.calls[0][0] == ["query: red apples"]
    assert tokenizer.calls[1][0] == ["notes (work)\n\ntext"]


def test_texts_are_cut_at_the_model_limit() -> None:
    embedder, _, tokenizer = make()
    embedder.embed_documents([Passage("word " * 40)])
    assert tokenizer.calls[0][1] == {"truncation": True, "max_length": 16}


def test_vectors_come_back_in_the_order_of_the_texts() -> None:
    embedder = make(batch_size=2)[0]
    together = embedder.embed_documents([Passage(text) for text in TEXTS])
    alone = np.vstack([embedder.embed_documents([Passage(text)]) for text in TEXTS])
    np.testing.assert_allclose(together, alone, rtol=1e-6)
    assert len({tuple(row) for row in together.round(6)}) == len(TEXTS)  # all different


def test_batches_hold_texts_of_similar_length_padded_to_the_longest() -> None:
    embedder, network, _ = make(batch_size=2)
    embedder.embed_documents([Passage(text) for text in TEXTS])

    assert [feed["input_ids"].shape for feed in network.feeds] == [(2, 11), (2, 4)]
    short = network.feeds[1]  # "two words" and "a": 4 and 3 tokens
    assert short["input_ids"].tolist() == [[START, 13, 15, END], [START, 11, END, PAD]]
    assert short["attention_mask"].tolist() == [[1, 1, 1, 1], [1, 1, 1, 0]]
    assert short["input_ids"].dtype == np.int64


def test_token_types_are_sent_only_to_a_network_that_takes_them() -> None:
    embedder, network, _ = make()
    embedder.embed_queries(["x"])
    assert "token_type_ids" not in network.feeds[0]

    embedder, network, _ = make(inputs=("input_ids", "attention_mask", "token_type_ids"))
    embedder.embed_queries(["x y"])
    assert network.feeds[0]["token_type_ids"].tolist() == [[0, 0, 0, 0, 0]]


def test_vectors_are_float32_of_length_1() -> None:
    vectors = make()[0].embed_documents([Passage(text) for text in TEXTS])
    assert vectors.dtype == np.float32
    np.testing.assert_allclose(np.linalg.norm(vectors, axis=1), 1, rtol=1e-6)


def test_a_matryoshka_size_keeps_the_start_of_the_vector() -> None:
    full = make()[0].embed_queries(["red apples"])
    short = make(dims=4)[0].embed_queries(["red apples"])
    expected = full[:, :4] / np.linalg.norm(full[:, :4])
    np.testing.assert_allclose(short, expected, rtol=1e-6)


def test_a_size_the_model_was_not_trained_for_is_refused() -> None:
    with pytest.raises(ModelError, match="not 5"):
        make(dims=5)


def test_nothing_to_embed_gives_an_empty_array() -> None:
    vectors = make(dims=4)[0].embed_documents([])
    assert vectors.shape == (0, 4)
    assert vectors.dtype == np.float32


def test_tokens_are_counted_without_markers() -> None:
    embedder, _, tokenizer = make()
    assert embedder.count_tokens("one two three") == 3
    assert tokenizer.calls[0][1] == {"add_special_tokens": False, "verbose": False}


def test_cls_pooling_takes_the_first_token() -> None:
    per_token = np.arange(2 * 3 * 2, dtype=np.float32).reshape(2, 3, 2)
    mask = np.array([[1, 1, 1], [1, 0, 0]], dtype=np.int64)
    np.testing.assert_array_equal(pool(per_token, mask, "cls"), per_token[:, 0, :])


def test_mean_pooling_leaves_out_the_padding() -> None:
    per_token = np.array([[[1, 2], [3, 4], [100, 100]]], dtype=np.float32)
    mask = np.array([[1, 1, 0]], dtype=np.int64)
    np.testing.assert_allclose(pool(per_token, mask, "mean"), [[2, 3]])


@pytest.mark.parametrize(
    ("session", "message"),
    [
        ({"width": 6}, "makes vectors of size 6"),
        ({"inputs": ("input",)}, "not token ids"),
    ],
)
def test_a_network_that_does_not_fit_the_registry_is_refused(
    session: dict[str, Any], message: str
) -> None:
    with pytest.raises(ModelError, match=message):
        make(**session)


def test_a_network_without_one_vector_per_token_is_refused() -> None:
    network = StandInSession()
    network.get_outputs = lambda: [SimpleNamespace(name="sentence_embedding", shape=["b", DIMS])]
    with pytest.raises(ModelError, match="one vector per token"):
        OnnxEmbedder(SPEC, network, StandInTokenizer(), pooling="cls")


@pytest.mark.parametrize(
    ("settings", "expected"),
    [
        ({"pooling_mode_cls_token": True, "pooling_mode_mean_tokens": False}, "cls"),
        ({"pooling_mode_cls_token": False, "pooling_mode_mean_tokens": True}, "mean"),
    ],
)
def test_the_pooling_comes_from_the_model_files(
    tmp_path: Path, settings: dict[str, bool], expected: str
) -> None:
    path = tmp_path / "config.json"
    path.write_text(json.dumps(settings), encoding="utf-8")
    assert onnx._pooling(SPEC, path) == expected  # pyright: ignore[reportPrivateUsage]


def test_other_poolings_and_missing_settings_are_refused(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"pooling_mode_max_tokens": True}), encoding="utf-8")
    with pytest.raises(ModelError, match="only first-token"):
        onnx._pooling(SPEC, path)  # pyright: ignore[reportPrivateUsage]
    with pytest.raises(ModelError, match="pooling settings"):
        onnx._pooling(SPEC, tmp_path / "missing.json")  # pyright: ignore[reportPrivateUsage]


def test_a_model_that_is_not_downloaded_says_how_to_get_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def not_in_cache(*args: Any, **kwargs: Any) -> str:
        assert kwargs["local_files_only"] is True  # never the network while indexing
        raise huggingface_hub.errors.LocalEntryNotFoundError("not in the cache")

    monkeypatch.setattr(huggingface_hub, "snapshot_download", not_in_cache)
    with pytest.raises(ModelError, match=r"is not downloaded.*connected to the internet"):
        OnnxEmbedder.load(SPEC, onnx_file="onnx/model_int8.onnx")


def test_a_cached_folder_without_the_onnx_file_is_not_downloaded(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(huggingface_hub, "snapshot_download", lambda *a, **k: str(tmp_path))
    with pytest.raises(ModelError, match=r"onnx/model_int8\.onnx\) is not downloaded"):
        OnnxEmbedder.load(SPEC, onnx_file="onnx/model_int8.onnx")


def test_an_onnx_only_model_is_refused_by_the_pytorch_engine() -> None:
    onnx_only = dataclasses.replace(SPEC, onnx_file="onnx/model_int8.onnx", onnx_only=True)
    with pytest.raises(ModelError, match="runs only with ONNX Runtime"):
        SentenceTransformerEmbedder.load(onnx_only)


def test_idle_threads_sleep_instead_of_spinning(monkeypatch: pytest.MonkeyPatch) -> None:
    # Spinning made searches 3-6x slower on CPUs with fast and slow cores.
    import onnxruntime as ort

    made: list[Any] = []
    monkeypatch.setattr(
        ort, "InferenceSession", lambda path, options, providers: made.append(options)
    )

    onnx.make_session(SPEC, Path("model.onnx"), threads=None)
    onnx.make_session(SPEC, Path("model.onnx"), threads=6)

    assert [o.get_session_config_entry("session.intra_op.allow_spinning") for o in made] == [
        "0",
        "0",
    ]
    assert [o.intra_op_num_threads for o in made] == [0, 6]


# --- an ONNX file that gives the finished vector (ModelSpec.onnx_pooled, Phase 9) ----------------


class FinishedVectorSession(StandInSession):
    """A network whose ``sentence_embedding`` output is already pooled (and passed through a
    layer after pooling): each text's vector is its token-id sum, then 1, 2, 3..."""

    def run(self, output_names: list[str], input_feed: dict[str, Any]) -> list[Any]:
        assert output_names == ["sentence_embedding"]
        self.feeds.append(input_feed)
        ids, mask = input_feed["input_ids"], input_feed["attention_mask"]
        per_text = (ids * mask).sum(axis=1)[:, None]
        return [(per_text + np.arange(1, self.width + 1)[None, :]).astype(np.float64)]


POOLED = dataclasses.replace(SPEC, onnx_pooled=True)


def test_a_finished_vector_is_used_as_it_is_not_pooled_again() -> None:
    embedder = OnnxEmbedder(POOLED, FinishedVectorSession(), StandInTokenizer(), pooling="mean")

    vector = embedder.embed_queries(["a"])[0]

    tokens = START + (len("query:") + 10) + (len("a") + 10) + END
    expected = tokens + np.arange(1, DIMS + 1, dtype=np.float32)
    assert vector == pytest.approx(expected / np.linalg.norm(expected), rel=1e-5)


def test_a_model_said_to_give_finished_vectors_needs_that_output() -> None:
    network = StandInSession()
    network.get_outputs = lambda: [SimpleNamespace(name="token_embeddings", shape=["b", "t", DIMS])]
    with pytest.raises(ModelError, match="sentence_embedding"):
        OnnxEmbedder(POOLED, network, StandInTokenizer(), pooling="mean")
