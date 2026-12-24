"""PyTorch is an optional extra (ADR-025): a default or portable install has no torch, and every
path that needs it says how to get it instead of failing with a bare ImportError."""

import sys
import tomllib
from pathlib import Path

import pytest

from deepsearch.models import sentence_transformer
from deepsearch.models.hebrew_lemmas import DictaLemmatizer
from deepsearch.models.registry import MODELS, ModelError, torch_is_missing
from deepsearch.models.reranker import RERANKERS, TorchReranker

PYPROJECT = Path(__file__).parents[2] / "pyproject.toml"
HINT = "uv sync --extra torch"


def without(monkeypatch: pytest.MonkeyPatch, *names: str) -> None:
    """Make ``import name`` fail as if the library weren't installed: a ``None`` entry in
    ``sys.modules`` raises ModuleNotFoundError, the same error a missing library gives."""
    for name in names:
        monkeypatch.setitem(sys.modules, name, None)


# --- telling "not installed" from "blocked" ---------------------------------------------------


@pytest.mark.parametrize("name", ["torch", "torch._C", "sentence_transformers"])
def test_a_missing_torch_library_is_recognized(name: str) -> None:
    assert torch_is_missing(ModuleNotFoundError(f"No module named {name!r}", name=name))


def test_a_torch_library_that_is_there_but_blocked_is_not_called_missing() -> None:
    """Smart App Control blocking torch's DLL is an ImportError too, with its own message."""
    blocked = ImportError("DLL load failed while importing _C: blocked", name="torch._C")
    assert not torch_is_missing(blocked)


def test_another_missing_library_is_not_blamed_on_torch() -> None:
    assert not torch_is_missing(ModuleNotFoundError("No module named 'numpy'", name="numpy"))


# --- each path that needs torch ---------------------------------------------------------------


def test_the_torch_engine_says_how_to_install_torch(monkeypatch: pytest.MonkeyPatch) -> None:
    without(monkeypatch, "sentence_transformers", "torch")
    monkeypatch.setattr(sentence_transformer, "_hide_unloadable", lambda name: None)
    spec = MODELS["intfloat/multilingual-e5-small"]

    with pytest.raises(ModelError, match=HINT) as raised:
        sentence_transformer._load(spec, device="cpu", local_files_only=True)

    assert "models.backend to onnx" in str(raised.value)


def test_the_torch_reranker_says_how_to_install_torch(monkeypatch: pytest.MonkeyPatch) -> None:
    without(monkeypatch, "torch", "sentence_transformers")
    spec = next(iter(RERANKERS.values()))

    with pytest.raises(ModelError, match=HINT) as raised:
        TorchReranker.load(spec)

    assert spec.name in str(raised.value)


def test_the_hebrew_lemma_model_says_how_to_install_torch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    without(monkeypatch, "torch")

    with pytest.raises(ModelError, match=HINT) as raised:
        DictaLemmatizer(tmp_path)

    assert "hebrew_prefixes to rules" in str(raised.value)


# --- the package metadata -----------------------------------------------------------------------


def test_torch_is_an_extra_and_not_a_default_dependency() -> None:
    project = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]
    names = {_name(requirement) for requirement in project["dependencies"]}
    extra = {_name(requirement) for requirement in project["optional-dependencies"]["torch"]}

    assert not names & {"torch", "sentence-transformers", "transformers"}
    assert extra == {"torch", "sentence-transformers", "transformers"}
    # Used directly by the default ONNX engine, so listed rather than left to the extra.
    assert {"tokenizers", "huggingface-hub", "onnxruntime"} <= names


def _name(requirement: str) -> str:
    for separator in "<>=!~[; ":
        requirement = requirement.split(separator)[0]
    return requirement.lower()
