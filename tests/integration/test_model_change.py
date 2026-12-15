"""A model change (ROADMAP Phase 6, ADR-023 step 9): search never breaks, and old and new vectors
never meet in one search.

The two models are the fake model under two names: vectors of the same size, but different, so a
search that read the old vectors with the new model would still run and give wrong scores. These
tests make sure it never does:

* right after the change, before the worker runs, search answers by words and names only;
* while every file is embedded again, meaning search finds only the files already redone, with
  exactly the scores a clean index of the new model gives them;
* at the end, search answers exactly as on a clean index of the new model;
* a run killed in the middle of the rebuild is finished by the next one.
"""

import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest
from crash_child import DIED, DIMS, child, file_path, settings_for, text_for, write
from fastapi.testclient import TestClient

from deepsearch.api.app import create_app
from deepsearch.api.schemas import Rebuild, SearchRequest
from deepsearch.api.security import TOKEN_COOKIE
from deepsearch.api.service import SearchService
from deepsearch.cli import doctor
from deepsearch.cli.doctor import Status
from deepsearch.core.config import IndexSettings, Settings
from deepsearch.ingest.pipeline import IndexingStopped, IndexReport, index_folders
from deepsearch.models.fake import FakeEmbedder
from deepsearch.search.hybrid import MEANING
from deepsearch.search.semantic import SemanticSearch
from deepsearch.store import catalog
from deepsearch.store.db import connect

NEW_MODEL = "fake-embedder-new"
FILES = 12
QUERIES = ["apricot basil cedar", "lantern meadow nutmeg", "willow yarrow zinnia", "granite"]
PORT = 47616
TOKEN = "model-change-token"


def old() -> FakeEmbedder:
    return FakeEmbedder(DIMS)


def new() -> FakeEmbedder:
    return FakeEmbedder(DIMS, name=NEW_MODEL)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    folder = tmp_path / "מסמכים"
    for i in range(FILES):
        write(file_path(folder, i), text_for(i, 120 if i % 4 == 0 else 25))
    return folder


@pytest.fixture
def settings(root: Path, tmp_path: Path) -> Settings:
    settings = settings_for(tmp_path / "נתונים")
    return settings.model_copy(update={"index": IndexSettings(roots=[root])})


@pytest.fixture
def conn(settings: Settings, root: Path) -> Iterator[sqlite3.Connection]:
    """An index built with the old model."""
    connection = connect(settings.storage.db_path)
    index_folders([root], conn=connection, embedder=old(), settings=settings)
    yield connection
    connection.close()


def statuses(conn: sqlite3.Connection) -> dict[str, str]:
    return dict(conn.execute("SELECT path, status FROM files").fetchall())


def meaning(search: SemanticSearch) -> list[list[tuple[str, float]]]:
    return [
        [(hit.path, round(hit.score, 5)) for hit in search.search(query, top=FILES)]
        for query in QUERIES
    ]


def clean_meaning(root: Path, tmp_path: Path) -> list[list[tuple[str, float]]]:
    """Meaning search on the same folder indexed with the new model from scratch."""
    settings = settings_for(tmp_path / "clean")
    conn = connect(settings.storage.db_path)
    try:
        index_folders([root], conn=conn, embedder=new(), settings=settings)
        return meaning(SemanticSearch.open(conn, new(), settings))
    finally:
        conn.close()


def rebuild_stopped_after(
    conn: sqlite3.Connection, root: Path, settings: Settings, files: int
) -> None:
    """Start embedding every file with the new model, and stop after ``files`` (the work so far
    is saved, as when the app quits)."""
    embedded = 0

    def count(_: Path, __: IndexReport) -> None:
        nonlocal embedded
        embedded += 1

    with pytest.raises(IndexingStopped):
        index_folders(
            [root],
            conn=conn,
            embedder=new(),
            settings=settings,
            on_embedded=count,
            should_stop=lambda: embedded >= files,
        )


# --- right after the change ---------------------------------------------------------------------


def test_right_after_the_change_search_answers_by_words_and_names_only(
    conn: sqlite3.Connection, settings: Settings
) -> None:
    service = SearchService(settings, new())

    answer = service.search(SearchRequest(query="apricot basil cedar", top=10))

    assert answer.results, "search must keep working"
    assert all(MEANING not in result.matched_by for result in answer.results)
    assert service.status().rebuild == Rebuild(reason="model", covered=0, total=FILES)
    service.close()


