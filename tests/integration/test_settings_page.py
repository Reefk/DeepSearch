"""The Settings panel and its JSON twin (Phase 4 task 6): adding and removing folders, skipping a
folder, background indexing that search sees when it ends, deleting the index, and the folder
dialog of the desktop window. Through FastAPI's TestClient with the fake model; every test starts
with nothing indexed, like a first run."""

import html
import shutil
import sqlite3
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient
from huggingface_hub import constants
from model_cache import add_model

from deepsearch import __version__
from deepsearch.api.app import create_app
from deepsearch.api.indexer import Indexer, Progress
from deepsearch.api.library import Library
from deepsearch.api.reachable import Reachability
from deepsearch.api.security import TOKEN_COOKIE, TOKEN_HEADER
from deepsearch.api.service import SearchService
from deepsearch.core.config import SearchSettings, Settings, StorageSettings
from deepsearch.ingest.worker import WorkerThread
from deepsearch.mcp import extension
from deepsearch.models import installed
from deepsearch.models.fake import FakeEmbedder
from deepsearch.models.registry import get_model
from deepsearch.store import maintenance
from deepsearch.store.run_lock import run_lock

PORT = 47616
TOKEN = "settings-test-token"
BASE = f"http://127.0.0.1:{PORT}"
WAIT_SECONDS = 30.0


@dataclass
class World:
    client: TestClient
    library: Library
    service: SearchService
    docs: Path
    config_file: Path


class FakeWindow:
    """The desktop window: its folder dialog answers with ``chosen``."""

    def __init__(self) -> None:
        self.chosen: str | None = None
        self.hidden = 0
        self.taskbar = True

    def close(self) -> None:
        pass

    def hide(self) -> None:
        self.hidden += 1

    def pick_folder(self) -> str | None:
        return self.chosen

    def set_taskbar(self, on: bool) -> None:
        self.taskbar = on

    autostart: bool | None = False
    refuses = ""

    def set_autostart(self, on: bool) -> None:
        if self.refuses:
            raise OSError(self.refuses)
        self.autostart = on

    full_screen = False

    def toggle_full_screen(self) -> bool:
        self.full_screen = not self.full_screen
        return self.full_screen


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture
def docs(tmp_path: Path) -> Path:
    docs = tmp_path / "מסמכים"  # a Hebrew folder name
    write(docs / "kitchen" / "tomato_soup.md", "# Tomato soup\n\nSimmer tomatoes with basil.")
    write(docs / "budget-notes.txt", "The budget review moved to Thursday.")
    write(docs / "private" / "diary.txt", "Dear diary, the soup was too salty today.")
    return docs.resolve()


@pytest.fixture(autouse=True)
def cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An empty model cache of the test's own: the real one is shared with other programs."""
    cache = tmp_path / "hub"
    cache.mkdir()
    monkeypatch.setattr(constants, "HF_HUB_CACHE", str(cache))
    return cache


def make_world(tmp_path: Path, docs: Path, window: FakeWindow | None = None) -> World:
    settings = Settings(
        storage=StorageSettings(
            db_path=tmp_path / "index" / "deepsearch.db",
            vectors_path=tmp_path / "index" / "vectors.usearch",
        ),
        search=SearchSettings(mode="hybrid"),
    )
    # ttl=0: a folder unplugged in a test counts at once (the app keeps an answer 5 s).
    reach = Reachability(ttl=0)
    service = SearchService(settings, FakeEmbedder(64), opener=lambda _: None, reachability=reach)
    indexer = Indexer(settings=lambda: service.settings, embedder=lambda: FakeEmbedder(64))
    config_file = tmp_path / "config" / "config.yaml"
    library = Library(service, indexer, config_file)
    app = create_app(service, token=TOKEN, port=PORT, window=window, library=library)
    client = TestClient(app, base_url=BASE)
    client.cookies.set(TOKEN_COOKIE, TOKEN)
    return World(client, library, service, docs, config_file)


@pytest.fixture
def world(tmp_path: Path, docs: Path) -> Iterator[World]:
    world = make_world(tmp_path, docs)
    with world.client:
        yield world
        shut_down(world)


