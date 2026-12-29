"""Every endpoint of the local service, through FastAPI's TestClient, on a small real index built
with the fake model: with the token, without it, and from places it must refuse (ADR-019)."""

import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from deepsearch.api import programs
from deepsearch.api.app import create_app
from deepsearch.api.schemas import MAX_TOP
from deepsearch.api.security import TOKEN_COOKIE, TOKEN_HEADER
from deepsearch.api.service import SearchService
from deepsearch.core.config import IndexSettings, SearchSettings, Settings, StorageSettings
from deepsearch.ingest.pipeline import index_folders
from deepsearch.models.fake import FakeEmbedder
from deepsearch.search import trust
from deepsearch.search.results import FileHit
from deepsearch.store.db import connect

PORT = 47615
TOKEN = "test-token"
BASE = f"http://127.0.0.1:{PORT}"


def build_index(root: Path, settings: Settings) -> None:
    conn = connect(settings.storage.db_path)
    try:
        index_folders([root], conn=conn, embedder=FakeEmbedder(64), settings=settings)
    finally:
        conn.close()


@pytest.fixture(scope="module")
def root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("docs") / "מסמכים"  # a Hebrew folder name
    (root / "home").mkdir(parents=True)
    (root / "home" / "tomato_soup.md").write_text(
        "# Tomato soup\n\nSimmer tomatoes with basil and garlic.\nServe hot.", encoding="utf-8"
    )
    (root / "budget-notes.txt").write_text(
        "The budget review moved to Thursday. Invoice INV-2024-11 is paid.", encoding="utf-8"
    )
    (root / "holiday.gif").write_bytes(b"\xff\xd8\xff not really a photo")  # kept by name only
    return root.resolve()


@pytest.fixture(scope="module")
def settings(root: Path, tmp_path_factory: pytest.TempPathFactory) -> Settings:
    data = tmp_path_factory.mktemp("index")
    settings = Settings(
        index=IndexSettings(roots=[root]),
        storage=StorageSettings(db_path=data / "index.db", vectors_path=data / "vectors.usearch"),
        search=SearchSettings(mode="hybrid"),
    )
    build_index(root, settings)
    return settings


class Opened:
    """Stands in for opening a file with its default app; records the paths."""

    def __init__(self) -> None:
        self.paths: list[Path] = []

    def __call__(self, path: Path) -> None:
        self.paths.append(path)


@pytest.fixture
def opened() -> Opened:
    return Opened()


def make_client(settings: Settings, opened: Opened, *, model: bool = True) -> TestClient:
    service = SearchService(settings, FakeEmbedder(64) if model else None, opener=opened)
    app = create_app(service, token=TOKEN, port=PORT)
    return TestClient(app, base_url=BASE, headers={TOKEN_HEADER: TOKEN})


@pytest.fixture
def client(settings: Settings, opened: Opened) -> Iterator[TestClient]:
    with make_client(settings, opened) as client:
        yield client


def search(client: TestClient, query: str, **extra: Any) -> list[dict[str, Any]]:
    response = client.post("/api/search", json={"query": query, **extra})
    assert response.status_code == 200, response.text
    return response.json()["results"]


# --- security -------------------------------------------------------------------------------------


def test_health_needs_no_token(client: TestClient) -> None:
    response = client.get("/healthz", headers={TOKEN_HEADER: ""})

    assert response.json() == {"status": "ok"}


@pytest.mark.parametrize(
    ("method", "url"),
    [
        ("get", "/api/status"),
        ("post", "/api/search"),
        ("get", "/api/files/1"),
        ("get", "/api/files/1/preview?chunk=1"),
        ("post", "/api/files/1/open"),
        ("post", "/api/files/1/reveal"),
        ("get", "/api/openapi.json"),
    ],
)
def test_every_api_endpoint_needs_the_token(
    client: TestClient, opened: Opened, method: str, url: str
) -> None:
    for token in ("", "wrong"):
        response = client.request(method, url, headers={TOKEN_HEADER: token}, json={"query": "x"})
        assert response.status_code == 401, (url, token)
    assert opened.paths == []


def test_the_token_can_come_in_a_cookie(client: TestClient) -> None:
    client.cookies.set(TOKEN_COOKIE, TOKEN)

    response = client.get("/api/status", headers={TOKEN_HEADER: ""})

    assert response.status_code == 200


def test_another_host_name_is_refused_even_with_the_token(client: TestClient) -> None:
    """DNS rebinding: a website points its own name at 127.0.0.1 and reads the answers."""
    response = client.get("/api/status", headers={"Host": f"evil.example:{PORT}"})

    assert response.status_code == 403


def test_another_website_cant_make_it_open_a_file(client: TestClient, opened: Opened) -> None:
    response = client.post("/api/files/1/open", headers={"Origin": "https://evil.example"})

    assert response.status_code == 403
    assert opened.paths == []