def test_the_old_models_vectors_are_never_searched_with_the_new_model(
    conn: sqlite3.Connection, settings: Settings
) -> None:
    assert settings.storage.vectors_path.exists()  # the old vectors, of the same size

    search = SemanticSearch.open(conn, new(), settings, strict=False)

    assert search.waiting_for_model
    assert search.search("apricot basil cedar") == []


def test_the_search_page_says_meaning_search_is_catching_up(
    conn: sqlite3.Connection, settings: Settings
) -> None:
    service = SearchService(settings, new())
    app = create_app(service, token=TOKEN, port=PORT)
    with TestClient(app, base_url=f"http://127.0.0.1:{PORT}") as browser:
        browser.cookies.set(TOKEN_COOKIE, TOKEN)
        page = browser.get("/ui/results", params={"q": "apricot"})

    assert page.status_code == 200
    assert "Updating for the new model" in page.text
    assert f"covers 0 of {FILES} files" in page.text
    assert "Best matches" in page.text


# --- while every file is embedded again ---------------------------------------------------------


def test_mid_rebuild_meaning_search_finds_only_the_files_redone(
    conn: sqlite3.Connection, root: Path, settings: Settings, tmp_path: Path
) -> None:
    waiting = SemanticSearch.open(conn, new(), settings, strict=False)  # opened before the run
    rebuild_stopped_after(conn, root, settings, files=4)

    redone = {path for path, status in statuses(conn).items() if status == "indexed"}
    assert 0 < len(redone) < FILES
    assert catalog.rebuild_reason(conn) == "model"
    found = meaning(waiting)
    assert any(found)
    for hits, clean in zip(found, clean_meaning(root, tmp_path), strict=True):
        for path, score in hits:
            assert path in redone
            assert score == dict(clean)[path]  # the new model's vector, not the old one
    assert not waiting.waiting_for_model


def test_mid_rebuild_the_status_counts_the_files_redone(
    conn: sqlite3.Connection, root: Path, settings: Settings
) -> None:
    rebuild_stopped_after(conn, root, settings, files=4)
    service = SearchService(settings, new())

    rebuild = service.status().rebuild

    redone = sum(status == "indexed" for status in statuses(conn).values())
    assert rebuild == Rebuild(reason="model", covered=redone, total=FILES)
    service.close()


def test_at_the_end_search_answers_as_a_clean_index_of_the_new_model(
    conn: sqlite3.Connection, root: Path, settings: Settings, tmp_path: Path
) -> None:
    waiting = SemanticSearch.open(conn, new(), settings, strict=False)
    rebuild_stopped_after(conn, root, settings, files=4)

    index_folders([root], conn=conn, embedder=new(), settings=settings)

    expected = clean_meaning(root, tmp_path)
    assert meaning(waiting) == expected  # the search open all along
    assert meaning(SemanticSearch.open(conn, new(), settings)) == expected
    assert set(statuses(conn).values()) == {"indexed"}
    assert catalog.rebuild_reason(conn) is None
    service = SearchService(settings, new())
    assert service.status().rebuild is None
    service.close()


# --- a kill in the middle of the rebuild ----------------------------------------------------------


def test_a_rebuild_killed_midway_is_finished_by_the_next_run(root: Path, tmp_path: Path) -> None:
    data = tmp_path / "נתונים"
    settings = settings_for(data)
    assert child(root, data) == 0  # the old model

    assert child(root, data, model=NEW_MODEL, die_at="embedding", after=3) == DIED

    conn = connect(settings.storage.db_path)
    try:
        assert catalog.rebuild_reason(conn) == "model"
        redone = {path for path, status in statuses(conn).items() if status == "indexed"}
        waiting = SemanticSearch.open(conn, new(), settings, strict=False)
        found = {path for hits in meaning(waiting) for path, _ in hits}
        assert found <= redone  # never a file with only old vectors
    finally:
        conn.close()

    assert child(root, data, model=NEW_MODEL) == 0

    checks = doctor.index_checks(settings)
    assert [check.status for check in checks] == [Status.OK, Status.OK], checks
    conn = connect(settings.storage.db_path)
    try:
        assert set(statuses(conn).values()) == {"indexed"}
        assert catalog.rebuild_reason(conn) is None
        expected = clean_meaning(root, tmp_path)
        assert meaning(SemanticSearch.open(conn, new(), settings)) == expected
    finally:
        conn.close()
