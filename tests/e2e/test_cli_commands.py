"""The CLI commands as real processes, without the model: what a user sees before indexing, that
commands which don't need the model never import torch (~9 s), and output encoding on Windows."""

import re
from pathlib import Path

from cli_process import run_cli

from deepsearch.store import catalog
from deepsearch.store.catalog import FileFacts
from deepsearch.store.db import connect

_TORCH_IMPORTED = re.compile(r"\|\s+torch$", re.MULTILINE)
"""A line of ``python -X importtime`` output for the top-level ``torch`` package."""


def test_stats_never_imports_torch(tmp_path: Path) -> None:
    result = run_cli("stats", cwd=tmp_path, python_flags=["-X", "importtime"])

    assert result.code == 0, result.stderr
    assert "Nothing is indexed yet" in result.stdout
    assert "import time:" in result.stderr  # the flag worked, so the next check means something
    assert not _TORCH_IMPORTED.search(result.stderr)


def test_search_before_indexing_fails_without_loading_the_model(tmp_path: Path) -> None:
    result = run_cli("search", "home insurance", cwd=tmp_path, python_flags=["-X", "importtime"])

    assert result.code == 1
    assert "Error: Nothing is indexed yet" in result.stderr
    assert not _TORCH_IMPORTED.search(result.stderr)
    assert not (tmp_path / "data").exists()


def test_a_name_the_code_page_cannot_encode_is_printed(tmp_path: Path) -> None:
    """Output to a pipe on the owner's Windows uses cp1255, which has no "é"."""
    conn = connect(tmp_path / "data" / "deepsearch.db")
    catalog.write_failure(
        conn, FileFacts(str(tmp_path / "café.docx"), "docx", 1, 1, None), "not a Word file"
    )
    conn.close()

    result = run_cli("stats", cwd=tmp_path, env={"PYTHONIOENCODING": "cp1255"})

    assert result.code == 0, result.stderr
    assert "café.docx  not a Word file" in result.stdout
