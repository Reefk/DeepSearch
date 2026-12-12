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
        if name.upper().startswith("DEEPSEARCH_") and name.upper() != "DEEPSEARCH_HOME":
            monkeypatch.delenv(name)  # DEEPSEARCH_HOME stays: the per-test folder (conftest)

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


def test_runs_that_differ_only_in_search_share_one_index(workdir: Path) -> None:
    (workdir / "keywords.yaml").write_text("search:\n  mode: lexical\n", encoding="utf-8")
    base = ("--queries", "eval/queries/q.jsonl", "--corpus", "מסמכים", "--index", "shared")

    first = run(*base, "--name", "meaning")
    second = run(*base, "--name", "words", "--config", "keywords.yaml")

    assert first.exit_code == 0, visible(first.output)
    assert second.exit_code == 0, visible(second.output)
    assert sorted(p.name for p in (workdir / "eval" / "cache").iterdir()) == ["shared"]
    reports = sorted(p.name[11:] for p in (workdir / "eval" / "reports").glob("*.json"))
    assert reports == ["meaning.json", "words.json"]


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


# --- eval pool / eval grade -------------------------------------------------------------------

DRAFT = {**QUERY, "relevant": {}}
NO_ANSWER = {**QUERY, "id": "en-002", "query": "sailing lessons", "relevant": {}}


def pool(*extra: str) -> Result:
    for name in ("a", "b"):
        Path(f"eval/configs/{name}.yaml").parent.mkdir(parents=True, exist_ok=True)
        Path(f"eval/configs/{name}.yaml").write_text("{}\n", encoding="utf-8")
    return run(
        "pool",
        "--queries",
        "eval/queries/q.jsonl",
        "--corpus",
        "מסמכים",
        "--config",
        "eval/configs/a.yaml",
        "--config",
        "eval/configs/b.yaml",
        *extra,
    )


def test_pool_writes_one_sheet_for_all_methods_and_keeps_each_index(workdir: Path) -> None:
    write_queries(workdir / "eval" / "queries" / "q.jsonl", DRAFT, NO_ANSWER)

    result = pool()

    assert result.exit_code == 0, visible(result.output)
    # two models, then keyword and name search once (their results don't depend on the model)
    assert "Pooled 2 queries from 4 methods: 4 files to grade." in visible(result.output)
    text = (workdir / "eval" / "queries" / "q-grading.md").read_text(encoding="utf-8")
    assert "(a, b, words, name; top 10 each)" in text
    assert "## Question en-001: tomato basil\n" in text
    assert "`home/tomato_soup.md`\n  Found by: a #" in text and ", b #" in text
    assert ", words #1" in text  # "tomato basil" names the soup recipe's words
    for name in ("a", "b"):
        assert (workdir / "eval" / "cache" / name / "index.db").is_file()


def test_pool_offers_files_found_by_name_only(workdir: Path) -> None:
    (workdir / "מסמכים" / "photos").mkdir(parents=True)
    (workdir / "מסמכים" / "photos" / "beach_trip.jpg").write_bytes(b"not read")
    write_queries(workdir / "eval" / "queries" / "q.jsonl", {**DRAFT, "query": "beach trip photos"})

    result = pool()

    assert result.exit_code == 0, visible(result.output)
    text = (workdir / "eval" / "queries" / "q-grading.md").read_text(encoding="utf-8")
    assert "`photos/beach_trip.jpg`\n  Found by: name #1" in text


def test_grade_writes_the_marks_into_the_queries_file(workdir: Path) -> None:
    queries = workdir / "eval" / "queries" / "q.jsonl"
    write_queries(queries, DRAFT, NO_ANSWER)
    assert pool().exit_code == 0
    sheet = queries.with_name("q-grading.md")
    text = sheet.read_text(encoding="utf-8")
    text = text.replace("- [ ] `home/tomato_soup.md`", "- [2] `home/tomato_soup.md`", 1)
    second = text.index("## Question en-002")
    text = text[:second] + text[second:].replace("- [ ] Nothing", "- [x] Nothing", 1)
    sheet.write_text(text, encoding="utf-8")

    result = run("grade", str(sheet), "--queries", str(queries), "--corpus", "מסמכים")

    assert result.exit_code == 0, visible(result.output)
    assert "Saved 2 queries to q.jsonl: 1 with answers, 1 with none." in visible(result.output)
    saved = [json.loads(line) for line in queries.read_text(encoding="utf-8").splitlines()]
    assert saved[0]["relevant"] == {"home/tomato_soup.md": 2}
    assert (saved[1]["type"], saved[1]["relevant"]) == ("no_answer", {})


def test_grade_saves_nothing_while_a_query_is_ungraded(workdir: Path) -> None:
    queries = workdir / "eval" / "queries" / "q.jsonl"
    write_queries(queries, DRAFT, NO_ANSWER)
    assert pool().exit_code == 0
    before = queries.read_text(encoding="utf-8")

    result = run(
        "grade", "eval/queries/q-grading.md", "--queries", str(queries), "--corpus", "מסמכים"
    )

    assert result.exit_code == 1
    assert "en-001, en-002. Nothing was saved." in visible(result.output)
    assert queries.read_text(encoding="utf-8") == before


def test_pooling_again_keeps_the_marks_not_yet_saved(workdir: Path) -> None:
    write_queries(workdir / "eval" / "queries" / "q.jsonl", DRAFT)
    assert pool().exit_code == 0
    sheet = workdir / "eval" / "queries" / "q-grading.md"
    graded = sheet.read_text(encoding="utf-8").replace("- [ ] `notes.txt`", "- [1] `notes.txt`")
    sheet.write_text(graded, encoding="utf-8")

    assert pool("--top", "1").exit_code == 0  # notes.txt isn't in the top 1 any more

    assert "- [1] `notes.txt`" in sheet.read_text(encoding="utf-8")
