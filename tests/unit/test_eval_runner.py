"""The evaluation runner and its reports, on a tiny corpus with the fake model (word overlap)."""

import json
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path

import pytest

from deepsearch.core.config import (
    RerankSettings,
    Settings,
    StorageSettings,
    VectorIndexSettings,
)
from deepsearch.eval.queries import EvalQuery
from deepsearch.eval.report import load_result, read_json, safe_name, to_markdown, write_report
from deepsearch.eval.runner import EvalResult, QueryResult, rescored, run_eval, summarize
from deepsearch.models.fake import FakeEmbedder
from deepsearch.models.reranker import FakeReranker
from deepsearch.search import trust

FILES = {
    "tomato_soup.md": "# Tomato soup\n\nSimmer tomatoes with basil and garlic.",
    "budget.txt": "The budget review moved to Thursday afternoon.",
    "garden/roses.txt": "Prune the roses in early spring, before new growth.",
    "garden/tomatoes.txt": "Tomato plants need sun and a stake.",
}
QUERIES = [
    EvalQuery("en-001", "tomato basil garlic", "en", "keyword", "claude", {"tomato_soup.md": 2}),
    EvalQuery("en-002", "budget review", "en", "keyword", "owner", {"budget.txt": 2}),
    EvalQuery(
        "en-003",
        "tomato plants",
        "en",
        "paraphrase",
        "claude",
        {"garden/tomatoes.txt": 2, "tomato_soup.md": 1},
    ),
    EvalQuery("en-004", "quantum chromodynamics", "en", "no_answer", "claude", {}),
]


@pytest.fixture
def corpus(tmp_path: Path) -> Path:
    root = tmp_path / "קורפוס"  # a Hebrew folder name: paths must not assume English
    for name, text in FILES.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    return root


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    cache = tmp_path / "cache"
    return Settings(
        storage=StorageSettings(db_path=cache / "index.db", vectors_path=cache / "vectors.index"),
        vector_index=VectorIndexSettings(kind="exact"),
    )


def ticking(step: float = 0.005) -> Callable[[], float]:
    """A clock that moves ``step`` seconds each time it is read: every search takes 5 ms."""
    now = [0.0]

    def clock() -> float:
        now[0] += step
        return now[0]

    return clock


def evaluate(corpus: Path, settings: Settings, queries: list[EvalQuery] = QUERIES) -> EvalResult:
    return run_eval(
        queries,
        corpus=corpus,
        embedder=FakeEmbedder(256),
        settings=settings,
        name="fake run",
        queries_file="q.jsonl",
        clock=ticking(),
    )


# --- The runner ---


def test_every_query_is_searched_and_scored(corpus: Path, settings: Settings) -> None:
    result = evaluate(corpus, settings)

    by_id = {query.id: query for query in result.queries}
    assert by_id["en-001"].found[0] == "tomato_soup.md"
    assert by_id["en-001"].ndcg_10 == 1.0
    assert by_id["en-003"].found[0] == "garden/tomatoes.txt"  # under the corpus, with "/"
    assert by_id["en-004"].ndcg_10 is None  # no answer: no score...
    assert by_id["en-004"].top_score is not None  # ...but its best result's score is kept
    # The raw "no answer" signs (search/trust.py) are kept for every query:
    assert by_id["en-001"].top_meaning is not None
    assert by_id["en-001"].top_words is not None
    assert by_id["en-001"].agree is True  # both searches put the soup recipe first
    assert by_id["en-004"].top_words is None  # no word of "quantum chromodynamics" is indexed
    assert all(query.latency_ms == pytest.approx(5.0) for query in result.queries)


def test_without_a_measured_cutoff_nothing_is_hidden(corpus: Path, settings: Settings) -> None:
    result = evaluate(corpus, settings)
    assert result.no_answer == "no cut-off for this model"
    assert all(query.hidden is None for query in result.queries)