def shut_down(world: World) -> None:
    """No indexing thread outlives its test; the database closes on the thread that serves
    requests (SQLite connections stay on their thread), as the app does when it stops."""
    world.library.stop(WAIT_SECONDS)
    portal = world.client.portal
    assert portal is not None
    portal.call(world.service.close)


def text(page: str) -> str:
    """The page as the user reads it (``&#39;`` back to an apostrophe)."""
    return html.unescape(page)


def wait_until_done(world: World) -> str:
    deadline = time.monotonic() + WAIT_SECONDS
    while world.library.indexer.progress().active:
        assert time.monotonic() < deadline, "indexing didn't finish"
        time.sleep(0.05)
    return world.library.indexer.progress().state


def names_found(world: World, query: str) -> set[str]:
    response = world.client.post(
        "/api/search", json={"query": query, "top": 20}, headers={TOKEN_HEADER: TOKEN}
    )
    assert response.status_code == 200, response.text
    return {result["name"] for result in response.json()["results"]}


def saved(world: World) -> dict[str, object]:
    data = yaml.safe_load(world.config_file.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    index = data["index"]  # pyright: ignore[reportUnknownVariableType]
    assert isinstance(index, dict)
    return {str(k): v for k, v in index.items()}  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]


# --- the page -------------------------------------------------------------------------------------


def test_a_first_run_opens_settings_and_says_how_to_start(world: World) -> None:
    page = world.client.get("/").text

    assert 'data-first-run="1"' in page
    assert 'id="gear"' in page
    assert "Nothing is indexed yet" in page
    panel = world.client.get("/ui/settings").text
    assert "No folders yet" in panel
    assert "Browse" not in panel  # a browser has no folder dialog


def test_settings_credits_the_models_and_libraries(world: World) -> None:
    panel = world.client.get("/ui/settings").text
    assert 'hx-get="/ui/settings/about"' in panel
    assert f"Unbury {__version__}" in panel

    page = world.client.get("/ui/settings/about").text

    # CC BY 4.0: who made it, the original, the license, and that it was changed.
    assert "Helsinki-NLP (OPUS-MT" in page
    assert "https://huggingface.co/Helsinki-NLP/opus-mt-tc-big-he-en" in page
    assert "https://creativecommons.org/licenses/by/4.0/" in page
    assert "converted, smaller version" in page
    assert "libheif" in page


def test_a_folder_added_on_the_page_is_saved_indexed_and_searchable(world: World) -> None:
    panel = world.client.post("/ui/settings/folders", data={"path": f'"{world.docs}"'}).text

    assert "budget-notes.txt" not in panel  # the panel lists folders, not files
    assert "<bdi>מסמכים</bdi>" in panel
    assert 'id="progress"' in panel and 'hx-swap-oob="true"' in panel
    assert saved(world)["roots"] == [str(world.docs)]
    assert wait_until_done(world) == "done"
    assert "tomato_soup.md" in names_found(world, "tomato soup with basil")
    assert "Up to date" in world.client.get("/ui/settings/indexing").text
    assert 'data-first-run="1"' not in world.client.get("/").text


def test_a_skipped_folder_leaves_the_index(world: World) -> None:
    world.client.post("/ui/settings/folders", data={"path": str(world.docs)})
    wait_until_done(world)
    assert "diary.txt" in names_found(world, "salty soup diary")

    panel = world.client.post("/ui/settings/excluded", data={"path": str(world.docs / "private")})

    assert "Include" in panel.text
    assert saved(world)["exclude_folders"] == [str(world.docs / "private")]
    wait_until_done(world)
    assert "diary.txt" not in names_found(world, "salty soup diary")


def test_a_removed_folder_leaves_the_index_but_its_files_stay(world: World) -> None:
    world.client.post("/ui/settings/folders", data={"path": str(world.docs)})
    wait_until_done(world)

    world.client.post("/ui/settings/folders/remove", data={"path": str(world.docs)})
    wait_until_done(world)

    assert names_found(world, "tomato soup") == set()
    assert (world.docs / "kitchen" / "tomato_soup.md").is_file()