# --- search ---------------------------------------------------------------------------------------


def test_search_finds_a_file_by_its_words_with_marked_snippet(client: TestClient) -> None:
    first = search(client, "INV-2024-11")[0]

    assert first["name"] == "budget-notes.txt"
    assert first["extension"] == "txt"
    assert first["place"].startswith("line")
    assert "words" in first["matched_by"]
    marked = [first["snippet"][m["start"] : m["end"]] for m in first["marks"]]
    assert "INV-2024-11" in marked


def test_a_search_nothing_answers_says_so_and_keeps_the_closest_matches(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ADR-024. The fake model's cosines are noise, so its cut-off here (2.0) makes every match
    weak: what decides is whether a word of the query is in no file."""
    monkeypatch.setitem(trust.CUTOFFS, ("fake-embedder", 64), 2.0)

    def answer(query: str, **extra: Any) -> dict[str, Any]:
        response = client.post("/api/search", json={"query": query, **extra})
        assert response.status_code == 200, response.text
        return response.json()

    lasagna = answer("tomato lasagna")  # "lasagna" is in no file
    assert lasagna["no_answer"] is True
    assert lasagna["results"][0]["name"] == "tomato_soup.md"  # still there, for the link
    assert answer("tomato basil")["no_answer"] is False  # every word is in the files
    # Judged on all the files, not only the type asked for.
    assert answer("tomato lasagna", types=["txt"])["no_answer"] is True


def test_without_a_measured_cutoff_search_never_says_no_answer(client: TestClient) -> None:
    response = client.post("/api/search", json={"query": "tomato lasagna"})
    assert response.json()["no_answer"] is False  # the fake model has no cut-off


def test_search_finds_a_photo_by_its_name(client: TestClient) -> None:
    photo = search(client, "holiday")[0]

    assert photo["name"] == "holiday.gif"
    assert photo["place"] == "name only"
    assert photo["chunk_id"] is None and photo["snippet"] == ""


def test_the_type_filter_keeps_only_those_extensions(client: TestClient) -> None:
    results = search(client, "tomato budget holiday", types=["MD"])

    assert [r["name"] for r in results] == ["tomato_soup.md"]


def test_one_search_kind_can_be_asked_for(client: TestClient) -> None:
    assert search(client, "holiday", mode="lexical")[0]["name"] == "holiday.gif"


@pytest.mark.parametrize(
    "body",
    [
        {"query": ""},
        {"query": "x" * 501},
        {"query": "x", "top": 0},
        {"query": "x", "top": MAX_TOP + 1},
        {"query": "x", "mode": "fuzzy"},
        {"query": "x", "unknown": 1},
    ],
)
def test_a_bad_search_request_is_refused_with_a_reason(
    client: TestClient, body: dict[str, Any]
) -> None:
    response = client.post("/api/search", json=body)

    assert response.status_code == 422
    assert response.json()["detail"]


def test_a_search_kind_that_needs_the_model_says_so_without_it(
    settings: Settings, opened: Opened
) -> None:
    with make_client(settings, opened, model=False) as client:
        semantic = client.post("/api/search", json={"query": "soup", "mode": "semantic"})
        lexical = client.post("/api/search", json={"query": "soup", "mode": "lexical"})

    assert semantic.status_code == 409
    assert "needs the model" in semantic.json()["detail"]
    assert lexical.status_code == 200


# --- files, preview, open, status ----------------------------------------------------------------


def test_file_info(client: TestClient, root: Path) -> None:
    file_id = search(client, "tomato")[0]["file_id"]

    info = client.get(f"/api/files/{file_id}").json()

    assert info["path"] == str(root / "home" / "tomato_soup.md")
    assert info["status"] == "indexed" and info["extension"] == "md"


def test_preview_shows_the_whole_passage_with_words_marked(client: TestClient) -> None:
    hit = search(client, "basil")[0]

    response = client.get(
        f"/api/files/{hit['file_id']}/preview", params={"chunk": hit["chunk_id"], "q": "basil"}
    )

    preview = response.json()
    assert "\n" in preview["text"]  # line breaks kept, unlike the one-line snippet
    assert [preview["text"][m["start"] : m["end"]] for m in preview["marks"]] == ["basil"]


def test_preview_of_another_file_s_passage_is_refused(client: TestClient) -> None:
    soup = search(client, "basil")[0]
    budget = search(client, "Thursday")[0]

    response = client.get(f"/api/files/{budget['file_id']}/preview?chunk={soup['chunk_id']}")

    assert response.status_code == 404


def test_open_opens_the_file_with_its_default_app(
    client: TestClient, opened: Opened, root: Path
) -> None:
    file_id = search(client, "tomato")[0]["file_id"]

    response = client.post(f"/api/files/{file_id}/open")

    assert response.status_code == 204
    assert opened.paths == [root / "home" / "tomato_soup.md"]


def test_a_file_outside_the_indexed_folders_is_never_opened(
    settings: Settings, opened: Opened, tmp_path: Path
) -> None:
    elsewhere = settings.model_copy(update={"index": IndexSettings(roots=[tmp_path])})
    with make_client(elsewhere, opened) as client:
        file_id = search(client, "tomato")[0]["file_id"]
        response = client.post(f"/api/files/{file_id}/open")

    assert response.status_code == 409
    assert opened.paths == []


def test_reveal_shows_the_file_in_its_folder(
    settings: Settings, opened: Opened, root: Path
) -> None:
    revealed = Opened()
    service = SearchService(settings, FakeEmbedder(64), opener=opened, revealer=revealed)
    with TestClient(create_app(service, token=TOKEN, port=PORT), base_url=BASE) as client:
        client.headers[TOKEN_HEADER] = TOKEN
        file_id = search(client, "tomato")[0]["file_id"]
        response = client.post(f"/api/files/{file_id}/reveal")
        elsewhere = client.post("/api/files/9999/reveal")

    assert response.status_code == 204
    assert revealed.paths == [root / "home" / "tomato_soup.md"]
    assert opened.paths == []
    assert elsewhere.status_code == 404


def test_a_program_is_shown_in_its_folder_and_not_started(
    settings: Settings, opened: Opened, root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def runs(path: Path) -> bool:
        return path.name == "tomato_soup.md"

    monkeypatch.setattr(programs, "runs", runs)
    revealed = Opened()
    service = SearchService(settings, FakeEmbedder(64), opener=opened, revealer=revealed)
    with TestClient(create_app(service, token=TOKEN, port=PORT), base_url=BASE) as client:
        client.headers[TOKEN_HEADER] = TOKEN
        file_id = search(client, "tomato")[0]["file_id"]
        page = client.post(f"/ui/open/{file_id}")
        api = client.post(f"/api/files/{file_id}/open")

    assert "shown in its folder" in page.text
    assert api.status_code == 204
    assert revealed.paths == [root / "home" / "tomato_soup.md"] * 2
    assert opened.paths == []


def test_unknown_files_are_404(client: TestClient) -> None:
    assert client.get("/api/files/9999").status_code == 404
    assert client.post("/api/files/9999/open").status_code == 404
    assert client.get(f"/api/files/{2**70}").status_code == 404  # more than SQLite can hold
    assert client.get(f"/ui/thumb/{2**70}").status_code == 404


def test_status_counts_the_index(client: TestClient) -> None:
    status = client.get("/api/status").json()

    assert status["files"]["indexed"] == 2
    assert status["files"]["name_only"] == 1
    assert status["model"] == "fake-embedder"
    assert status["search_mode"] == "hybrid"


def test_a_new_index_run_is_picked_up_without_a_restart(
    client: TestClient, settings: Settings, root: Path
) -> None:
    search(client, "soup")  # the search is now open, with the old vector index
    new = root / "lighthouse.txt"
    new.write_text("The lighthouse keeper logs every ship.", encoding="utf-8")
    try:
        build_index(root, settings)

        assert "lighthouse.txt" in [r["name"] for r in search(client, "lighthouse keeper")]
    finally:
        new.unlink()
        build_index(root, settings)  # back to the module's index for the other tests


def test_the_openapi_description_lists_every_endpoint(client: TestClient) -> None:
    spec = client.get("/api/openapi.json").json()

    assert set(spec["paths"]) >= {
        "/healthz",
        "/api/status",
        "/api/search",
        "/api/files/{file_id}",
        "/api/files/{file_id}/preview",
        "/api/files/{file_id}/open",
    }


def test_the_query_is_never_logged(client: TestClient, caplog: pytest.LogCaptureFixture) -> None:
    secret = f"my-private-query-{os.getpid()}"
    with caplog.at_level("DEBUG"):
        search(client, secret)

    assert secret not in caplog.text


def test_a_file_removed_during_a_search_is_left_out(settings: Settings, opened: Opened) -> None:
    """The worker can remove a file between the search and the lookup of its record (the
    watcher saw it renamed): the search still answers, without it."""
    service = SearchService(settings, FakeEmbedder(64), opener=opened)

    class Gone:
        def search(self, query: str, top: int) -> list[FileHit]:
            return [
                FileHit("C:/Users/me/Documents/renamed-a-moment-ago.txt", 1.0, 1, "line", 1, 1, "")
            ]

    try:
        found = service._filtered(Gone(), "anything", 10, ())  # pyright: ignore[reportPrivateUsage, reportArgumentType]
    finally:
        service.close()

    assert found == []
