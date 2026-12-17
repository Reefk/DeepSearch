"""The ROADMAP's end-to-end check for Phase 2: ``deepsearch eval`` on the test corpus and its
queries, as a separate process with the real model, produces a report.

``model`` marker: CI runs it in the job that has the model cached (``HF_HUB_OFFLINE=1``). The
queries file is copied into a temporary eval/ folder, so the index cache and the reports go there
and not into the repository.
"""

import json
import shutil
from pathlib import Path

import pytest
from cli_process import TEST_MODEL, run_cli

pytestmark = pytest.mark.model

REPO = Path(__file__).parents[2]
CORPUS = REPO / "tests" / "fixtures" / "corpus" / "en"
QUERIES = REPO / "eval" / "queries" / "fixture-en.jsonl"


def test_eval_on_the_test_corpus_writes_a_report(tmp_path: Path) -> None:
    queries = tmp_path / "eval" / "queries" / QUERIES.name
    queries.parent.mkdir(parents=True)
    shutil.copy(QUERIES, queries)

    finished = run_cli(
        "eval",
        "--queries",
        str(queries),
        "--corpus",
        str(CORPUS),
        "--name",
        "e2e",
        cwd=tmp_path,
        env={"HF_HUB_OFFLINE": "1", **TEST_MODEL},
    )

    assert finished.code == 0, finished.stderr
    assert "e2e: 88 queries" in finished.stdout
    (report,) = (tmp_path / "eval" / "reports").glob("*-e2e.json")
    result = json.loads(report.read_text(encoding="utf-8"))
    assert result["index"]["files"] == 100
    # A sanity floor, not the quality gate: e5-small scored nDCG@10 0.947 here on 2026-12-09.
    assert result["overall"]["ndcg_10"] >= 0.85
    assert result["overall"]["recall_10"] >= 0.9
    # Phase 7: the raw "no answer" signs are kept, and the report says where a threshold could go.
    assert all(q["top_meaning"] is not None for q in result["queries"])
    markdown = report.with_suffix(".md").read_text(encoding="utf-8")
    assert "## No answer" in markdown
    assert "| top meaning (cosine) |" in markdown
    # The CI model's "No results found" rule (ADR-024) runs and hides a query nothing answers.
    assert "- **No results found when:** missing word and cosine < 0.82" in markdown
    by_id = {q["id"]: q for q in result["queries"]}
    assert by_id["en-065"]["hidden"] is True  # "how to tune a piano"
    assert by_id["en-065"]["found"] == []
    # Phase 7 routing: a query with a code weighs keywords more, and the report says so.
    assert by_id["en-069"]["route"] == "code"  # "CI-8830-2025"
    assert by_id["en-065"]["route"] == "plain"
    assert "### By route" in markdown
    assert "codes 0.7" in result["search"]
    # Phase 8: Recall@50, the pool a reranker re-orders, is never below Recall@10.
    assert result["overall"]["recall_50"] >= result["overall"]["recall_10"]
    assert "Recall@50" in finished.stdout