def test_the_rule_hides_a_query_nothing_answers(
    corpus: Path, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(trust.CUTOFFS, ("fake-embedder", 256), 2.0)  # every match counts as weak

    result = evaluate(corpus, settings)

    by_id = {query.id: query for query in result.queries}
    assert by_id["en-004"].hidden is True  # "quantum chromodynamics": no word in any file
    assert by_id["en-004"].coverage == 0.0
    assert by_id["en-004"].found == []  # as the app shows it: nothing
    assert by_id["en-001"].hidden is False  # every word is in the files
    assert result.no_answer == "missing word and cosine < 2"
    text = to_markdown(result)
    assert "- **No results found when:** missing word and cosine < 2" in text
    assert "**The rule of this run** hid 1 queries: precision 1.000, recall 1.000" in text


def test_the_summary_averages_the_scored_queries(corpus: Path, settings: Settings) -> None:
    result = evaluate(corpus, settings)

    assert (result.overall.queries, result.overall.scored) == (4, 3)
    scored = [q.ndcg_10 for q in result.queries if q.ndcg_10 is not None]
    assert result.overall.ndcg_10 == pytest.approx(sum(scored) / 3, abs=1e-4)
    assert set(result.by_type) == {"keyword", "paraphrase", "no_answer"}
    assert result.by_type["no_answer"].ndcg_10 is None
    assert set(result.by_author) == {"claude", "owner"}
    assert set(result.by_lang) == {"en"}
    assert result.overall.latency_p50_ms == pytest.approx(5.0)


def test_ndcg_at_20_is_scored_next_to_the_top_10_metrics(corpus: Path, settings: Settings) -> None:
    """For public benchmarks that publish NDCG@20 (Kol-Zchut). Four files: all are in the top 10,
    so here it equals nDCG@10."""
    result = evaluate(corpus, settings)

    scored = [q for q in result.queries if q.ndcg_10 is not None]
    assert scored
    assert all(q.ndcg_20 == q.ndcg_10 for q in scored)
    assert result.overall.ndcg_20 == result.overall.ndcg_10
    assert "| nDCG@20 |" in to_markdown(result)


def test_recall_at_50_sees_past_the_top_20(tmp_path: Path, settings: Settings) -> None:
    """Recall@50 measures the pool a reranker re-orders (Phase 8): 30 files answer the query, so
    the top 10 holds a third of them, the 50 kept files all of them."""
    root = tmp_path / "lamps"
    root.mkdir()
    for n in range(30):
        (root / f"note{n:02d}.txt").write_text(f"Note {n} about lamps.", encoding="utf-8")
    query = EvalQuery(
        "en-001", "lamps", "en", "keyword", "claude", {f"note{n:02d}.txt": 1 for n in range(30)}
    )

    result = evaluate(root, settings, [query])

    only = result.queries[0]
    assert len(only.found) == 30  # more than the 20 kept before Phase 8
    assert (only.recall_10, only.recall_50) == (pytest.approx(10 / 30, abs=1e-4), 1.0)
    assert result.overall.recall_50 == 1.0
    assert "| Recall@50 |" in to_markdown(result)


def test_a_reranked_run_says_so_and_reranks_every_query(corpus: Path, settings: Settings) -> None:
    reranker = FakeReranker()
    on = settings.model_copy(update={"rerank": RerankSettings(enabled=True, model="fake")})

    result = run_eval(
        QUERIES,
        corpus=corpus,
        embedder=FakeEmbedder(256),
        settings=on,
        name="reranked",
        queries_file="q.jsonl",
        clock=ticking(),
        reranker=reranker,
    )

    assert result.search.endswith(", reranked by fake (top 20, 2 per file)")
    assert {query for query, _ in reranker.calls} >= {q.query for q in QUERIES}
    assert {q.id: q.found[0] for q in result.queries}["en-001"] == "tomato_soup.md"


def test_rescoring_recomputes_recall_at_50(corpus: Path, settings: Settings) -> None:
    """Other answers (Kol-Zchut without copies) change Recall@50 too."""
    first = evaluate(corpus, settings).queries[0]
    found = [f"other{n}.txt" for n in range(25)] + ["late.txt"]

    again = rescored(first, found=found, relevant={"late.txt": 2})

    assert (again.recall_10, again.recall_50) == (0.0, 1.0)


def test_the_run_describes_what_was_measured(corpus: Path, settings: Settings) -> None:
    result = evaluate(corpus, settings)

    assert (result.model, result.vector_index, result.search) == (
        "fake-embedder",
        "exact",
        "hybrid (linear, words 0.3, codes 0.7, cross 0.15, name 0.3)",  # the default (ADR-006)
    )
    assert result.chunking == "400 tokens, 50 overlap"
    assert (result.index.files, result.index.embedded) == (4, 4)
    assert result.corpus == "קורפוס"
    assert result.created.endswith("+00:00")


def test_each_query_records_its_route(corpus: Path, settings: Settings) -> None:
    answer = {"budget.txt": 2}
    with_code = EvalQuery("en-005", "budget B-2024", "en", "identifier", "claude", answer)

    result = evaluate(corpus, settings, [*QUERIES, with_code])

    by_id = {query.id: query.route for query in result.queries}
    assert by_id["en-005"] == "code"  # keywords weigh more (search/routing.py)
    assert by_id["en-001"] == "plain"
    text = to_markdown(result)
    assert "### By route" in text
    assert "| code | 1 |" in text
    assert "| plain | 4 |" in text


def test_without_routing_no_route_is_recorded(corpus: Path, settings: Settings) -> None:
    unrouted = settings.model_copy(
        update={"search": settings.search.model_copy(update={"routing": False})}
    )

    result = evaluate(corpus, unrouted)

    assert all(query.route is None for query in result.queries)
    assert result.search == "hybrid (linear, words 0.3, name 0.3)"
    assert "### By route" not in to_markdown(result)


def test_a_second_run_only_checks_the_files(corpus: Path, settings: Settings) -> None:
    first = evaluate(corpus, settings)
    second = evaluate(corpus, settings)

    assert second.index.embedded == 0
    assert [q.found for q in second.queries] == [q.found for q in first.queries]


def test_no_queries_or_no_corpus_is_an_error(corpus: Path, settings: Settings) -> None:
    with pytest.raises(ValueError, match="no queries"):
        evaluate(corpus, settings, queries=[])
    with pytest.raises(ValueError, match="corpus folder doesn't exist"):
        evaluate(corpus / "missing", settings)


def test_summarize_with_nothing_scored() -> None:
    only = QueryResult(
        id="en-9",
        query="q",
        lang="en",
        type="no_answer",
        author="claude",
        relevant={},
        found=[],
        top_score=0.4,
        recall_5=None,
        recall_10=None,
        mrr_10=None,
        ndcg_10=None,
        latency_ms=7.0,
    )
    summary = summarize([only])
    assert (summary.scored, summary.ndcg_10, summary.latency_p95_ms) == (0, None, 7.0)


# --- The reports ---


def test_the_markdown_report_shows_the_numbers_and_the_misses(
    corpus: Path, settings: Settings
) -> None:
    result = evaluate(corpus, settings)
    miss = QueryResult(
        "en-099", "a | b", "en", "keyword", "owner", {"x.txt": 2}, ["y.txt"], 0.5, 0, 0, 0, 0, 3
    )
    result.queries.append(miss)

    text = to_markdown(result)

    assert text.startswith("# Evaluation: fake run\n")
    assert "| All | 4 |" in text
    for section in ("### By query type", "### By author", "### By language", "## Speed"):
        assert section in text
    assert "## No answer" in text  # there is a no_answer query
    assert "| top meaning (cosine) |" in text
    assert "of the queries with an answer" in text
    assert "| en-099 | keyword | 0.000 | a \\| b | x.txt | y.txt |" in text  # "|" escaped


def test_without_misses_the_report_says_so(corpus: Path, settings: Settings) -> None:
    answerable = [query for query in QUERIES if query.id in ("en-001", "en-002")]
    text = to_markdown(evaluate(corpus, settings, answerable))
    assert "No query scored below nDCG@10 0.5." in text
    assert "## No answer" not in text  # no no_answer query to compare with


def test_reports_are_written_as_json_and_markdown(
    corpus: Path, settings: Settings, tmp_path: Path
) -> None:
    result = evaluate(corpus, settings)

    json_path, markdown_path = write_report(result, tmp_path / "reports")

    stem = f"{result.created[:10]}-fake-run"
    assert (json_path.name, markdown_path.name) == (f"{stem}.json", f"{stem}.md")
    assert read_json(json_path) == json.loads(json.dumps(asdict(result)))
    assert "קורפוס" in json_path.read_text(encoding="utf-8")  # Hebrew kept as letters


def test_a_report_from_before_phase_7_still_loads(
    corpus: Path, settings: Settings, tmp_path: Path
) -> None:
    json_path, _ = write_report(evaluate(corpus, settings), tmp_path / "reports")
    data = read_json(json_path)
    for query in data["queries"]:  # the raw signs didn't exist yet
        for key in ("top_meaning", "top_words", "gap_meaning", "agree"):
            del query[key]
    json_path.write_text(json.dumps(data), encoding="utf-8")

    loaded = load_result(json_path)

    assert all(q.top_meaning is None and q.agree is None for q in loaded.queries)
    assert "## No answer" in to_markdown(loaded)  # the fused score is still measured


def test_a_report_from_before_phase_8_still_loads(
    corpus: Path, settings: Settings, tmp_path: Path
) -> None:
    json_path, _ = write_report(evaluate(corpus, settings), tmp_path / "reports")
    data = read_json(json_path)
    for summary in [data["overall"], *data["by_type"].values()]:
        del summary["recall_50"]
    for query in data["queries"]:
        del query["recall_50"]
    json_path.write_text(json.dumps(data), encoding="utf-8")

    loaded = load_result(json_path)

    assert loaded.overall.recall_50 is None
    assert all(q.recall_50 is None for q in loaded.queries)
    assert "| 4 | 1.000 |" in to_markdown(loaded)  # the other metrics are still shown


@pytest.mark.parametrize(
    ("name", "expected"),
    [("e5 small", "e5-small"), ("a/b\\c:d", "a-b-c-d"), ("///", "run"), ("עברית", "עברית")],
)
def test_run_names_become_safe_file_names(name: str, expected: str) -> None:
    assert safe_name(name) == expected
