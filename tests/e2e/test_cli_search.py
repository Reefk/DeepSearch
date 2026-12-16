"""The ROADMAP's end-to-end check: ``deepsearch index`` on the test corpus, then ``deepsearch
search`` finds the right file in the top 3, each a separate process with the real model.

Needs the model in the local cache (``deepsearch models download``), so it has the ``model``
marker: CI runs it in the job that has the model, with ``HF_HUB_OFFLINE=1`` so nothing is
downloaded. Takes ~1 minute (the model loads once per command).
"""

import re
from pathlib import Path

import pytest
from cli_process import TEST_MODEL, Finished, run_cli

pytestmark = pytest.mark.model

CORPUS = Path(__file__).parents[1] / "fixtures" / "corpus" / "en"
OFFLINE = {"HF_HUB_OFFLINE": "1", **TEST_MODEL}


@pytest.fixture(scope="module")
def workdir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("cli")


@pytest.fixture(scope="module")
def indexed(workdir: Path) -> Finished:
    return run_cli("index", str(CORPUS), cwd=workdir, env=OFFLINE)


def test_index_embeds_the_whole_corpus(indexed: Finished) -> None:
    assert indexed.code == 0, indexed.stderr
    assert "100 files found." in indexed.stdout
    assert re.search(r"100  embedded \(\d+ chunks\)", indexed.stdout), indexed.stdout


@pytest.mark.parametrize(
    ("query", "answer"),
    [
        ("home insurance", "home-insurance-policy.pdf"),
        # Found thanks to meaning: a paraphrase that shares few words with the file.
        (
            "is the high-speed rail ticket for tourists valid on the fastest trains",
            "japan-rail-pass-notes.md",
        ),
        # Found thanks to keyword search (Phase 3): the code is only in the file's text, and
        # meaning search alone leaves the file out of the top 3 (measured on e5-small, 2026-12-12).
        ("OPS-2291", "meeting-notes-q3-planning.txt"),
    ],
)
def test_search_finds_the_file_in_the_top_3(
    indexed: Finished, workdir: Path, query: str, answer: str
) -> None:
    """Queries from the evaluation set (eval/queries/fixture-en.jsonl)."""
    result = run_cli("search", query, "--top", "3", cwd=workdir, env=OFFLINE)

    assert result.code == 0, result.stderr
    names = re.findall(r"^ ?\d+\. (.+?)  ", result.stdout, re.MULTILINE)
    assert len(names) == 3, result.stdout
    assert answer in names, result.stdout


def test_stats_after_indexing(indexed: Finished, workdir: Path) -> None:
    result = run_cli("stats", cwd=workdir, env=TEST_MODEL)

    assert result.code == 0, result.stderr
    assert "100 indexed · 0 waiting · 0 with no text · 0 failed" in result.stdout
    assert (
        "intfloat/multilingual-e5-small (version 614241f, vectors of size 384, "
        "run by ONNX Runtime (onnx/model.onnx))" in result.stdout
    )


def test_a_search_nothing_answers_says_no_results_found(indexed: Finished, workdir: Path) -> None:
    """ADR-024 with the CI model's cut-off: no file is about pianos, and "piano" and "tune" are in
    none of them. The closest matches are still listed below the message."""
    result = run_cli("search", "how to tune a piano", "--top", "3", cwd=workdir, env=OFFLINE)

    assert result.code == 0, result.stderr
    assert "No results found" in result.stdout
    assert len(re.findall(r"^ ?\d+\. ", result.stdout, re.MULTILINE)) == 3, result.stdout

    answered = run_cli("search", "home insurance", "--top", "3", cwd=workdir, env=OFFLINE)
    assert "No results found" not in answered.stdout
