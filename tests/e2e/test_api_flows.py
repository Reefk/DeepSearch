"""The local service's API end to end over a real socket: uvicorn on its own thread (as in the
desktop app), httpx as the client, through every flow a user goes through, from an empty index:
add a folder, index it, search, read a file and its passage, open it, skip a folder, stop, delete
the index. Plus the guards: the token and the ``Host`` header.

Search is by words and names (the fake model's "meaning" is noise); nothing is downloaded, and
nothing is really opened (the service gets recorders).
"""

import socket
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import httpx
import pytest

from deepsearch.api.app import create_app
from deepsearch.api.indexer import Indexer
from deepsearch.api.library import Library
from deepsearch.api.security import TOKEN_HEADER
from deepsearch.api.service import SearchService
from deepsearch.core.config import SearchSettings, Settings, StorageSettings
from deepsearch.desktop.app import BackgroundServer
from deepsearch.models.fake import FakeEmbedder

TOKEN = "api-flow-token"
DIMS = 64
RUN_TIMEOUT = 60.0


@dataclass
class Service:
    client: httpx.Client
    port: int
    docs: Path
    config_file: Path
    opened: list[Path] = field(default_factory=list[Path])
    revealed: list[Path] = field(default_factory=list[Path])


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture
def service(tmp_path: Path) -> Iterator[Service]:
    docs = (tmp_path / "מסמכים").resolve()  # a Hebrew folder name
    write(docs / "kitchen" / "tomato_soup.md", "# Tomato soup\n\nSimmer tomatoes with basil.")
    write(docs / "budget-notes.txt", "The budget review moved to Thursday.")
    write(docs / "private" / "diary.txt", "Dear diary, the tomato harvest was small.")
    settings = Settings(
        storage=StorageSettings(
            db_path=tmp_path / "index" / "deepsearch.db",
            vectors_path=tmp_path / "index" / "vectors.usearch",
        ),
        search=SearchSettings(mode="lexical"),
    )
    opened: list[Path] = []
    revealed: list[Path] = []
    search = SearchService(
        settings, FakeEmbedder(DIMS), opener=opened.append, revealer=revealed.append
    )
    indexer = Indexer(settings=lambda: search.settings, embedder=lambda: FakeEmbedder(DIMS))
    config_file = tmp_path / "config" / "config.yaml"
    library = Library(search, indexer, config_file)
    port = free_port()

    def stopped() -> None:  # on the server's thread, which owns the service's connection
        library.stop(10)
        search.close()

    server = BackgroundServer(
        create_app(search, token=TOKEN, port=port, library=library), port, stopped
    )
    server.start()
    client = httpx.Client(
        base_url=f"http://127.0.0.1:{port}", headers={TOKEN_HEADER: TOKEN}, timeout=10
    )
    try:
        yield Service(client, port, docs, config_file, opened, revealed)
    finally:
        client.close()
        server.stop()


def run_index(client: httpx.Client) -> dict[str, object]:
    """Start an indexing run and wait for it to end; returns its final state."""
    assert client.post("/api/index").status_code == 200
    deadline = time.monotonic() + RUN_TIMEOUT
    while time.monotonic() < deadline:
        answer = client.get("/api/status")
        assert answer.status_code == 200, f"{answer.status_code}: {answer.text}"
        indexing = answer.json()["indexing"]
        if indexing is not None and indexing["state"] not in ("running", "stopping"):
            return indexing
        time.sleep(0.05)
    raise AssertionError("the indexing run didn't end")


def names(client: httpx.Client, query: str, **extra: object) -> list[str]:
    answer = client.post("/api/search", json={"query": query, **extra})
    assert answer.status_code == 200, answer.text
    return [result["name"] for result in answer.json()["results"]]


def test_a_user_goes_from_an_empty_index_to_an_opened_file_and_back(service: Service) -> None:
    client, docs = service.client, service.docs
    assert client.get("/api/folders").json()["roots"] == []

    # Add a folder; it is saved to config.yaml.
    assert client.post("/api/folders", json={"path": str(docs)}).status_code == 200
    assert client.get("/api/folders").json()["roots"] == [str(docs)]
    assert str(docs) in service.config_file.read_text(encoding="utf-8")

    # Index it.
    run = run_index(client)
    assert run["state"] == "done" and run["failed"] == 0, run
    status = client.get("/api/status").json()
    assert status["files"]["indexed"] == 3
    assert status["search_mode"] == "lexical"

    # Search; then filter by a type nothing has.
    assert names(client, "tomato")[0] == "tomato_soup.md"
    assert names(client, "tomato", types=["pdf"]) == []

    # Read the best file and its passage, with the words marked.
    best = client.post("/api/search", json={"query": "basil"}).json()["results"][0]
    info = client.get(f"/api/files/{best['file_id']}").json()
    assert info["name"] == "tomato_soup.md" and info["status"] == "indexed"
    preview = client.get(
        f"/api/files/{best['file_id']}/preview", params={"chunk": best["chunk_id"], "q": "basil"}
    ).json()
    assert "basil" in preview["text"]
    assert [preview["text"][m["start"] : m["end"]].lower() for m in preview["marks"]] == ["basil"]

    # Open it, and show it in its folder.
    assert client.post(f"/api/files/{best['file_id']}/open").status_code == 204
    assert client.post(f"/api/files/{best['file_id']}/reveal").status_code == 204
    assert service.opened == [docs / "kitchen" / "tomato_soup.md"]
    assert service.revealed == [docs / "kitchen" / "tomato_soup.md"]

    # Skip a private folder: after the next run its file is gone from search.
    private = str(docs / "private")
    assert client.post("/api/folders/exclude", json={"path": private}).status_code == 200
    assert run_index(client)["state"] == "done"
    assert "diary.txt" not in names(client, "tomato")
    assert client.post("/api/folders/include", json={"path": private}).status_code == 200
    assert run_index(client)["state"] == "done"
    assert "diary.txt" in names(client, "tomato")

    # Stop when nothing runs is harmless; then delete the index.
    assert client.post("/api/index/stop").status_code == 200
    assert client.delete("/api/index").status_code == 200
    assert sum(client.get("/api/status").json()["files"].values()) == 0
    assert (docs / "kitchen" / "tomato_soup.md").exists()  # the user's files stay

    # Remove the folder too.
    assert client.post("/api/folders/remove", json={"path": str(docs)}).status_code == 200
    assert client.get("/api/folders").json()["roots"] == []


def test_without_the_token_or_from_another_host_the_service_refuses(service: Service) -> None:
    base = f"http://127.0.0.1:{service.port}"
    assert httpx.get(f"{base}/healthz").status_code == 200  # the only open door

    no_token = httpx.post(f"{base}/api/search", json={"query": "tomato"})
    assert no_token.status_code == 401

    other_host = httpx.get(
        f"{base}/api/status", headers={TOKEN_HEADER: TOKEN, "Host": "evil.example:80"}
    )
    assert other_host.status_code == 403
