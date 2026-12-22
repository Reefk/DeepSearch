"""Searches with a file type or a date in them, through the API (Phase 11)."""

import os
from collections.abc import Iterator
from datetime import date, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from deepsearch.api.app import create_app
from deepsearch.api.security import TOKEN_HEADER
from deepsearch.api.service import SearchService
from deepsearch.core.config import IndexSettings, SearchSettings, Settings, StorageSettings
from deepsearch.ingest.pipeline import index_folders
from deepsearch.models.fake import FakeEmbedder
from deepsearch.search import trust
from deepsearch.store.db import connect

TOKEN = "test-token"
PORT = 8765
YESTERDAY = date.today() - timedelta(days=1)
LONG_AGO = date(2020, 5, 5)

FILES = {
    # name: (text, last changed)
    "budget plan.md": ("the budget of the house for the year", YESTERDAY),
    "budget table.csv": ("budget,house\n100,200", YESTERDAY),
    "budget draft.txt": ("a first budget of the house", YESTERDAY),
    "old budget.md": ("the budget of the old house", LONG_AGO),
    "soup.md": ("tomato soup with basil", LONG_AGO),
}


@pytest.fixture(scope="module")
def settings(tmp_path_factory: pytest.TempPathFactory) -> Settings:
    root = tmp_path_factory.mktemp("מסמכים")
    for name, (text, day) in FILES.items():
        path = root / name
        path.write_text(text, encoding="utf-8")
        noon = datetime(day.year, day.month, day.day, 12).timestamp()
        os.utime(path, (noon, noon))
    storage = tmp_path_factory.mktemp("index")
    settings = Settings(
        index=IndexSettings(roots=[root]),
        storage=StorageSettings(
            db_path=storage / "index.db", vectors_path=storage / "vectors.index"
        ),
    )
    conn = connect(settings.storage.db_path)
    try:
        index_folders([root], conn=conn, embedder=FakeEmbedder(64), settings=settings)
    finally:
        conn.close()
    return settings


def make_client(settings: Settings) -> TestClient:
    service = SearchService(settings, FakeEmbedder(64))
    return TestClient(
        create_app(service, token=TOKEN, port=PORT),
        base_url=f"http://127.0.0.1:{PORT}",
        headers={TOKEN_HEADER: TOKEN},
    )


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    with make_client(settings) as client:
        yield client


def ask(client: TestClient, query: str, **extra: Any) -> dict[str, Any]:
    response = client.post("/api/search", json={"query": query, **extra})
    assert response.status_code == 200, response.text
    return response.json()


def names(results: list[dict[str, Any]]) -> list[str]:
    return [result["name"] for result in results]


def test_a_date_returns_only_files_in_range(client: TestClient) -> None:
    answer = ask(client, "budget from yesterday")

    assert set(names(answer["results"])) == {
        "budget plan.md",
        "budget table.csv",
        "budget draft.txt",
    }
    assert answer["understood"]["text"] == "budget"
    assert answer["understood"]["date_from"] == YESTERDAY.isoformat()
    assert answer["understood"]["type_label"] == ""


def test_the_type_asked_for_comes_first_then_its_relatives(client: TestClient) -> None:
    answer = ask(client, "markdown about the budget from yesterday")

    # The text file is a relative of markdown; the spreadsheet is not.
    assert names(answer["results"]) == ["budget plan.md", "budget draft.txt"]
    assert answer["understood"]["type_label"] == "MD"
    assert "txt" in answer["understood"]["related"]


def test_good_matches_outside_the_filter_are_shown_apart(client: TestClient) -> None:
    answer = ask(client, "markdown about the budget from yesterday")

    outside = names(answer["outside"])
    assert {"old budget.md", "budget table.csv"} <= set(outside)
    assert len(outside) <= 3
    assert not set(outside) & set(names(answer["results"]))


def test_only_filters_lists_the_files_newest_first(client: TestClient) -> None:
    answer = ask(client, "markdown files")

    shown = names(answer["results"])
    assert shown[:3] == ["budget plan.md", "old budget.md", "soup.md"]
    assert shown[3:] == ["budget draft.txt"]  # a relative, after them
    assert answer["outside"] == []
    assert answer["no_answer"] is False


def test_a_filter_that_keeps_no_file_still_shows_what_is_outside(client: TestClient) -> None:
    answer = ask(client, "budget pdf from 2019")

    assert answer["results"] == []
    outside = names(answer["outside"])
    assert len(outside) == 3
    assert all("budget" in name for name in outside)


def test_a_removed_filter_is_searched_for_as_words(client: TestClient) -> None:
    query = "budget from yesterday"

    answer = ask(client, query, ignore=["date"])

    assert answer["understood"] is None
    assert "old budget.md" in names(answer["results"])


def test_the_type_menu_wins_over_a_type_in_the_query(client: TestClient) -> None:
    answer = ask(client, "budget pdf from yesterday", types=["csv"])

    assert names(answer["results"]) == ["budget table.csv"]
    assert answer["understood"]["type_label"] == ""
    assert answer["understood"]["text"] == "budget pdf"


def test_no_answer_is_judged_on_all_the_files(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(trust.CUTOFFS, ("fake-embedder", 64), 2.0)

    assert ask(client, "lasagna from yesterday")["no_answer"] is True
    assert ask(client, "lasagna from yesterday")["outside"] == []
    # "basil" is in a file, only not in one from yesterday: there is an answer, outside.
    assert ask(client, "basil from yesterday")["no_answer"] is False


def test_only_good_matches_are_shown_outside(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With a measured "sure" score no cosine reaches, only a name with every word is good."""
    monkeypatch.setitem(trust.SURE, ("fake-embedder", 64), 2.0)

    answer = ask(client, "old budget from yesterday")

    assert names(answer["outside"]) == ["old budget.md"]


def test_understanding_can_be_switched_off(settings: Settings) -> None:
    off = settings.model_copy(update={"search": SearchSettings(understand=False)})
    with make_client(off) as client:
        answer = ask(client, "budget from yesterday")

    assert answer["understood"] is None
    assert "old budget.md" in names(answer["results"])


def test_one_search_embeds_its_words_once(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[str] = []
    embed = FakeEmbedder.embed_queries

    def counted(self: FakeEmbedder, texts: Any) -> Any:
        asked.extend(texts)
        return embed(self, texts)

    monkeypatch.setattr(FakeEmbedder, "embed_queries", counted)
    with make_client(settings) as client:
        ask(client, "markdown about the budget from yesterday")

    assert asked == ["budget"]
