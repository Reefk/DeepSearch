"""``deepsearch purge`` on a real small index (fake model): what goes, what always stays, and when
it refuses. Models are looked for in a made-up Hugging Face cache, never the real one."""

from pathlib import Path

import pytest
from huggingface_hub import constants
from typer.testing import CliRunner

from deepsearch.cli import app as cli_app
from deepsearch.cli.app import app
from deepsearch.core import crash_log, paths
from deepsearch.core.config import load_settings
from deepsearch.ingest.pipeline import index_folders
from deepsearch.models.fake import FakeEmbedder
from deepsearch.store.db import connect
from deepsearch.store.run_lock import run_lock

runner = CliRunner()
OURS = "models--intfloat--multilingual-e5-small"
"""A model DeepSearch knows (models/registry.py)."""
THEIRS = "models--someone--another-model"
"""Another program's model in the same shared cache."""


@pytest.fixture
def cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    cache = tmp_path / "hf-cache"
    for name in (OURS, THEIRS):
        (cache / name / "blobs").mkdir(parents=True)
        (cache / name / "blobs" / "weights").write_bytes(b"0" * 1000)
    monkeypatch.setattr(constants, "HF_HUB_CACHE", str(cache))
    return cache


@pytest.fixture
def docs(tmp_path: Path) -> Path:
    docs = tmp_path / "מסמכים"  # the user's own files, which purge never touches
    docs.mkdir()
    (docs / "soup.md").write_text("# Tomato soup\n\nSimmer with basil.", encoding="utf-8")
    return docs


@pytest.fixture
def home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, docs: Path, cache: Path) -> Path:
    """An index of ``docs``, a crash log, a config.yaml and a desktop icon file."""
    monkeypatch.chdir(tmp_path)
    home = paths.app_dir()
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.yaml").write_text("search:\n  mode: hybrid\n", encoding="utf-8")
    (home / "DeepSearch.ico").write_bytes(b"icon")
    (home / crash_log.CRASH_LOG_NAME).write_text("an entry\n", encoding="utf-8")
    settings = load_settings()
    conn = connect(settings.storage.db_path)
    try:
        index_folders([docs], conn=conn, embedder=FakeEmbedder(64), settings=settings)
    finally:
        conn.close()
    return home


def test_purge_deletes_the_index_and_crash_log_and_keeps_the_rest(
    home: Path, docs: Path, cache: Path
) -> None:
    storage = load_settings().storage

    result = runner.invoke(app, ["purge", "--yes"])

    assert result.exit_code == 0, result.output
    assert "Deleted." in result.output
    assert not storage.db_path.exists() and not storage.vectors_path.exists()
    assert not (home / crash_log.CRASH_LOG_NAME).exists()
    assert (home / "config.yaml").exists() and (home / "DeepSearch.ico").exists()
    assert (docs / "soup.md").read_text(encoding="utf-8").startswith("# Tomato soup")
    assert (cache / OURS).exists()  # models only with --models


def test_purge_lists_what_it_deletes_and_asks_first(home: Path) -> None:
    db_path = load_settings().storage.db_path

    result = runner.invoke(app, ["purge"], input="n\n")

    assert result.exit_code == 0, result.output
    flat = " ".join(result.output.split())
    assert str(db_path) in flat and "MB" in flat
    assert "Delete these?" in result.output
    assert "Nothing was deleted." in result.output
    assert db_path.exists()


def test_with_models_only_deepsearchs_models_leave_the_shared_cache(
    home: Path, cache: Path
) -> None:
    result = runner.invoke(app, ["purge", "--models", "--yes"])

    assert result.exit_code == 0, result.output
    assert "intfloat/multilingual-e5-small" in result.output
    assert not (cache / OURS).exists()
    assert (cache / THEIRS / "blobs" / "weights").exists()  # another program's model stays


def test_the_photo_translation_and_scan_models_go_too(home: Path, cache: Path) -> None:
    others = [
        "models--onnx-community--siglip2-large-patch16-256-ONNX",
        "models--OpenVoiceOS-Model-Exports--opus-mt-tc-big-he-en-onnx",
        "models--Rivok--paddleocr-hebrew",
    ]
    for name in others:
        (cache / name / "blobs").mkdir(parents=True)

    result = runner.invoke(app, ["purge", "--models", "--yes"])

    assert result.exit_code == 0, result.output
    assert not any((cache / name).exists() for name in others)
    assert (cache / THEIRS).exists()


def test_purge_refuses_while_the_app_runs(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli_app, "find_service", lambda db_path: object())

    result = runner.invoke(app, ["purge", "--yes"])

    assert result.exit_code == 1
    assert "DeepSearch is running" in " ".join(result.output.split())
    assert load_settings().storage.db_path.exists()


def test_purge_refuses_during_an_indexing_run(home: Path) -> None:
    db_path = load_settings().storage.db_path

    with run_lock(db_path):
        result = runner.invoke(app, ["purge", "--yes"])

    assert result.exit_code == 1
    assert "indexing run" in result.output
    assert db_path.exists()


def test_with_nothing_made_there_is_nothing_to_delete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cache: Path
) -> None:
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(app, ["purge", "--yes"])

    assert result.exit_code == 0, result.output
    assert "Nothing to delete" in result.output
