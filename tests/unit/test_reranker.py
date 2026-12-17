"""The reranker registry, the FakeReranker and the ONNX reranker's plumbing (no model download:
a stand-in session and tokenizer)."""

import dataclasses
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from deepsearch.models import reranker
from deepsearch.models.registry import ModelError
from deepsearch.models.reranker import (
    RERANKERS,
    CachingReranker,
    FakeReranker,
    OnnxReranker,
    Reranker,
    RerankerSpec,
    get_reranker,
    load_reranker,
)

THIRD_PARTY = Path(__file__).parents[2] / "THIRD_PARTY.md"
MINILM = "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"
BGE = "BAAI/bge-reranker-v2-m3"


# --- registry ---------------------------------------------------------------------------------


@pytest.mark.parametrize("spec", RERANKERS.values(), ids=lambda spec: spec.name)
def test_every_reranker_is_pinned_and_on_record(spec: RerankerSpec) -> None:
    assert re.fullmatch(r"[0-9a-f]{40}", spec.revision)  # a full commit, not "main"
    assert spec.license.strip() and spec.params_millions > 0
    if spec.onnx_file is not None:
        assert re.fullmatch(r"onnx/[\w.-]+\.onnx", spec.onnx_file)
    # CLAUDE.md §7: every model's source, version and license is in THIRD_PARTY.md.
    record = THIRD_PARTY.read_text(encoding="utf-8")
    assert f"[{spec.name}]" in record and spec.revision in record


def test_a_short_or_unpinned_revision_is_refused() -> None:
    with pytest.raises(ValueError, match="pin a full commit"):
        dataclasses.replace(get_reranker(MINILM), revision="main")
    with pytest.raises(ValueError, match="too small"):
        dataclasses.replace(get_reranker(MINILM), max_tokens=8)


def test_an_unknown_reranker_names_the_known_ones() -> None:
    with pytest.raises(ModelError, match="Known rerankers: ") as raised:
        get_reranker("no/such-reranker")
    assert all(name in str(raised.value) for name in RERANKERS)


def test_the_quality_yardstick_has_no_onnx_file() -> None:
    """bge-reranker-v2-m3 runs with PyTorch: the best score to expect, not an app candidate."""
    assert get_reranker(BGE).onnx_file is None


# --- FakeReranker -----------------------------------------------------------------------------


def test_the_fake_fits_the_interface_and_scores_shared_words() -> None:
    fake: Reranker = FakeReranker()
    scores = fake.score("Tomato Soup", ["tomato soup recipe", "a tomato", "budget", ""])
    assert scores == [1.0, 0.5, 0.0, 0.0]


def test_the_fake_records_its_calls_and_handles_an_empty_query() -> None:
    fake = FakeReranker()
    assert fake.score("  ", ["a", "b"]) == [0.0, 0.0]
    assert fake.score("שלום", ["שלום עולם"]) == [1.0]  # Hebrew words count
    assert fake.calls == [("  ", 2), ("שלום", 1)]


# --- OnnxReranker, with stand-ins ---------------------------------------------------------------


class Node:
    def __init__(self, name: str) -> None:
        self.name = name


class StandInSession:
    """Returns one logit per pair: the pair's number of real tokens, as ``(n, 1)`` or ``(n,)``."""

    def __init__(self, inputs: Sequence[str], *, flat: bool = False) -> None:
        self._inputs = [Node(name) for name in inputs]
        self._flat = flat
        self.feeds: list[dict[str, Any]] = []

    def get_inputs(self) -> list[Node]:
        return self._inputs

    def get_outputs(self) -> list[Node]:
        return [Node("logits")]

    def run(self, names: list[str], feed: dict[str, Any]) -> list[Any]:
        assert names == ["logits"]
        self.feeds.append(feed)
        logits = feed["attention_mask"].sum(axis=1).astype(np.float32)
        return [logits if self._flat else logits[:, None]]


class StandInTokenizer:
    """One token per word; remembers how it was asked to cut."""

    def __init__(self) -> None:
        self.options: list[dict[str, Any]] = []

    def __call__(self, queries: list[str], passages: list[str], **options: Any) -> Any:
        self.options.append(options)
        rows = [len(q.split()) + len(p.split()) for q, p in zip(queries, passages, strict=True)]
        width = max(rows)
        mask = np.array([[1] * n + [0] * (width - n) for n in rows], dtype=np.int32)
        return {"input_ids": mask * 7, "attention_mask": mask, "token_type_ids": mask * 0}


def onnx_reranker(
    inputs: Sequence[str] = ("input_ids", "attention_mask"), *, flat: bool = False, batch: int = 2
) -> tuple[OnnxReranker, StandInSession, StandInTokenizer]:
    session, tokenizer = StandInSession(inputs, flat=flat), StandInTokenizer()
    model = OnnxReranker(get_reranker(MINILM), session, tokenizer, batch_size=batch)
    return model, session, tokenizer


