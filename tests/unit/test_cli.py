"""In-process tests of the CLI surface."""

import dataclasses
import os
import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

from deepsearch import __version__
from deepsearch.cli import app as cli_app
from deepsearch.cli.app import app
from deepsearch.core.config import ModelSettings, Settings
from deepsearch.models.onnx import OnnxEmbedder
from deepsearch.models.registry import MODELS, ModelError, ModelSpec
from deepsearch.models.sentence_transformer import SentenceTransformerEmbedder

runner = CliRunner()

# Typer renders help with rich and forces colors on CI (GITHUB_ACTIONS), wrapping parts of
# option names in separate ANSI codes. Assert on the visible text only.
_ANSI_ESCAPE = re.compile(r"\x1b\[[0-9;]*m")


def visible_text(output: str) -> str:
    return _ANSI_ESCAPE.sub("", output)


def test_version_flag_prints_package_version() -> None:
    result = runner.invoke(app, ["--version"])

    assert result.exit_code == 0
    assert result.stdout == f"deepsearch {__version__}\n"


def test_help_mentions_version_option() -> None:
    result = runner.invoke(app, ["--help"])

    assert result.exit_code == 0
    assert "--version" in visible_text(result.stdout)


# --- models download (the real download runs in CI's integration job) ------------------------


@pytest.fixture
def downloads(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[ModelSpec]:
    """Record download requests instead of downloading; no config file, no DEEPSEARCH_ env."""
    monkeypatch.chdir(tmp_path)
    for name in list(os.environ):
        if name.upper().startswith("DEEPSEARCH_"):
            monkeypatch.delenv(name)
    requested: list[ModelSpec] = []
    monkeypatch.setattr(cli_app, "download_model", requested.append)
    return requested


def test_the_model_is_loaded_with_the_configured_vector_size(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[object] = []
    monkeypatch.setattr(
        SentenceTransformerEmbedder, "load", lambda spec, **options: asked.append(options)
    )

    cli_app._load_embedder(Settings(models=ModelSettings(dims=256)))  # pyright: ignore[reportPrivateUsage]
    cli_app._load_embedder(Settings())  # pyright: ignore[reportPrivateUsage]

    assert asked == [
        {"dims": 256, "device": "auto", "threads": None},
        {"dims": None, "device": "auto", "threads": None},
    ]


def test_the_onnx_backend_loads_the_configured_onnx_file(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[object] = []
    monkeypatch.setattr(OnnxEmbedder, "load", lambda spec, **options: asked.append(options))
    models = ModelSettings(backend="onnx", onnx_file="onnx/model.onnx", threads=6)

    cli_app._load_embedder(Settings(models=models))  # pyright: ignore[reportPrivateUsage]

    assert asked == [{"onnx_file": "onnx/model.onnx", "dims": None, "threads": 6}]


def test_models_download_fetches_the_onnx_file_for_the_onnx_backend(
    downloads: list[ModelSpec], monkeypatch: pytest.MonkeyPatch
) -> None:
    onnx_downloads: list[tuple[str, str]] = []
    monkeypatch.setattr(
        cli_app, "download_onnx_model", lambda spec, file: onnx_downloads.append((spec.name, file))
    )
    monkeypatch.setenv("DEEPSEARCH_MODELS__BACKEND", "onnx")

    result = runner.invoke(app, ["models", "download"])

    assert result.exit_code == 0, result.output
    assert downloads == []  # not the PyTorch files
    assert onnx_downloads == [("Snowflake/snowflake-arctic-embed-l-v2.0", "onnx/model_int8.onnx")]


def test_models_download_fetches_the_configured_model(downloads: list[ModelSpec]) -> None:
    result = runner.invoke(app, ["models", "download"])

    assert result.exit_code == 0, result.output
    assert [spec.name for spec in downloads] == ["Snowflake/snowflake-arctic-embed-l-v2.0"]
    assert "version ac6544c, license Apache-2.0)" in result.stdout
    assert "Ready: Snowflake/snowflake-arctic-embed-l-v2.0" in result.stdout


def test_models_download_says_when_a_model_is_non_commercial(
    downloads: list[ModelSpec], monkeypatch: pytest.MonkeyPatch
) -> None:
    e5 = MODELS["intfloat/multilingual-e5-small"]
    nc = dataclasses.replace(e5, name="test/nc-model", license="CC-BY-NC-4.0", commercial_use=False)
    monkeypatch.setitem(MODELS, nc.name, nc)

    result = runner.invoke(app, ["models", "download", "test/nc-model"])

    assert result.exit_code == 0, result.output
    assert "license CC-BY-NC-4.0, non-commercial use only" in result.stdout


def test_models_download_reports_a_failed_download(
    downloads: list[ModelSpec], monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(spec: ModelSpec) -> None:
        raise ModelError(f"Could not download {spec.name}: no internet")

    monkeypatch.setattr(cli_app, "download_model", fail)

    result = runner.invoke(app, ["models", "download"])

    assert result.exit_code == 1
    error = "Error: Could not download Snowflake/snowflake-arctic-embed-l-v2.0: no internet"
    assert error in result.stderr
    assert "Ready" not in result.stdout
