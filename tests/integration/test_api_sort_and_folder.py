"""The search page's Folder, Date and Sort menus, through the API."""

import os
from collections.abc import Iterator
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from deepsearch.api.app import create_app
from deepsearch.api.security import TOKEN_COOKIE, TOKEN_HEADER
from deepsearch.api.service import SearchService
from deepsearch.core.config import IndexSettings, Settings, StorageSettings
from deepsearch.ingest.pipeline import index_folders
from deepsearch.models.fake import FakeEmbedder
from deepsearch.store.db import connect

TOKEN = "test-token"
PORT = 8765
TODAY = date.today()
LONG = "The orchard budget covers new ladders. " + "Prices rise every spring. " * 20

FILES = {
    # path: (text, days since the last change)
    "עבודה/orchard budget.md": ("The orchard budget for the season.", 40),
    "עבודה/ladders.txt": (LONG, 3),
    "עבודה/deep/apples.md": ("Apples: the orchard budget pays the pickers.", 400),
    "home/Zucchini.md": ("An orchard budget, and zucchini.", 10),
    "home/budget only.md": ("A budget for the kitchen.", 1),
    "home/soup.md": ("Tomato soup with basil.", 0),  # the newest, about something else
}


@pytest.fixture(scope="module")
def root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("מסמכים").resolve()
    for name, (text, days) in FILES.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        day = TODAY - timedelta(days=days)
        changed = datetime(day.year, day.month, day.day).timestamp() + 60
        os.utime(path, (changed, changed))
    return root


@pytest.fixture(scope="module", params=["hybrid", "lexical"])
def settings(
    request: pytest.FixtureRequest, root: Path, tmp_path_factory: pytest.TempPathFactory
) -> Settings:
    data = tmp_path_factory.mktemp("index")
    settings = Settings.model_validate(
        {
            "index": IndexSettings(roots=[root]),
            "storage": StorageSettings(
                db_path=data / "index.db", vectors_path=data / "vectors.index"
            ),
            "search": {"mode": request.param},
        }
    )
    conn = connect(settings.storage.db_path)
    try:
        index_folders([root], conn=conn, embedder=FakeEmbedder(64), settings=settings)
    finally:
        conn.close()
    return settings


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    app = create_app(SearchService(settings, FakeEmbedder(64)), token=TOKEN, port=PORT)
    base = f"http://127.0.0.1:{PORT}"
    with TestClient(app, base_url=base, headers={TOKEN_HEADER: TOKEN}) as client:
        client.cookies.set(TOKEN_COOKIE, TOKEN)
        yield client


def ask(client: TestClient, query: str, **extra: Any) -> dict[str, Any]:
    response = client.post("/api/search", json={"query": query, **extra})
    assert response.status_code == 200, response.text
    return response.json()


def names(answer: dict[str, Any]) -> list[str]:
    return [result["name"] for result in answer["results"]]


# --- sort -----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("order", "expected"),
    [
        ("newest", ["ladders.txt", "Zucchini.md", "orchard budget.md", "apples.md"]),
        ("largest", ["ladders.txt", "apples.md", "orchard budget.md", "Zucchini.md"]),
        ("name", ["apples.md", "ladders.txt", "orchard budget.md", "Zucchini.md"]),
    ],
)
def test_only_files_about_the_query_are_sorted(
    client: TestClient, order: str, expected: list[str]
) -> None:
    """Not the soup, which is newer, nor the file with only one of the words."""
    assert names(ask(client, "orchard budget", sort=order)) == expected


def test_the_newest_good_match_is_kept_when_the_list_is_short(client: TestClient) -> None:
    """Sorted before the cut: the first result is the newest of all, not of the best two."""
    assert names(ask(client, "orchard budget", sort="newest", top=1)) == ["ladders.txt"]


def test_a_search_with_no_good_match_sorts_the_best_ones(client: TestClient) -> None:
    best = names(ask(client, "budget xylophone", top=3))
    newest = names(ask(client, "budget xylophone", top=3, sort="newest"))

    assert best
    assert set(newest) == set(best)


def test_best_match_is_the_order_without_a_choice(client: TestClient) -> None:
    assert names(ask(client, "orchard budget", sort="best")) == names(ask(client, "orchard budget"))


def test_a_file_found_by_its_name_is_sorted_with_the_rest(client: TestClient) -> None:
    assert "ladders.txt" in names(ask(client, "ladders", sort="name"))


