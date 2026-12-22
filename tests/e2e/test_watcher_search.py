"""Phase 6 acceptance (ADR-023 step 5): with the service running, a file saved in an indexed
folder is found by search within 10 seconds, with nobody pressing Update. Also changed, renamed
and deleted files. Real server over a socket, real folder events, the default settle time and
the worker that waits between runs; the fake model (the real one: test_worker_indexing.py)."""

import socket
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest

from deepsearch.api.app import create_app
from deepsearch.api.indexer import Indexer
from deepsearch.api.library import Library
from deepsearch.api.security import TOKEN_HEADER
from deepsearch.api.service import SearchService
from deepsearch.core.config import (
    SearchSettings,
    Settings,
    StorageSettings,
    VectorIndexSettings,
)
from deepsearch.desktop.app import BackgroundServer
from deepsearch.models.fake import FakeEmbedder
from deepsearch.store import delta
from deepsearch.store.vectors import load_index

TOKEN = "watcher-token"
DIMS = 64
WITHIN = 10.0
"""The acceptance bound: seconds from saving a file to finding it."""
FAR_AWAY = 3600.0
"""The start-up check, out of the way: these tests are about the watcher."""


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def run_index(client: httpx.Client) -> str:
    """Index the folders and wait for the end: the run's last state."""
    assert client.post("/api/index").status_code == 200
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        indexing = client.get("/api/status").json()["indexing"]
        if indexing is not None and indexing["state"] not in ("running", "stopping"):
            return str(indexing["state"])
        time.sleep(0.05)
    raise AssertionError("the indexing run didn't end")


@dataclass
class Running:
    client: httpx.Client
    docs: Path
    vectors: Path


@pytest.fixture
def running(tmp_path: Path) -> Iterator[Running]:
    docs = (tmp_path / "מסמכים").resolve()
    write(docs / "kitchen" / "tomato_soup.md", "# Tomato soup\n\nSimmer tomatoes with basil.")
    settings = Settings(
        storage=StorageSettings(
            db_path=tmp_path / "index" / "deepsearch.db",
            vectors_path=tmp_path / "index" / "vectors.usearch",
        ),
        search=SearchSettings(mode="lexical"),
        # The index holds one file: the next one alone is far past the default 5%, and the run
        # that passes it merges before it ends. These tests watch the changes file instead.
        vector_index=VectorIndexSettings(delta_merge_percent=1000),
    )
    search = SearchService(settings, FakeEmbedder(DIMS))
    indexer = Indexer(settings=lambda: search.settings, embedder=lambda: FakeEmbedder(DIMS))
    library = Library(search, indexer, tmp_path / "config" / "config.yaml")
    port = free_port()

    def stopped() -> None:
        library.quit(10)
        search.close()

    server = BackgroundServer(
        create_app(search, token=TOKEN, port=port, library=library), port, stopped
    )
    server.start()
    client = httpx.Client(
        base_url=f"http://127.0.0.1:{port}", headers={TOKEN_HEADER: TOKEN}, timeout=10
    )
    try:
        assert client.post("/api/folders", json={"path": str(docs)}).status_code == 200
        assert run_index(client) == "done"
        library.keep_up_to_date(first_check_after=FAR_AWAY)
        time.sleep(0.5)  # the system needs a moment before it reports changes
        yield Running(client, docs, settings.storage.vectors_path)
    finally:
        client.close()
        server.stop()


def names(client: httpx.Client, query: str) -> list[str]:
    answer = client.post("/api/search", json={"query": query})
    if answer.status_code == 409:  # nothing indexed yet
        return []
    assert answer.status_code == 200, answer.text
    return [result["name"] for result in answer.json()["results"]]


def seconds_until(client: httpx.Client, query: str, found: bool, name: str) -> float:
    """Seconds until ``name`` is (or, with ``found`` false, is no longer) among the results."""
    start = time.monotonic()
    while (name in names(client, query)) != found:
        elapsed = time.monotonic() - start
        if elapsed > WITHIN:
            pytest.fail(f"{name} {'not found' if found else 'still found'} after {elapsed:.1f} s")
        time.sleep(0.1)
    return time.monotonic() - start


def test_a_saved_file_is_found_within_ten_seconds(running: Running) -> None:
    client, docs = running.client, running.docs

    write(docs / "garden" / "plan.md", "# Garden\n\nPlant the zucchini in April.")
    seconds_until(client, "zucchini", True, "plan.md")

    write(docs / "garden" / "plan.md", "# Garden\n\nPlant the pumpkins in May.")
    seconds_until(client, "pumpkins", True, "plan.md")
    seconds_until(client, "zucchini", False, "plan.md")

    (docs / "garden" / "plan.md").rename(docs / "garden" / "spring.md")
    seconds_until(client, "pumpkins", True, "spring.md")
    seconds_until(client, "pumpkins", False, "plan.md")

    (docs / "garden" / "spring.md").unlink()
    seconds_until(client, "pumpkins", False, "spring.md")


def test_files_copied_in_with_a_folder_are_found(running: Running) -> None:
    client, docs = running.client, running.docs
    outside = docs.parent / "elsewhere" / "recipes"
    write(outside / "bread.txt", "Knead the sourdough twice.")

    outside.rename(docs / "recipes")  # a folder moved in: no event for the files inside

    seconds_until(client, "sourdough", True, "bread.txt")


def test_a_temporary_file_is_never_found(running: Running) -> None:
    client, docs = running.client, running.docs
    write(docs / "~$lockfile.txt", "Office keeps a quince lock here.")
    write(docs / "kept.txt", "A quince tart.")

    seconds_until(client, "quince", True, "kept.txt")
    assert "~$lockfile.txt" not in names(client, "quince")


def test_a_saved_file_leaves_the_big_vector_file_alone(running: Running) -> None:
    """ADR-023 step 7: the watcher's runs append their vectors to the small changes file; the
    whole index file is written again only at a merge (5% of its size, or once a day)."""
    client, docs, vectors = running.client, running.docs, running.vectors
    index_file = vectors.read_bytes()
    before = len(load_index(vectors, dims=DIMS))

    write(docs / "garden" / "plan.md", "# Garden\n\nPlant the zucchini in April.")
    seconds_until(client, "zucchini", True, "plan.md")  # found by its words first
    start = time.monotonic()
    while len(delta.open_index(vectors, dims=DIMS)[0]) == before:  # then its vectors are saved
        assert time.monotonic() - start < WITHIN, "the new file's vectors were never saved"
        time.sleep(0.1)

    assert vectors.read_bytes() == index_file
    assert delta.delta_path(vectors).exists()  # the vectors went here instead
