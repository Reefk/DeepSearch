"""The real page of a PDF in the preview, and when the preview keeps to the text."""

import os
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from deepsearch.api import service as service_module
from deepsearch.api.app import create_app
from deepsearch.api.security import TOKEN_COOKIE, TOKEN_HEADER
from deepsearch.api.service import SearchService
from deepsearch.core.config import IndexSettings, SearchSettings, Settings, StorageSettings
from deepsearch.ingest.fs import FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS
from deepsearch.ingest.pipeline import index_folders
from deepsearch.models.fake import FakeEmbedder
from deepsearch.store.db import connect
from deepsearch.ui import pages

TOKEN = "test-token"
PORT = 8765
CORPUS = Path(__file__).parents[1] / "fixtures" / "corpus"


@pytest.fixture
def root(tmp_path: Path) -> Path:
    root = tmp_path / "מסמכים"
    root.mkdir()
    shutil.copy2(next((CORPUS / "en").rglob("home-insurance-policy.pdf")), root / "policy.pdf")
    (root / "note.md").write_text("the subsidence note", encoding="utf-8")
    return root


@pytest.fixture
def client(root: Path, tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(
        index=IndexSettings(roots=[root]),
        storage=StorageSettings(db_path=tmp_path / "i.db", vectors_path=tmp_path / "v.index"),
        search=SearchSettings(mode="lexical"),
    )
    conn = connect(settings.storage.db_path)
    try:
        index_folders([root], conn=conn, embedder=FakeEmbedder(64), settings=settings)
    finally:
        conn.close()
    app = create_app(SearchService(settings, FakeEmbedder(64)), token=TOKEN, port=PORT)
    base = f"http://127.0.0.1:{PORT}"
    with TestClient(app, base_url=base, headers={TOKEN_HEADER: TOKEN}) as client:
        client.cookies.set(TOKEN_COOKIE, TOKEN)
        yield client


def find(client: TestClient, name: str) -> dict[str, Any]:
    results = client.post("/api/search", json={"query": "subsidence"}).json()["results"]
    return next(result for result in results if result["name"] == name)


def pieces(client: TestClient, name: str) -> tuple[str, int]:
    """The preview of a file, and the status of its page's picture."""
    found = find(client, name)
    params = {"chunk": found["chunk_id"], "q": "subsidence"}
    preview = client.get(f"/ui/preview/{found['file_id']}", params=params).text
    return preview, client.get(f"/ui/page/{found['file_id']}", params=params).status_code


def test_a_pdf_shows_its_page_and_the_text(client: TestClient) -> None:
    found = find(client, "policy.pdf")
    params = {"chunk": found["chunk_id"], "q": "subsidence"}

    preview = client.get(f"/ui/preview/{found['file_id']}", params=params).text
    picture = client.get(f"/ui/page/{found['file_id']}", params=params)

    assert 'class="page-picture"' in preview
    assert "<mark>subsidence</mark>" in preview
    assert picture.status_code == 200
    assert picture.headers["content-type"] == "image/jpeg"
    assert picture.content.startswith(b"\xff\xd8")


def test_another_kind_of_file_has_only_its_text(client: TestClient) -> None:
    preview, status = pieces(client, "note.md")

    assert "page-picture" not in preview
    assert status == 404


def test_a_file_only_in_the_cloud_is_never_read(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def in_the_cloud(facts: os.stat_result) -> int:
        return FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS

    def read(*args: object) -> bytes:
        raise AssertionError("reading this file would download it")

    monkeypatch.setattr(service_module, "file_attributes", in_the_cloud)
    monkeypatch.setattr(pages, "draw_page", read)
    preview, status = pieces(client, "policy.pdf")

    assert "page-picture" not in preview
    assert "<mark>subsidence</mark>" in preview
    assert status == 404


def test_a_file_changed_since_it_was_indexed_keeps_to_the_text(
    client: TestClient, root: Path
) -> None:
    os.utime(root / "policy.pdf", (1, 1))

    preview, status = pieces(client, "policy.pdf")

    assert "page-picture" not in preview
    assert status == 404


def test_a_deleted_file_keeps_to_the_text(client: TestClient, root: Path) -> None:
    (root / "policy.pdf").unlink()

    preview, status = pieces(client, "policy.pdf")

    assert "page-picture" not in preview
    assert "<mark>subsidence</mark>" in preview
    assert status == 404


def test_a_page_needs_the_token_and_a_passage_of_that_file(client: TestClient) -> None:
    pdf, note = find(client, "policy.pdf"), find(client, "note.md")
    other = client.get(f"/ui/page/{pdf['file_id']}", params={"chunk": note["chunk_id"]})
    assert other.status_code == 404
    assert client.get("/ui/page/99999", params={"chunk": 1}).status_code == 404

    client.cookies.clear()
    del client.headers[TOKEN_HEADER]
    page = client.get(f"/ui/page/{pdf['file_id']}", params={"chunk": pdf["chunk_id"]})
    assert page.status_code == 401
