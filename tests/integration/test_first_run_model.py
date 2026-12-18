"""A first run without the model (Phase 9, ADR-025): the app starts at once, search uses words
and file names, the page shows the model's download, indexing waits for it, and a failed
download offers "Try again". Through FastAPI's TestClient; the download processes are fakes
that the test lets go, and the model is the fake one."""

import html
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from deepsearch.api.app import create_app
from deepsearch.api.indexer import Indexer
from deepsearch.api.library import Library
from deepsearch.api.model_setup import ModelSetup
from deepsearch.api.security import TOKEN_COOKIE, TOKEN_HEADER
from deepsearch.api.service import SearchService
from deepsearch.core.config import IndexSettings, SearchSettings, Settings, StorageSettings
from deepsearch.ingest.pipeline import index_folders
from deepsearch.ingest.worker import Message
from deepsearch.models.fake import FakeEmbedder
from deepsearch.store.db import connect

PORT = 47617
TOKEN = "first-run-test-token"
BASE = f"http://127.0.0.1:{PORT}"
WAIT_SECONDS = 30.0
DIMS = 64


class FakeDownload:
    """A download process: sends ``progress`` lines, then waits for the test's gate, then sends
    ``done`` (or ``failed``)."""

    def __init__(self, *, fail: str | None = None) -> None:
        self.gate = threading.Event()
        self.fail = fail
        self.killed = threading.Event()

    def messages(self) -> Iterator[Message]:
        yield {"type": "progress", "done": 0, "total": 500_000_000, "received": 0}
        yield {"type": "progress", "done": 100_000_000, "total": 500_000_000, "received": 0}
        if not self.gate.wait(WAIT_SECONDS) or self.killed.is_set():
            return
        if self.fail is not None:
            yield {"type": "failed", "message": self.fail}
        else:
            yield {"type": "done"}

    def kill(self) -> None:
        self.killed.set()
        self.gate.set()

    def wait(self, timeout: float | None) -> bool:
        return True


@dataclass
class World:
    client: TestClient
    service: SearchService
    library: Library
    downloads: list[FakeDownload]
    docs: Path


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture
def docs(tmp_path: Path) -> Path:
    docs = tmp_path / "מסמכים"
    write(docs / "tomato_soup.md", "# Tomato soup\n\nSimmer tomatoes with basil.")
    write(docs / "budget-notes.txt", "The budget review moved to Thursday.")
    return docs.resolve()


def make_world(tmp_path: Path, docs: Path, downloads: list[FakeDownload]) -> World:
    settings = Settings(
        storage=StorageSettings(
            db_path=tmp_path / "index" / "deepsearch.db",
            vectors_path=tmp_path / "index" / "vectors.usearch",
        ),
        search=SearchSettings(mode="hybrid"),
    )
    service = SearchService(settings, None, opener=lambda _: None, model_coming=True)
    waiting = list(downloads)

    def start(settings: Settings, extra: Mapping[str, str]) -> FakeDownload:
        return waiting.pop(0)

    model = ModelSetup(
        lambda: service.settings,
        attach=service.attach_embedder,
        start_process=start,
        load=lambda settings: FakeEmbedder(DIMS),
        poll=0.02,
    )
    indexer = Indexer(
        settings=lambda: service.settings,
        embedder=lambda: FakeEmbedder(DIMS),
        wait_for_model=model.wait,
    )
    library = Library(service, indexer, tmp_path / "config" / "config.yaml", model)
    app = create_app(service, token=TOKEN, port=PORT, library=library)
    client = TestClient(app, base_url=BASE)
    client.cookies.set(TOKEN_COOKIE, TOKEN)
    return World(client, service, library, downloads, docs)


@pytest.fixture
def world(tmp_path: Path, docs: Path) -> Iterator[World]:
    world = make_world(tmp_path, docs, [FakeDownload()])
    with world.client:
        yield world
        shut_down(world)


def shut_down(world: World) -> None:
    world.library.quit(WAIT_SECONDS)
    portal = world.client.portal
    assert portal is not None
    portal.call(world.service.close)


def wait_for(condition: Callable[[], bool], what: str) -> None:
    deadline = time.monotonic() + WAIT_SECONDS
    while not condition():
        assert time.monotonic() < deadline, f"timed out waiting for {what}"
        time.sleep(0.02)