@pytest.mark.parametrize(
    ("path", "says"),
    [
        ("relative/folder", "full path"),
        ("MISSING", "doesn't exist"),  # a full path on every system: see below
        ("", "full path"),
    ],
)
def test_a_bad_folder_is_explained_in_the_panel(world: World, path: str, says: str) -> None:
    if path == "MISSING":
        path = str(world.docs / "no such folder")
    panel = text(world.client.post("/ui/settings/folders", data={"path": path}).text)

    assert 'class="message error"' in panel
    assert says in panel
    assert not world.config_file.exists()


def test_deleting_the_index_asks_first_and_keeps_the_folders(world: World) -> None:
    world.client.post("/ui/settings/folders", data={"path": str(world.docs)})
    wait_until_done(world)

    confirm = world.client.get("/ui/settings/delete").text
    assert "Delete the whole index?" in confirm
    assert world.service.settings.storage.db_path.exists()  # asking deletes nothing

    panel = world.client.post("/ui/index/delete").text

    assert "The index is deleted" in panel
    assert not world.service.settings.storage.db_path.exists()
    assert saved(world)["roots"] == [str(world.docs)]
    assert (world.docs / "budget-notes.txt").is_file()
    assert "Nothing is indexed yet" in world.client.get("/").text


# --- disk use ------------------------------------------------------------------------------------

USED = "Snowflake/snowflake-arctic-embed-l-v2.0"
"""The default model, so the one in use."""
OLD = "intfloat/multilingual-e5-small"


def test_disk_use_shows_the_index_and_the_models(world: World, cache: Path) -> None:
    add_model(cache, USED, get_model(USED).revision, {"model.onnx": b"0" * 2048})
    assert "There is no index yet" in world.client.get("/ui/settings/disk").text
    world.client.post("/ui/settings/folders", data={"path": str(world.docs)})
    wait_until_done(world)

    assert 'hx-get="/ui/settings/disk"' in world.client.get("/ui/settings").text
    page = world.client.get("/ui/settings/disk").text

    assert "Photo thumbnails" in page and "Index in all" in page
    assert USED in page and "2.0 KB" in page


def test_cleaning_up_loses_nothing_and_search_goes_on(world: World) -> None:
    (world.docs / "long.txt").write_text("filler words again\n" * 40_000, encoding="utf-8")
    world.client.post("/ui/settings/folders", data={"path": str(world.docs)})
    wait_until_done(world)
    (world.docs / "long.txt").unlink()  # its rows leave free pages behind
    world.client.post("/ui/index/update")
    wait_until_done(world)
    before = results_of(world, "tomato soup")
    files = world.client.get("/api/status").json()["files"]
    db_path = world.service.settings.storage.db_path

    panel = text(world.client.post("/ui/index/clean").text)

    assert "MB given back to the disk" in panel
    assert results_of(world, "tomato soup") == before and before
    assert world.client.get("/api/status").json()["files"] == files and files["indexed"] == 3
    with run_lock(db_path):  # let go of
        pass
    assert "already tidy" in world.client.post("/ui/index/clean").text


def test_cleaning_up_waits_for_indexing_to_end(world: World) -> None:
    world.client.post("/ui/settings/folders", data={"path": str(world.docs)})
    wait_until_done(world)

    with run_lock(world.service.settings.storage.db_path):  # as a run holds it
        panel = text(world.client.post("/ui/index/clean").text)

    assert 'class="message error"' in panel and "Indexing is running" in panel


