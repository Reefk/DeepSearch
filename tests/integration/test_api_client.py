"""The CLI's client against a real running service (uvicorn in a background thread): it finds the
service through service.json, and uses it only when it is up, has this start's token and searches
the same index."""

import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
import uvicorn

from deepsearch.api import service_file
from deepsearch.api.app import create_app
from deepsearch.api.client import ServiceClient, find_service
from deepsearch.api.service import SearchService
from deepsearch.core.config import IndexSettings, SearchSettings, Settings, StorageSettings
from deepsearch.ingest.pipeline import index_folders
from deepsearch.models.fake import FakeEmbedder
from deepsearch.store.db import connect

TOKEN = "client-test-token"


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture(scope="module")
def settings(tmp_path_factory: pytest.TempPathFactory) -> Settings:
    root = tmp_path_factory.mktemp("docs")
    (root / "tomato_soup.md").write_text("Simmer tomatoes with basil.", encoding="utf-8")
    (root / "budget.txt").write_text("The budget review moved to Thursday.", encoding="utf-8")
    data = tmp_path_factory.mktemp("index")
    settings = Settings(
        index=IndexSettings(roots=[root]),
        storage=StorageSettings(db_path=data / "index.db", vectors_path=data / "vectors.usearch"),
        search=SearchSettings(mode="hybrid"),
    )
    conn = connect(settings.storage.db_path)
    try:
        index_folders([root], conn=conn, embedder=FakeEmbedder(64), settings=settings)
    finally:
        conn.close()
    return settings


@pytest.fixture(scope="module")
def running(settings: Settings) -> Iterator[int]:
    """A real service on a free port, until the module's tests are done."""
    port = free_port()
    service = SearchService(settings, FakeEmbedder(64))
    config = uvicorn.Config(
        create_app(service, token=TOKEN, port=port),
        host="127.0.0.1",
        port=port,
        access_log=False,
        log_level="warning",
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        assert time.monotonic() < deadline, "the service didn't start"
        time.sleep(0.05)
    yield port
    server.should_exit = True
    thread.join(timeout=10)


def test_the_client_finds_the_service_and_searches_through_it(
    running: int, settings: Settings
) -> None:
    service_file.write(running, TOKEN)

    client = find_service(settings.storage.db_path)

    assert client is not None
    results = client.search("Thursday", top=3, mode="lexical")
    assert results[0].name == "budget.txt"
    assert results[0].snippet and results[0].marks


def test_a_service_on_another_index_is_not_used(running: int, tmp_path: Path) -> None:
    service_file.write(running, TOKEN)

    assert find_service(tmp_path / "another.db") is None


def test_a_record_left_by_a_stopped_service_is_ignored(settings: Settings) -> None:
    service_file.write(free_port(), TOKEN)  # nothing listens there

    started = time.monotonic()
    assert find_service(settings.storage.db_path) is None
    assert time.monotonic() - started < 3  # a quick answer, not a long wait


def test_a_service_with_another_token_is_not_used(running: int, settings: Settings) -> None:
    service_file.write(running, "an-older-token")

    assert find_service(settings.storage.db_path) is None


def test_no_record_means_no_service(settings: Settings) -> None:
    assert find_service(settings.storage.db_path) is None


def test_health_is_quick_and_needs_no_token(running: int) -> None:
    assert ServiceClient(running, "any-token").healthy()


def test_a_proxy_never_sees_the_searches_or_the_token(
    running: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    with socket.create_server(("127.0.0.1", 0)) as proxy:
        proxy.setblocking(False)
        for name in ("http_proxy", "HTTP_PROXY", "all_proxy"):
            monkeypatch.setenv(name, f"http://127.0.0.1:{proxy.getsockname()[1]}")
        for name in ("no_proxy", "NO_PROXY"):
            monkeypatch.delenv(name, raising=False)

        assert ServiceClient(running, TOKEN).search("Thursday", mode="lexical")

        with pytest.raises(BlockingIOError):  # nobody connected
            proxy.accept()
