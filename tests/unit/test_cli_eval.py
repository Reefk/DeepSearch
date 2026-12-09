"""``deepsearch eval``, run in-process with the fake model (no torch, no download)."""

import json
import os
import re
from pathlib import Path

import pytest
from typer.testing import CliRunner, Result

from deepsearch.cli import app as cli_app
from deepsearch.cli.app import app
from deepsearch.core.config import Settings
from deepsearch.models.embedder import Embedder
from deepsearch.models.fake import FakeEmbedder

runner = CliRunner()
_ANSI_ESCAPE = re.compile(r"\x1b\[[0-9;]*m")
QUERY = {
    "id": "en-001",
    "query": "tomato basil",
    "lang": "en",
    "type": "keyword",
    "author": "owner",
    "relevant": {"home/tomato_soup.md": 2},
}


def run(*args: str) -> Result:
    return runner.invoke(app, ["eval", *args])


def visible(text: str) -> str:
    return _ANSI_ESCAPE.sub("", text)


@pytest.fixture
def workdir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An empty folder with a corpus and a queries file, and the fake model."""
    monkeypatch.chdir(tmp_path)
    for name in list(os.environ):
        if name.upper().startswith("DEEPSEARCH_"):
            monkeypatch.delenv(name)

    def fake(settings: Settings) -> Embedder:
        return FakeEmbedder(128)

    monkeypatch.setattr(cli_app, "_load_embedder", fake)
    corpus = tmp_path / "מסמכים"
    (corpus / "home").mkdir(parents=True)
    (corpus / "home" / "tomato_soup.md").write_text("Tomato soup with basil.", encoding="utf-8")
    (corpus / "notes.txt").write_text("The budget review moved to Thursday.", encoding="utf-8")
    write_queries(tmp_path / "eval" / "queries" / "q.jsonl", QUERY)
    return tmp_path


def write_queries(path: Path, *queries: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(query, ensure_ascii=False) for query in queries]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_eval_writes_reports_and_keeps_its_index_next_to_the_queries(workdir: Path) -> None:
    result = run("--queries", "eval/queries/q.jsonl", "--corpus", "מסמכים")

    assert result.exit_code == 0, visible(result.output)
    output = visible(result.output)
    assert "default: 1 queries (1 scored) on 2 files, fake-embedder" in output
    assert "nDCG@10 1.000" in output
    reports = sorted(path.name for path in (workdir / "eval" / "reports").iterdir())
    assert [name[11:] for name in reports] == ["default.json", "default.md"]  # after the date
    assert (workdir / "eval" / "cache" / "default" / "index.db").is_file()
    assert not (workdir / "data").exists()  # never the user's own index


def test_a_private_queries_file_keeps_its_reports_private(workdir: Path) -> None:
    write_queries(workdir / "eval" / "private" / "queries" / "mine.jsonl", QUERY)

    result = run("--queries", "eval/private/queries/mine.jsonl", "--corpus", "מסמכים")

    assert result.exit_code == 0, visible(result.output)
    assert len(list((workdir / "eval" / "private" / "reports").iterdir())) == 2
    assert not (workdir / "eval" / "reports").exists()


def test_name_config_and_out_can_be_chosen(workdir: Path) -> None:
    (workdir / "small-chunks.yaml").write_text(
        "chunking:\n  max_tokens: 64\n  overlap_tokens: 8\n", encoding="utf-8"
    )

    result = run(
        "--queries",
        "eval/queries/q.jsonl",
        "--corpus",
        "מסמכים",
        "--config",
        "small-chunks.yaml",
        "--out",
        "elsewhere",
    )

    assert result.exit_code == 0, visible(result.output)
    (json_report,) = (workdir / "elsewhere").glob("*-small-chunks.json")
    assert json.loads(json_report.read_text(encoding="utf-8"))["chunking"].startswith("64 tokens")
    assert (workdir / "eval" / "cache" / "small-chunks").is_dir()

    named = run("--queries", "eval/queries/q.jsonl", "--corpus", "מסמכים", "--name", "try 2")
    assert named.exit_code == 0
    assert list((workdir / "eval" / "reports").glob("*-try-2.md"))


def test_queries_and_corpus_are_required(workdir: Path) -> None:
    result = run("--queries", "eval/queries/q.jsonl")

    assert result.exit_code == 1
    assert "Give the queries and the corpus" in visible(result.output)


def test_a_mistake_in_the_queries_file_names_its_line(workdir: Path) -> None:
    write_queries(workdir / "eval" / "queries" / "q.jsonl", QUERY, {**QUERY, "type": "vibes"})

    result = run("--queries", "eval/queries/q.jsonl", "--corpus", "מסמכים")

    assert result.exit_code == 1
    assert "q.jsonl, line 2: en-001: type must be one of" in visible(result.output)


def test_a_relevant_file_missing_from_the_corpus_is_an_error(workdir: Path) -> None:
    write_queries(workdir / "eval" / "queries" / "q.jsonl", {**QUERY, "relevant": {"x.md": 2}})

    result = run("--queries", "eval/queries/q.jsonl", "--corpus", "מסמכים")

    assert result.exit_code == 1
    assert "not in the corpus: x.md" in visible(result.output)


# --- deepsearch eval compare ---


def report(workdir: Path, name: str, *args: str) -> Path:
    result = run("--queries", "eval/queries/q.jsonl", "--corpus", "מסמכים", "--name", name, *args)
    assert result.exit_code == 0, visible(result.output)
    (path,) = (workdir / "eval" / "reports").glob(f"*-{name}.json")
    return path


def lowered(path: Path, ndcg: float) -> Path:
    data = json.loads(path.read_text(encoding="utf-8"))
    data["overall"]["ndcg_10"] = ndcg
    data["name"] = "worse"
    worse = path.with_name("worse.json")
    worse.write_text(json.dumps(data), encoding="utf-8")
    return worse


def test_compare_shows_each_metric_in_both_runs(workdir: Path) -> None:
    first = report(workdir, "first")
    second = report(workdir, "second")

    result = runner.invoke(app, ["eval", "compare", str(first), str(second)])

    assert result.exit_code == 0, visible(result.output)
    output = visible(result.output)
    assert "A = first   B = second" in output
    assert "nDCG@10    1.000  ->  1.000  +0.000" in output
    assert "keyword:" in output
    assert "Per query: p50" in output


def test_the_quality_gate_passes_and_fails(workdir: Path) -> None:
    baseline = report(workdir, "baseline")
    worse = lowered(baseline, 0.9)

    passed = runner.invoke(
        app, ["eval", "compare", str(baseline), str(baseline), "--max-drop", "0.02"]
    )
    failed = runner.invoke(
        app, ["eval", "compare", str(baseline), str(worse), "--max-drop", "0.02"]
    )

    assert passed.exit_code == 0
    assert "Quality gate passed: nDCG@10 and Recall@10 within 0.02 of A." in visible(passed.output)
    assert failed.exit_code == 1
    assert "Quality dropped by more than 0.02: nDCG@10 -0.100" in visible(failed.output)


def test_compare_explains_a_file_it_cant_read(workdir: Path) -> None:
    (workdir / "not-a-report.json").write_text("{}", encoding="utf-8")

    result = runner.invoke(app, ["eval", "compare", "not-a-report.json", "missing.json"])

    assert result.exit_code == 1
    assert "Can't compare not-a-report.json and missing.json" in visible(result.output)