@pytest.mark.parametrize("flat", [False, True])
def test_onnx_scores_come_back_in_order_across_batches(flat: bool) -> None:
    model, session, _ = onnx_reranker(flat=flat)
    passages = ["one", "one two three", "one two", "x y z w", "q"]

    scores = model.score("query", passages)

    assert scores == [2.0, 4.0, 3.0, 5.0, 2.0]  # the query's word + the passage's words
    assert len(session.feeds) == 3  # batches of 2
    assert all(feed["input_ids"].dtype == np.int64 for feed in session.feeds)
    assert "token_type_ids" not in session.feeds[0]  # the file doesn't ask for them


def test_onnx_cuts_the_passage_never_the_query() -> None:
    model, _, tokenizer = onnx_reranker()
    model.score("q", ["p"])
    assert tokenizer.options[0]["truncation"] == "only_second"
    assert tokenizer.options[0]["max_length"] == get_reranker(MINILM).max_tokens


def test_onnx_feeds_token_types_when_the_file_asks_for_them() -> None:
    model, session, _ = onnx_reranker(("input_ids", "attention_mask", "token_type_ids"))
    model.score("q", ["p"])
    assert session.feeds[0]["token_type_ids"].dtype == np.int64


def test_onnx_with_nothing_to_score_runs_nothing() -> None:
    model, session, _ = onnx_reranker()
    assert model.score("q", []) == []
    assert session.feeds == []


def test_an_onnx_file_without_token_inputs_or_a_bad_batch_is_refused() -> None:
    with pytest.raises(ModelError, match="not token ids"):
        onnx_reranker(("pixel_values",))
    with pytest.raises(ValueError, match="batch_size"):
        onnx_reranker(batch=0)


def test_loading_picks_onnx_when_the_model_has_a_file(monkeypatch: pytest.MonkeyPatch) -> None:
    chosen: list[str] = []

    def onnx_load(spec: RerankerSpec, **_: Any) -> str:
        chosen.append(f"onnx {spec.name}")
        return "onnx"

    def torch_load(spec: RerankerSpec, **_: Any) -> str:
        chosen.append(f"torch {spec.name}")
        return "torch"

    monkeypatch.setattr(reranker.OnnxReranker, "load", onnx_load)
    monkeypatch.setattr(reranker.TorchReranker, "load", torch_load)

    load_reranker(MINILM)
    load_reranker(MINILM, backend="torch")
    load_reranker(BGE)  # no ONNX file: PyTorch

    assert chosen == [f"onnx {MINILM}", f"torch {MINILM}", f"torch {BGE}"]


def test_loading_can_cut_pairs_shorter_but_never_longer(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[int] = []

    def torch_load(spec: RerankerSpec, **_: Any) -> None:
        seen.append(spec.max_tokens)

    monkeypatch.setattr(reranker.TorchReranker, "load", torch_load)

    load_reranker(BGE, max_tokens=128)
    assert seen == [128]
    with pytest.raises(ModelError, match="16-512 tokens, not 1024"):
        load_reranker(BGE, max_tokens=1024)


def test_onnx_load_without_a_file_is_refused() -> None:
    with pytest.raises(ModelError, match="no ONNX file"):
        OnnxReranker.load(get_reranker(BGE))


def test_a_shorter_limit_shares_the_loaded_model() -> None:
    model, session, tokenizer = onnx_reranker()

    short = model.with_max_tokens(128)
    short.score("q", ["p"])

    assert short.spec.max_tokens == 128 and model.spec.max_tokens == 512
    assert tokenizer.options[-1]["max_length"] == 128
    assert len(session.feeds) == 1  # the same session ran it
    with pytest.raises(ValueError, match="16-512"):
        model.with_max_tokens(1024)  # never beyond the model's own limit


# --- CachingReranker --------------------------------------------------------------------------


def test_the_cache_scores_each_pair_once() -> None:
    inner = FakeReranker()
    cached = CachingReranker(inner)

    first = cached.score("tomato soup", ["tomato soup", "budget", "tomato soup"])
    again = cached.score("tomato soup", ["budget", "a tomato"])

    assert first == [1.0, 0.0, 1.0] and again == [0.0, 0.5]
    assert inner.calls == [
        ("tomato soup", 2),
        ("tomato soup", 1),
    ]  # repeats and known pairs skipped
    assert cached.spec is inner.spec and cached.size == 3


def test_the_cache_keeps_queries_apart_and_forgets_the_oldest() -> None:
    inner = FakeReranker()
    cached = CachingReranker(inner, max_entries=2)

    cached.score("soup", ["soup"])
    cached.score("budget", ["soup", "budget"])  # 3 pairs: the oldest ("soup", "soup") goes
    assert cached.size == 2
    assert cached.score("soup", ["soup"]) == [1.0]
    assert inner.calls[-1] == ("soup", 1)  # scored again
    with pytest.raises(ValueError, match="max_entries"):
        CachingReranker(inner, max_entries=0)


def test_a_batch_larger_than_the_cache_is_still_scored() -> None:
    cached = CachingReranker(FakeReranker(), max_entries=1)
    assert cached.score("a", ["a", "b", "a b"]) == [1.0, 0.0, 1.0]
