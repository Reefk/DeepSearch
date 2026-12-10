"""SentenceTransformerEmbedder with a stand-in model: prompts, sizes, normalization, token counts.

The real model is tested in tests/integration/test_e5_model.py.
"""

import dataclasses
import importlib
import importlib.util
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any, ClassVar

import numpy as np
import pytest

from deepsearch.models import sentence_transformer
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


def test_the_models_default_size_is_used_unless_another_is_asked_for() -> None:
    """arctic stores 512 of its 1024 numbers by default (ADR-011 amendment)."""
    spec = dataclasses.replace(SPEC, default_dims=4)

    assert SentenceTransformerEmbedder(spec, StandInModel()).dims == 4
    assert SentenceTransformerEmbedder(spec, StandInModel(), dims=8).dims == 8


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


# ---------------------------------------------------------------- loading, without the libraries


@pytest.fixture
def library_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A folder on the import path for made-up libraries; they leave ``sys.modules`` afterwards."""
    monkeypatch.syspath_prepend(str(tmp_path))
    yield tmp_path
    for name in [name for name in sys.modules if name.startswith("deepsearch_test_")]:
        del sys.modules[name]


def make_library(folder: Path, name: str, code: str) -> None:
    (folder / name).mkdir()
    (folder / name / "__init__.py").write_text(code, encoding="utf-8")
    importlib.invalidate_caches()


def test_a_library_that_is_blocked_is_treated_as_not_installed(library_folder: Path) -> None:
    """Smart App Control blocked kernels' compiled part on the dev machine (2026-12-07)."""
    name = "deepsearch_test_blocked"
    make_library(
        library_folder, name, 'raise ImportError("An Application Control policy has blocked it")'
    )

    sentence_transformer._hide_unloadable(name)

    assert importlib.util.find_spec(name) is None  # how transformers checks for a library
    with pytest.raises(ImportError):
        importlib.import_module(name)


def test_a_library_that_loads_is_left_alone(library_folder: Path) -> None:
    name = "deepsearch_test_fine"
    make_library(library_folder, name, "VALUE = 1")

    sentence_transformer._hide_unloadable(name)
    sentence_transformer._hide_unloadable(name)  # already imported: nothing to check again

    assert sys.modules[name].VALUE == 1


class FakeSentenceTransformer:
    """Stands in for sentence_transformers.SentenceTransformer and records how it was made."""

    made: ClassVar[list[dict[str, Any]]] = []

    def __init__(self, name: str, **options: Any) -> None:
        self.made.append({"name": name, **options})
        self.default_prompt_name: str | None = "query"


class BlockedSentenceTransformer:
    def __init__(self, name: str, **options: Any) -> None:
        raise ImportError("DLL load failed while importing _rust: blocked")


def fake_libraries(monkeypatch: pytest.MonkeyPatch, model_class: type) -> None:
    """Fake sentence_transformers and transformers modules, so no test here imports torch."""
    library = ModuleType("sentence_transformers")
    if model_class is not type(None):
        vars(library).update(SentenceTransformer=model_class)
    progress_bars = SimpleNamespace(
        is_progress_bar_enabled=lambda: True,
        disable_progress_bar=lambda: None,
        enable_progress_bar=lambda: None,
    )
    utils = ModuleType("transformers.utils")
    vars(utils).update(logging=progress_bars)
    monkeypatch.setitem(sys.modules, "sentence_transformers", library)
    monkeypatch.setitem(sys.modules, "transformers", ModuleType("transformers"))
    monkeypatch.setitem(sys.modules, "transformers.utils", utils)
    monkeypatch.setattr(sentence_transformer, "_hide_unloadable", lambda name: None)
    FakeSentenceTransformer.made.clear()


def test_hub_kernels_are_turned_off_and_our_prompts_are_used(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """transformers 5.x turns kernels on by default; they could fetch code from the Hub."""
    fake_libraries(monkeypatch, FakeSentenceTransformer)

    model = sentence_transformer._load(SPEC, device="cpu", local_files_only=True)

    [made] = FakeSentenceTransformer.made
    assert made["model_kwargs"]["use_kernels"] is False
    assert made["local_files_only"] is True
    assert model.default_prompt_name is None  # type: ignore[attr-defined]
    assert made["trust_remote_code"] is False  # a model's own code runs only when allowed


def test_a_model_allowed_to_run_its_own_code_gets_it(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_libraries(monkeypatch, FakeSentenceTransformer)
    spec = dataclasses.replace(SPEC, trust_remote_code=True)

    sentence_transformer._load(spec, device="cpu", local_files_only=True)

    assert FakeSentenceTransformer.made[0]["trust_remote_code"] is True


@pytest.mark.parametrize(
    ("device", "dtype"), [("cpu", "float32"), ("auto", "float32"), ("cuda", "auto")]
)
def test_on_the_cpu_weights_are_loaded_in_32_bit(
    monkeypatch: pytest.MonkeyPatch, device: sentence_transformer.Device, dtype: str
) -> None:
    """16-bit weights run many times slower on a laptop CPU; a GPU keeps the stored precision."""
    fake_libraries(monkeypatch, FakeSentenceTransformer)

    sentence_transformer._load(SPEC, device=device, local_files_only=True)

    assert FakeSentenceTransformer.made[0]["model_kwargs"]["dtype"] == dtype


@pytest.mark.parametrize("model_class", [type(None), BlockedSentenceTransformer])
def test_a_library_that_cant_be_loaded_gives_a_clear_error(
    monkeypatch: pytest.MonkeyPatch, model_class: type
) -> None:
    """Blocked while importing (no SentenceTransformer at all) or while loading the model."""
    fake_libraries(monkeypatch, model_class)

    with pytest.raises(ModelError, match=r"libraries can't be loaded.*Smart App Control"):
        sentence_transformer._load(SPEC, device="cpu", local_files_only=True)
