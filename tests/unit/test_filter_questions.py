"""The filter questions of the evaluation (eval/queries/filters.jsonl) and their file dates."""

from datetime import date, datetime
from pathlib import Path

import pytest
import yaml
from date_corpus import DATES, copy_with_dates, day_of, load_dates

from deepsearch.core.config import SearchSettings, Settings, StorageSettings
from deepsearch.eval.queries import EvalQuery, load_queries
from deepsearch.eval.runner import run_eval
from deepsearch.models.fake import FakeEmbedder
from deepsearch.search.query_parser import parse

REPO = Path(__file__).parents[2]
CORPUS = REPO / "tests" / "fixtures" / "corpus"
QUESTIONS = REPO / "eval" / "queries" / "filters.jsonl"
TODAY: date = yaml.safe_load(DATES.read_text(encoding="utf-8"))["today"]


def test_the_questions_and_their_answers_exist() -> None:
    questions = load_queries(QUESTIONS, corpus=CORPUS)

    assert len(questions) >= 30
    assert {q.lang for q in questions} == {"en", "he"}
    assert all(q.type == "filter" for q in questions)
    filtered = [q for q in questions if not parse(q.query, TODAY).file_filter().is_empty]
    assert 0 < len(questions) - len(filtered) <= 5  # a few traps, whose date is the topic


def test_a_copy_gets_its_dates_and_the_corpus_keeps_its_own(tmp_path: Path) -> None:
    corpus = tmp_path / "corpus"
    (corpus / "en").mkdir(parents=True)
    for name in ("listed.txt", "other.txt"):
        (corpus / "en" / name).write_text(name, encoding="utf-8")
    before = (corpus / "en" / "listed.txt").stat().st_mtime_ns
    dates = {"en/listed.txt": date(2024, 11, 28)}

    assert copy_with_dates(corpus, tmp_path / "copy", dates) == 2

    def day(name: str) -> date:
        return datetime.fromtimestamp((tmp_path / "copy" / "en" / name).stat().st_mtime).date()

    assert day("listed.txt") == date(2024, 11, 28)
    assert day("other.txt") == day_of("en/other.txt", dates) == day_of("en/other.txt", {})
    assert (corpus / "en" / "listed.txt").stat().st_mtime_ns == before


def test_every_listed_file_is_in_the_corpus() -> None:
    assert [name for name in load_dates() if not (CORPUS / name).is_file()] == []


@pytest.mark.parametrize(("understand", "first"), [(True, "new.txt"), (False, None)])
def test_the_evaluation_answers_as_the_app_does(
    tmp_path: Path, understand: bool, first: str | None
) -> None:
    """With filters, "last month" is counted from ``today`` and only the file in range leads."""
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    for name in ("new.txt", "old.txt"):
        (corpus / name).write_text(f"report on the garden, {name[:3]}", encoding="utf-8")
    dates = {"new.txt": date(2026, 11, 5), "old.txt": date(2020, 1, 1)}
    copy_with_dates(corpus, tmp_path / "copy", dates)
    settings = Settings(
        search=SearchSettings(understand=understand),
        storage=StorageSettings(db_path=tmp_path / "i.db", vectors_path=tmp_path / "v.index"),
    )
    question = EvalQuery(
        "en-001", "report from last month", "en", "filter", "claude", {"new.txt": 2}
    )

    result = run_eval(
        [question],
        corpus=tmp_path / "copy",
        embedder=FakeEmbedder(64),
        settings=settings,
        name="t",
        queries_file="t.jsonl",
        today=date(2026, 12, 22),
    )

    found = result.queries[0].found
    assert set(found) == {"new.txt", "old.txt"}  # the old one is shown too, outside the filter
    if first is not None:
        assert found[0] == first