def test_an_unknown_order_is_refused(client: TestClient) -> None:
    assert client.post("/api/search", json={"query": "x", "sort": "oldest"}).status_code == 422


def test_the_type_asked_for_stays_first_when_sorted(client: TestClient) -> None:
    listed = names(ask(client, "txt files about orchard budget", sort="newest"))

    assert listed[0] == "ladders.txt"


# --- folder ---------------------------------------------------------------------------------------


def test_a_folder_keeps_only_its_files_at_any_depth(client: TestClient, root: Path) -> None:
    answer = ask(client, "orchard budget", folder=str(root / "עבודה"))

    assert set(names(answer)) == {"orchard budget.md", "ladders.txt", "apples.md"}
    assert answer["outside"] == []  # chosen on purpose, so nothing else is offered
    assert answer["understood"] is None  # nothing was read in the query


def test_a_folder_and_an_order_together(client: TestClient, root: Path) -> None:
    answer = ask(client, "orchard budget", folder=str(root / "עבודה"), sort="name")

    assert names(answer) == ["apples.md", "ladders.txt", "orchard budget.md"]


def test_a_folder_joins_a_type_read_in_the_query(client: TestClient, root: Path) -> None:
    answer = ask(client, "txt files about orchard budget", folder=str(root / "עבודה"))

    assert names(answer)[0] == "ladders.txt"
    assert answer["understood"]["type_label"] == "TXT"


@pytest.mark.parametrize("where", ["outside", "up", "relative"])
def test_a_folder_that_isnt_indexed_is_refused(client: TestClient, root: Path, where: str) -> None:
    folder = {"outside": root.parent, "up": root / "home" / ".." / "..", "relative": "home"}[where]

    response = client.post("/api/search", json={"query": "budget", "folder": str(folder)})

    assert response.status_code >= 400
    assert "results" not in response.json()


# --- date -----------------------------------------------------------------------------------------


def test_a_date_range_keeps_files_changed_in_it(client: TestClient) -> None:
    start = str(TODAY - timedelta(days=15))

    assert set(names(ask(client, "orchard budget", date_from=start))) >= {
        "ladders.txt",
        "Zucchini.md",
    }
    old = ask(client, "orchard budget", date_to=str(TODAY - timedelta(days=100)))
    assert names(old) == ["apples.md"]


def test_a_date_from_the_menu_replaces_one_in_the_query(client: TestClient) -> None:
    query = "orchard budget from today"
    assert ask(client, query)["understood"]["date_label"]

    answer = ask(client, query, date_from=str(TODAY - timedelta(days=5)))

    assert answer["understood"] is None
    assert "ladders.txt" in names(answer)


# --- the page's pieces ----------------------------------------------------------------------------


def test_the_folder_menu_lists_the_indexed_folder_and_those_inside(
    client: TestClient, root: Path
) -> None:
    chosen = str(root / "home")
    piece = client.get("/ui/folders", params={"folder": chosen}).text

    assert '<option value="">All folders</option>' in piece
    assert f">All of {root.name}</option>" in piece
    assert ">עבודה</option>" in piece
    assert "deep" not in piece  # one level is enough for a menu
    assert f'value="{chosen}" dir="auto" selected>home</option>' in piece


def test_the_page_shows_what_the_list_is_sorted_by(client: TestClient) -> None:
    params = {"q": "orchard budget", "sort": "largest"}
    piece = client.get("/ui/results", params=params).text

    assert "Largest first" in piece
    assert f'<span class="fact">{len(LONG)} bytes</span>' in piece
    assert client.get("/ui/names", params=params).text == ""  # they are in the sorted list
    assert 'class="fact"' not in client.get("/ui/results", params={"q": "orchard budget"}).text


def test_the_page_says_when_a_menu_leaves_nothing(client: TestClient, root: Path) -> None:
    """The folder's only file is 400 days old, so the last 30 days are empty on any day of the year
    (on 1-10 January, "last-year" still holds a file from 10 days ago)."""
    folder = str(root / "עבודה" / "deep")
    params = {"q": "orchard budget", "folder": folder, "date": "month"}

    assert "apples.md" in client.get("/ui/results", params=params | {"date": ""}).text
    assert "No files match these filters." in client.get("/ui/results", params=params).text