def test_a_run_asked_for_during_a_clean_up_follows_it(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.client.post("/ui/settings/folders", data={"path": str(world.docs)})
    wait_until_done(world)
    real = maintenance.compact
    seen: list[str] = []

    def compact(conn: sqlite3.Connection, db_path: Path) -> maintenance.Compacted:
        write(world.docs / "during.txt", "Written during the clean-up: pomegranate.")
        world.library.update()
        seen.append(world.library.progress().state)
        return real(conn, db_path)

    monkeypatch.setattr(maintenance, "compact", compact)
    world.client.post("/ui/index/clean")
    wait_until_done(world)

    assert seen == ["idle"]  # the page doesn't take the clean-up for a run
    assert "during.txt" in names_found(world, "pomegranate")


def test_cleaning_up_needs_free_disk_space(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    assert "nothing to clean up" in text(world.client.post("/ui/index/clean").text)
    world.client.post("/ui/settings/folders", data={"path": str(world.docs)})
    wait_until_done(world)
    full = shutil.disk_usage(world.docs)._replace(free=10)
    monkeypatch.setattr(shutil, "disk_usage", lambda path: full)

    assert "of free disk space" in text(world.client.post("/ui/index/clean").text)


def test_old_models_are_removed_only_after_a_yes(world: World, cache: Path) -> None:
    used = add_model(cache, USED, get_model(USED).revision, {"model.onnx": b"0" * 2048})
    old = add_model(cache, OLD, get_model(OLD).revision, {"model.onnx": b"1" * 4096})
    theirs = add_model(cache, "someone/another-model", "a" * 40, {"model.onnx": b"2" * 100})

    page = world.client.get("/ui/settings/disk").text
    assert "Remove old models" in page and OLD in page and "another-model" not in page
    asked = text(world.client.get("/ui/settings/disk?confirm=true").text)
    assert "Delete the old model in this list, 4.0 KB?" in asked and old.exists()

    panel = world.client.post("/ui/models/remove-old").text

    assert "Removed 1 old model" in panel
    assert not old.exists() and used.exists() and theirs.exists()
    assert "Old models" not in world.client.get("/ui/settings/disk").text


def test_a_model_that_cannot_be_deleted_is_named(
    world: World, cache: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_model(cache, OLD, get_model(OLD).revision, {"model.onnx": b"1" * 4096})
    monkeypatch.setattr(installed, "remove_old", lambda settings: ([], 0))  # Windows refused

    panel = text(world.client.post("/ui/models/remove-old").text)

    assert 'class="message error"' in panel and f"Couldn't remove {OLD}" in panel


def test_the_footer_shows_a_run_and_stops_asking_when_it_ends(world: World) -> None:
    world.client.post("/ui/settings/folders", data={"path": str(world.docs)})
    wait_until_done(world)

    note = world.client.get("/ui/progress").text

    assert "Index up to date" in note
    assert "hx-trigger" not in note  # polling ends with the run
    assert '<span id="count" hx-swap-oob="true">3 files</span>' in note  # the footer's number


def test_the_green_bar_shows_how_many_files_are_indexed(world: World) -> None:
    before = world.client.get("/ui/share").text
    assert "%" not in before and 'hx-trigger="every' in before  # nothing yet, but it looks again

    world.client.post("/ui/settings/folders", data={"path": str(world.docs)})
    wait_until_done(world)
    bar = world.client.get("/ui/share").text

    assert 'max="3" value="3"' in bar
    assert "100%" in bar
    assert "3 of 3 files fully indexed" in bar
    assert 'hx-trigger="every 30s"' in bar  # nothing runs: it asks only now and then


def test_update_with_no_folder_says_to_add_one(world: World) -> None:
    panel = world.client.post("/ui/index/update").text

    assert "Add a folder first" in panel


# --- the desktop window's folder dialog -----------------------------------------------------------


def test_browse_adds_the_folder_picked_in_the_dialog(tmp_path: Path, docs: Path) -> None:
    window = FakeWindow()
    world = make_world(tmp_path, docs, window)
    with world.client:
        assert "Browse" in world.client.get("/ui/settings").text
        window.chosen = str(docs)

        panel = world.client.post("/ui/settings/pick?kind=root").text

        assert "<bdi>מסמכים</bdi>" in panel
        window.chosen = None  # cancelled: nothing changes
        assert 'class="message' not in world.client.post("/ui/settings/pick?kind=root").text
        wait_until_done(world)
        shut_down(world)
    assert window.hidden == 0


def test_browse_is_refused_in_a_browser(world: World) -> None:
    panel = text(world.client.post("/ui/settings/pick?kind=root").text)

    assert "Paste the folder's path" in panel


# --- the desktop window's taskbar button ----------------------------------------------------------


def test_the_taskbar_switch_turns_the_button_off_and_on_and_saves_it(
    tmp_path: Path, docs: Path
) -> None:
    window = FakeWindow()
    world = make_world(tmp_path, docs, window)
    world.config_file.parent.mkdir(parents=True)
    world.config_file.write_text("desktop:\n  hotkey: ctrl+alt+k\n", encoding="utf-8")
    with world.client:
        panel = world.client.get("/ui/settings").text
        assert "Show Unbury on the taskbar" in panel
        assert "checked" in panel.split("Show Unbury on the taskbar")[0].rsplit("<label", 1)[1]

        off = text(world.client.post("/ui/settings/taskbar", data={"on": "false"}).text)

        assert window.taskbar is False
        assert "lives in the tray only" in off
        saved = yaml.safe_load(world.config_file.read_text(encoding="utf-8"))
        assert saved["desktop"] == {"hotkey": "ctrl+alt+k", "taskbar": False}  # the rest kept
        assert '{"on": "true"}' in html.unescape(off)  # the switch now turns it back on

        world.client.post("/ui/settings/taskbar", data={"on": "true"})

        assert window.taskbar is True
        saved = yaml.safe_load(world.config_file.read_text(encoding="utf-8"))
        assert saved["desktop"]["taskbar"] is True
        shut_down(world)


def test_a_config_that_cannot_be_saved_leaves_the_button_as_it_was(
    tmp_path: Path, docs: Path
) -> None:
    window = FakeWindow()
    world = make_world(tmp_path, docs, window)
    world.config_file.parent.mkdir(parents=True)
    world.config_file.write_text("desktop: [not, a, section]\n", encoding="utf-8")
    with world.client:
        panel = text(world.client.post("/ui/settings/taskbar", data={"on": "false"}).text)
        shut_down(world)

    assert "Couldn't save the settings" in panel
    assert window.taskbar is True


def switch(panel: str, label: str) -> str:
    """The checkbox beside ``label``."""
    return panel.split(label)[0].rsplit("<label", 1)[1]


def test_start_with_windows_is_off_until_switched_on(tmp_path: Path, docs: Path) -> None:
    window = FakeWindow()
    world = make_world(tmp_path, docs, window)
    with world.client:
        before = world.client.get("/ui/settings").text
        on = world.client.post("/ui/settings/autostart", data={"on": "true"}).text
        switched_on = window.autostart
        off = world.client.post("/ui/settings/autostart", data={"on": "false"}).text
        shut_down(world)

    label = "<span>Start with Windows</span>"
    assert "checked" not in switch(before, label)
    assert switched_on is True
    assert "checked" in switch(on, label)
    assert "will start when you sign in" in text(on)
    assert window.autostart is False
    assert "checked" not in switch(off, label)


def test_start_with_windows_says_why_it_was_refused(tmp_path: Path, docs: Path) -> None:
    window = FakeWindow()
    window.refuses = "Windows refused the change: access denied"
    world = make_world(tmp_path, docs, window)
    with world.client:
        panel = world.client.post("/ui/settings/autostart", data={"on": "true"}).text
        shut_down(world)

    assert "access denied" in text(panel)
    assert "checked" not in switch(panel, "<span>Start with Windows</span>")


def test_in_a_browser_there_is_no_start_with_windows_switch(world: World) -> None:
    assert "Start with Windows" not in world.client.get("/ui/settings").text
    refused = text(world.client.post("/ui/settings/autostart", data={"on": "true"}).text)

    assert "a setting of the desktop app" in refused


def test_in_a_browser_there_is_no_taskbar_switch(world: World) -> None:
    assert "Show Unbury on the taskbar" not in world.client.get("/ui/settings").text
    refused = text(world.client.post("/ui/settings/taskbar", data={"on": "false"}).text)

    assert "a setting of the desktop app" in refused
    assert not world.config_file.exists()


# --- the JSON API ---------------------------------------------------------------------------------


def test_the_api_adds_lists_and_removes_folders(world: World) -> None:
    headers = {TOKEN_HEADER: TOKEN}

    added = world.client.post("/api/folders", json={"path": str(world.docs)}, headers=headers)
    assert added.status_code == 200, added.text
    assert world.client.get("/api/folders", headers=headers).json() == {
        "roots": [str(world.docs)],
        "exclude_folders": [],
    }
    wait_until_done(world)
    status = world.client.get("/api/status", headers=headers).json()
    assert status["indexing"]["state"] == "done"
    assert status["chunks"] > 0

    again = world.client.post("/api/folders", json={"path": str(world.docs)}, headers=headers)
    assert again.status_code == 409
    assert "already" in again.json()["detail"]

    removed = world.client.post(
        "/api/folders/remove", json={"path": str(world.docs)}, headers=headers
    )
    assert removed.status_code == 200
    assert world.client.get("/api/folders", headers=headers).json()["roots"] == []


def test_the_api_deletes_the_index(world: World) -> None:
    headers = {TOKEN_HEADER: TOKEN}
    world.client.post("/api/folders", json={"path": str(world.docs)}, headers=headers)
    wait_until_done(world)

    response = world.client.delete("/api/index", headers=headers)

    assert response.status_code == 200
    assert not world.service.settings.storage.db_path.exists()


@pytest.mark.parametrize(
    ("method", "url"),
    [
        ("get", "/api/folders"),
        ("post", "/api/folders"),
        ("post", "/api/folders/remove"),
        ("post", "/api/folders/exclude"),
        ("post", "/api/folders/include"),
        ("post", "/api/index"),
        ("post", "/api/index/stop"),
        ("delete", "/api/index"),
        ("get", "/ui/settings"),
        ("post", "/ui/settings/folders"),
        ("post", "/ui/index/delete"),
        ("get", "/ui/settings/disk"),
        ("get", "/ui/settings/about"),
        ("post", "/ui/index/clean"),
        ("post", "/ui/models/remove-old"),
        ("get", "/ui/progress"),
        ("get", "/ui/share"),
        ("post", "/ui/settings/appearance/theme"),
        ("post", "/ui/settings/assistants"),
        ("post", "/ui/settings/assistants/folders"),
        ("post", "/ui/settings/assistants/folders/remove"),
        ("post", "/ui/settings/assistants/claude-desktop"),
    ],
)
def test_every_settings_endpoint_needs_the_token(world: World, method: str, url: str) -> None:
    world.client.cookies.clear()
    for token in ("", "wrong"):
        response = world.client.request(
            method, url, headers={TOKEN_HEADER: token}, json={"path": str(world.docs)}
        )
        assert response.status_code == 401, (url, token)
    assert not world.config_file.exists()


def test_a_change_from_another_website_is_refused(world: World) -> None:
    response = world.client.post(
        "/ui/settings/folders",
        data={"path": str(world.docs)},
        headers={"Origin": "https://evil.example"},
    )

    assert response.status_code == 403
    assert not world.config_file.exists()


def test_without_a_library_there_is_no_settings_panel(tmp_path: Path) -> None:
    settings = Settings(
        storage=StorageSettings(db_path=tmp_path / "x.db", vectors_path=tmp_path / "x.usearch")
    )
    app = create_app(SearchService(settings, None), token=TOKEN, port=PORT)
    with TestClient(app, base_url=BASE) as client:
        client.cookies.set(TOKEN_COOKIE, TOKEN)
        assert 'id="gear"' not in client.get("/").text
        assert client.get("/ui/settings").status_code == 404
        assert client.get("/api/folders", headers={TOKEN_HEADER: TOKEN}).status_code == 404


# --- drives that come and go (owner, 2026-12-06; ADR-023 step 4) ---------------------------------


def results_of(world: World, query: str) -> dict[str, dict[str, object]]:
    response = world.client.post(
        "/api/search", json={"query": query, "top": 20}, headers={TOKEN_HEADER: TOKEN}
    )
    assert response.status_code == 200, response.text
    return {result["name"]: result for result in response.json()["results"]}


def test_an_unplugged_drive_keeps_its_files_greyed_out_until_it_is_back(world: World) -> None:
    world.client.post("/ui/settings/folders", data={"path": str(world.docs)})
    wait_until_done(world)
    away = world.docs.with_name("unplugged")
    world.docs.rename(away)  # the drive is unplugged
    try:
        world.client.post("/ui/index/update")  # a check while it is away
        assert wait_until_done(world) == "done"

        soup = results_of(world, "tomato soup")["tomato_soup.md"]
        assert soup["offline"] is True  # still found: nothing was deleted
        opened = world.client.post(
            f"/api/files/{soup['file_id']}/open", headers={TOKEN_HEADER: TOKEN}
        )
        assert opened.status_code == 409
        assert "isn't connected" in opened.json()["detail"]
        page = text(world.client.get("/ui/results", params={"q": "tomato soup"}).text)
        assert 'class="hit offline"' in page
        assert "Drive not connected" in page
        assert "Can't be reached right now" in text(world.client.get("/ui/settings").text)
    finally:
        away.rename(world.docs)  # plugged in again

    world.client.post("/ui/index/update")
    assert wait_until_done(world) == "done"
    soup = results_of(world, "tomato soup")["tomato_soup.md"]
    assert soup["offline"] is False
    opened = world.client.post(f"/api/files/{soup['file_id']}/open", headers={TOKEN_HEADER: TOKEN})
    assert opened.status_code == 204
    assert "Can't be reached right now" not in text(world.client.get("/ui/settings").text)


# --- pausing on battery (Phase 9) ----------------------------------------------------------------


def test_the_look_is_saved_and_the_page_opens_with_it(world: World) -> None:
    assert 'data-theme="system"' in world.client.get("/").text

    world.client.post("/ui/settings/appearance/theme", data={"theme": "dark"})
    world.client.post("/ui/settings/appearance/accent", data={"accent": "green"})

    page = world.client.get("/").text
    assert 'data-theme="dark" data-text-size="normal" data-accent="green"' in page
    data = yaml.safe_load(world.config_file.read_text(encoding="utf-8"))
    assert data["appearance"] == {"theme": "dark", "accent": "green"}


@pytest.mark.parametrize(("name", "value"), [("theme", "pink"), ("theme", ""), ("size", "large")])
def test_a_look_that_does_not_exist_is_refused(world: World, name: str, value: str) -> None:
    answer = world.client.post(f"/ui/settings/appearance/{name}", data={name: value})

    assert 'class="message error"' in answer.text
    assert not world.config_file.exists()


def test_the_battery_switch_saves_and_turns_back_on(world: World) -> None:
    panel = world.client.get("/ui/settings").text
    assert "Pause indexing on battery" in panel
    assert "checked" in panel.split("Pause indexing on battery")[0].rsplit("<label", 1)[1]

    off = text(world.client.post("/ui/settings/battery", data={"on": "false"}).text)

    assert "goes on on battery too" in off
    assert saved(world)["pause_on_battery"] is False
    assert world.service.settings.index.pause_on_battery is False
    assert '{"on": "true"}' in off  # the switch now turns it back on

    world.client.post("/ui/settings/battery", data={"on": "true"})

    assert saved(world)["pause_on_battery"] is True


def test_reading_scanned_pages_is_shown_since_the_other_numbers_stand_still(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The owner thought it was stuck (2026-12-23)."""
    now = Progress(state="running", checked=18_721, scanned=1_680)
    monkeypatch.setattr(world.library, "progress", lambda: now)

    footer = text(world.client.get("/ui/progress").text)
    section = text(world.client.get("/ui/settings/indexing").text)

    assert "Reading scanned pages · 1,680 read" in footer
    assert "files checked" not in footer
    assert "Now reading scanned pages: 1,680 read" in section


def test_on_battery_the_page_says_indexing_is_paused(tmp_path: Path, docs: Path) -> None:
    """The real worker code on a thread, on a laptop that stays on battery."""
    world = make_world(tmp_path, docs)
    service = world.service
    indexer = Indexer(
        settings=lambda: service.settings,
        start_worker=lambda: WorkerThread(
            lambda: service.settings, lambda: FakeEmbedder(64), on_battery=lambda: True
        ),
    )
    world.library = Library(service, indexer, world.config_file)
    world.client = TestClient(
        create_app(service, token=TOKEN, port=PORT, library=world.library), base_url=BASE
    )
    world.client.cookies.set(TOKEN_COOKIE, TOKEN)
    with world.client:
        world.client.post("/ui/settings/folders", data={"path": str(docs)})
        deadline = time.monotonic() + WAIT_SECONDS
        while not indexer.progress().paused:
            assert time.monotonic() < deadline, "indexing didn't pause"
            time.sleep(0.05)

        section = text(world.client.get("/ui/settings/indexing").text)
        footer = text(world.client.get("/ui/progress").text)

        assert "Indexing is paused: this computer runs on battery" in section
        assert 'hx-trigger="every 1s"' in section  # asks again: it goes on when plugged in
        assert "Indexing paused: on battery" in footer
        assert world.client.get("/api/status").json()["indexing"]["paused"] is True
        shut_down(world)


# --- AI assistants (ADR-031) ----------------------------------------------------------------------


def test_assistants_are_off_until_the_user_turns_them_on_and_picks_a_folder(world: World) -> None:
    client = world.client
    client.post("/ui/settings/folders", data={"path": str(world.docs)})
    wait_until_done(world)
    page = html.unescape(client.get("/ui/settings").text)
    assert "sent to the assistant" in page
    assert "claude mcp add" not in page
    assert client.get("/api/assistant/status").status_code == 409

    page = html.unescape(client.post("/ui/settings/assistants", data={"on": "true"}).text)
    assert "None yet, so they can't see anything." in page
    assert "claude mcp add --scope user unbury" in page
    assert '"mcpServers"' in page
    assert client.get("/api/assistant/status").status_code == 409

    kitchen = str(world.docs / "kitchen")
    client.post("/ui/settings/assistants/folders", data={"path": kitchen})
    status = client.get("/api/assistant/status").json()
    assert (status["folders"], status["files"]) == ([kitchen], 1)

    client.post("/ui/settings/assistants/folders/remove", data={"path": kitchen})
    assert client.get("/api/assistant/status").status_code == 409


def test_sharing_a_folder_that_is_not_searched_is_explained(world: World) -> None:
    page = world.client.post("/ui/settings/assistants/folders", data={"path": str(world.docs)})
    assert "isn't inside a searched folder" in html.unescape(page.text)


@pytest.mark.parametrize(
    ("starts", "says"),
    [(True, "Choose Install there"), (False, "Couldn't start Claude Desktop")],
)
def test_one_button_hands_claude_desktop_the_extension(
    tmp_path: Path, docs: Path, monkeypatch: pytest.MonkeyPatch, starts: bool, says: str
) -> None:
    given: list[Path] = []

    def open_in_claude(file: Path) -> bool:
        given.append(file)
        return starts

    monkeypatch.setattr(extension, "open_in_claude", open_in_claude)
    world = make_world(tmp_path, docs, FakeWindow())
    with world.client:
        page = world.client.post("/ui/settings/assistants", data={"on": "true"}).text
        assert "Add to Claude Desktop" in page
        page = html.unescape(world.client.post("/ui/settings/assistants/claude-desktop").text)
        assert says in page
        assert given == [world.config_file.parent / "Unbury.mcpb"]
        assert given[0].is_file()
        assert starts or str(given[0]) in page  # else the user must know which file to install
        shut_down(world)


def test_a_browser_page_cannot_start_claude_desktop(world: World) -> None:
    page = world.client.post("/ui/settings/assistants", data={"on": "true"}).text
    assert "Add to Claude Desktop" not in page
    page = world.client.post("/ui/settings/assistants/claude-desktop").text
    assert "own window" in page
    assert not (world.config_file.parent / "Unbury.mcpb").exists()


def test_browse_shares_the_folder_picked_in_the_dialog(tmp_path: Path, docs: Path) -> None:
    window = FakeWindow()
    world = make_world(tmp_path, docs, window)
    with world.client:
        world.library.add_folder(str(docs))
        window.chosen = str(docs / "kitchen")
        world.client.post("/ui/settings/pick?kind=share")
        assert world.library.assistants.folders == [docs / "kitchen"]
        assert world.library.roots == [docs]
        shut_down(world)