def text(page: str) -> str:
    return html.unescape(page)


def search(world: World, query: str) -> dict[str, object]:
    response = world.client.post(
        "/api/search", json={"query": query, "top": 20}, headers={TOKEN_HEADER: TOKEN}
    )
    assert response.status_code == 200, response.text
    answer = response.json()
    assert isinstance(answer, dict)
    return answer  # pyright: ignore[reportUnknownVariableType]


def names(answer: dict[str, object]) -> set[str]:
    results = answer["results"]
    assert isinstance(results, list)
    return {str(result["name"]) for result in results}  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]


def test_the_page_shows_the_download_and_indexing_waits_for_the_model(world: World) -> None:
    world.library.keep_up_to_date()  # the app's start: the download begins
    download = world.downloads[0]
    wait_for(lambda: world.library.progress().model_done == 100_000_000, "the first bytes")

    world.client.post("/ui/settings/folders", data={"path": str(world.docs)})

    footer = text(world.client.get("/ui/progress").text)
    assert "Downloading the search model · 20%" in footer
    panel = text(world.client.get("/ui/settings/indexing").text)
    assert "Downloading the search model (once): 100 of 500 MB" in panel
    assert 'max="500000000" value="100000000"' in panel
    assert "search finds files by their words and names" in panel
    assert world.library.indexer.progress().checked == 0  # the run waits for the model
    status = world.client.get("/api/status", headers={TOKEN_HEADER: TOKEN}).json()["indexing"]
    assert (status["state"], status["model_done"]) == ("model", 100_000_000)

    download.gate.set()  # the download ends

    wait_for(lambda: world.library.progress().state == "done", "the run to finish")
    answer = search(world, "tomato soup with basil")
    assert "tomato_soup.md" in names(answer)
    assert answer["meaning_pending"] is False


def test_search_uses_words_and_names_until_the_model_arrives(tmp_path: Path, docs: Path) -> None:
    world = make_world(tmp_path, docs, [FakeDownload()])
    # An index made before (the model's files were since removed from the cache).
    index_settings = world.service.settings.model_copy(
        update={"index": IndexSettings(roots=[docs])}
    )
    conn = connect(index_settings.storage.db_path)
    try:
        index_folders([docs], conn=conn, embedder=FakeEmbedder(DIMS), settings=index_settings)
    finally:
        conn.close()
    with world.client:
        answer = search(world, "Thursday")
        assert answer["meaning_pending"] is True
        assert "budget-notes.txt" in names(answer)
        piece = text(world.client.get("/ui/results", params={"q": "Thursday"}).text)
        assert "The search model is still downloading" in piece

        world.library.keep_up_to_date()
        world.downloads[0].gate.set()
        wait_for(lambda: not world.service.waiting_for_model, "the model")

        answer = search(world, "Thursday")
        assert answer["meaning_pending"] is False
        assert "budget-notes.txt" in names(answer)
        piece = text(world.client.get("/ui/results", params={"q": "Thursday"}).text)
        assert "still downloading" not in piece
        shut_down(world)


def test_a_failed_download_offers_try_again_which_recovers(tmp_path: Path, docs: Path) -> None:
    failing = [FakeDownload(fail="Could not download: no internet") for _ in range(2)]
    for download in failing:
        download.gate.set()
    world = make_world(tmp_path, docs, [*failing, FakeDownload()])
    with world.client:
        world.library.keep_up_to_date()
        wait_for(lambda: world.library.progress().state == "model_failed", "the failure")

        panel = text(world.client.get("/ui/settings/indexing").text)
        assert "Could not download: no internet" in panel
        assert 'hx-post="/ui/model/retry"' in panel and "Try again" in panel
        assert "Model download failed" in text(world.client.get("/ui/progress").text)

        world.client.post("/ui/model/retry")
        wait_for(lambda: world.library.progress().model_done > 0, "the new try")
        world.downloads[2].gate.set()

        wait_for(lambda: not world.service.waiting_for_model, "the model")
        assert world.library.progress().state != "model_failed"
        shut_down(world)


def test_quitting_ends_the_download(world: World) -> None:
    world.library.keep_up_to_date()
    wait_for(lambda: world.library.progress().model_done > 0, "the download")

    world.library.quit(WAIT_SECONDS)

    wait_for(world.downloads[0].killed.is_set, "the download to end")
    assert world.service.waiting_for_model
