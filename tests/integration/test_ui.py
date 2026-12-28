"""The search page and its HTML pieces (``deepsearch.ui.pages``), through FastAPI's TestClient on a
small real index built with the fake model: logging in with the token, the security headers,
name matches in their own section, the type filter, previews, opening files and escaping."""

import re
from collections.abc import Iterator
from pathlib import Path

import openpyxl
import pptx
import pytest
from fastapi.testclient import TestClient

from deepsearch.api.app import create_app
from deepsearch.api.security import TOKEN_COOKIE, TOKEN_HEADER
from deepsearch.api.service import SearchService
from deepsearch.core.config import IndexSettings, SearchSettings, Settings, StorageSettings
from deepsearch.ingest.pipeline import index_folders
from deepsearch.models.fake import FakeEmbedder
from deepsearch.search import trust
from deepsearch.store.db import connect

PORT = 47615
TOKEN = "ui-test-token"
BASE = f"http://127.0.0.1:{PORT}"


@pytest.fixture(scope="module")
def root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("docs") / "מסמכים"  # a Hebrew folder name
    (root / "kitchen").mkdir(parents=True)
    (root / "kitchen" / "tomato_soup.md").write_text(
        "# Tomato soup\n\nSimmer tomatoes with basil and garlic.\nServe hot.", encoding="utf-8"
    )
    (root / "budget-notes.txt").write_text(
        "The budget review moved to Thursday. The soup kitchen budget is paid.", encoding="utf-8"
    )
    (root / "tricky.txt").write_text(
        "Notes on <script>alert('soup')</script> & other markup in soup recipes.",
        encoding="utf-8",
    )
    (root / "holiday.gif").write_bytes(b"\xff\xd8\xff not really a photo")  # kept by name only
    (root / "seating-plan.ods").write_bytes(b"not read")  # by name only too
    return root.resolve()


@pytest.fixture(scope="module")
def settings(root: Path, tmp_path_factory: pytest.TempPathFactory) -> Settings:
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


class Opened:
    def __init__(self) -> None:
        self.paths: list[Path] = []

    def __call__(self, path: Path) -> None:
        self.paths.append(path)


@pytest.fixture
def opened() -> Opened:
    return Opened()


def make_app(settings: Settings, opened: Opened) -> TestClient:
    service = SearchService(settings, FakeEmbedder(64), opener=opened)
    return TestClient(create_app(service, token=TOKEN, port=PORT), base_url=BASE)


@pytest.fixture
def browser(settings: Settings, opened: Opened) -> Iterator[TestClient]:
    """A client that logged in like the window does: the token is in its cookie."""
    with make_app(settings, opened) as client:
        client.cookies.set(TOKEN_COOKIE, TOKEN)
        yield client


@pytest.fixture
def stranger(settings: Settings, opened: Opened) -> Iterator[TestClient]:
    """A client without the token."""
    with make_app(settings, opened) as client:
        yield client


def ids(client: TestClient, query: str) -> dict[str, tuple[int, int | None]]:
    """File name -> (file id, first result's chunk id), through the JSON API."""
    response = client.post(
        "/api/search", json={"query": query, "top": 10}, headers={TOKEN_HEADER: TOKEN}
    )
    assert response.status_code == 200, response.text
    return {r["name"]: (r["file_id"], r["chunk_id"]) for r in response.json()["results"]}


# --- logging in -----------------------------------------------------------------------------------


def test_the_page_without_the_token_says_how_to_open_it(stranger: TestClient) -> None:
    response = stranger.get("/")

    assert response.status_code == 401
    assert "Open Unbury from its icon" in response.text
    assert 'id="q"' not in response.text


@pytest.mark.parametrize(
    "path", ["/ui/names?q=soup", "/ui/results?q=soup", "/ui/preview/1", "/api/status"]
)
def test_every_piece_needs_the_token(stranger: TestClient, path: str) -> None:
    assert stranger.get(path).status_code == 401


def test_opening_needs_the_token(stranger: TestClient, opened: Opened) -> None:
    assert stranger.post("/ui/open/1").status_code == 401
    assert opened.paths == []


def test_the_window_logs_in_once_and_the_token_leaves_the_address(stranger: TestClient) -> None:
    response = stranger.get(f"/?token={TOKEN}", follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == "/"
    cookie = response.headers["set-cookie"].lower()
    assert f"{TOKEN_COOKIE}={TOKEN}".lower() in cookie
    assert "httponly" in cookie
    assert "samesite=strict" in cookie

    page = stranger.get("/")  # the cookie from the answer above
    assert page.status_code == 200
    assert 'id="q"' in page.text


def test_a_wrong_token_in_the_address_is_refused(stranger: TestClient) -> None:
    response = stranger.get("/?token=guess", follow_redirects=False)

    assert response.status_code == 401
    assert "set-cookie" not in response.headers


def test_the_pages_own_files_load_without_the_token(stranger: TestClient) -> None:
    for name in ("htmx.min.js", "app.js", "app.css"):
        response = stranger.get(f"/static/{name}")
        assert response.status_code == 200, name
        assert "no-store" not in response.headers.get("cache-control", "")


def test_the_page_is_refused_from_another_host(browser: TestClient) -> None:
    assert browser.get("/", headers={"host": "evil.example:47615"}).status_code == 403


def test_opening_from_another_website_is_refused(browser: TestClient, opened: Opened) -> None:
    file_id, _ = ids(browser, "tomato soup")["tomato_soup.md"]

    response = browser.post(f"/ui/open/{file_id}", headers={"origin": "https://evil.example"})

    assert response.status_code == 403
    assert opened.paths == []


# --- the page ----------------------------------------------------------------------------------


def test_the_page_has_strict_security_headers(browser: TestClient) -> None:
    headers = browser.get("/").headers

    policy = headers["content-security-policy"]
    assert "script-src 'self'" in policy
    assert "style-src 'self'" in policy
    assert "frame-ancestors 'none'" in policy
    assert "unsafe-inline" not in policy and "unsafe-eval" not in policy
    assert headers["cache-control"] == "no-store"  # results are the user's private data
    assert headers["referrer-policy"] == "no-referrer"
    assert headers["x-content-type-options"] == "nosniff"


def test_the_page_has_no_inline_scripts_or_styles(browser: TestClient) -> None:
    page = browser.get("/").text

    assert re.findall(r"<script(?![^>]*\bsrc=)", page) == []
    assert "<style" not in page
    assert " style=" not in page


def test_the_page_shows_the_search_box_and_the_file_count(browser: TestClient) -> None:
    page = browser.get("/").text

    assert re.search(r'<input id="q"[^>]*dir="auto"', page)
    assert "5 files" in page
    assert "hybrid search" in page
    assert "Type to search" in page


def test_the_page_says_when_nothing_is_indexed(tmp_path: Path, opened: Opened) -> None:
    empty = Settings(
        storage=StorageSettings(
            db_path=tmp_path / "none.db", vectors_path=tmp_path / "none.usearch"
        )
    )
    with make_app(empty, opened) as client:
        client.cookies.set(TOKEN_COOKIE, TOKEN)
        page = client.get("/")

    assert page.status_code == 200
    assert "Nothing is indexed yet" in page.text


# --- results ----------------------------------------------------------------------------------


def test_name_matches_have_their_own_section(browser: TestClient) -> None:
    piece = browser.get("/ui/names", params={"q": "tomato"}).text

    assert "Names" in piece
    assert "tomato_soup.md" in piece
    assert "budget-notes.txt" not in piece


def test_a_file_in_the_names_section_isnt_repeated_below(browser: TestClient) -> None:
    piece = browser.get("/ui/results", params={"q": "tomato"}).text

    assert "tomato_soup.md" not in piece


def test_results_show_snippets_with_the_words_marked(browser: TestClient) -> None:
    piece = browser.get("/ui/results", params={"q": "Thursday"}).text

    assert "Best matches" in piece
    assert "budget-notes.txt" in piece
    assert "<mark>Thursday</mark>" in piece
    assert 'hx-swap-oob="true"' in piece  # the time taken, for the status line


def test_a_search_nothing_answers_shows_no_results_found_with_the_matches_folded(
    browser: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ADR-024: with a cut-off that makes every fake match weak, "lasagna" (in no file) decides."""
    monkeypatch.setitem(trust.CUTOFFS, ("fake-embedder", 64), 2.0)

    piece = browser.get("/ui/results", params={"q": "Thursday lasagna"}).text

    assert "No results found" in piece
    assert "Best matches" not in piece
    folded = piece[
        piece.index("<details") : piece.rindex("</details>")
    ]  # each file has a "Details"
    assert "<summary>Show closest matches</summary>" in folded
    assert "budget-notes.txt" in folded  # one click away
    assert "No results found" not in browser.get("/ui/results", params={"q": "Thursday"}).text


def test_user_text_gets_its_direction_and_paths_keep_their_order(browser: TestClient) -> None:
    piece = browser.get("/ui/results", params={"q": "Thursday"}).text

    assert re.search(r'class="name" dir="ltr"><bdi>budget-notes</bdi>\.txt<', piece)
    assert re.search(r'class="snippet" dir="ltr">', piece)  # an English snippet
    assert "<bdi>מסמכים</bdi>" in piece


def test_text_from_files_is_escaped(browser: TestClient) -> None:
    piece = browser.get("/ui/results", params={"q": "markup"}).text

    assert "tricky.txt" in piece
    assert "<script>" not in piece
    assert "&lt;script&gt;" in piece


def test_the_type_filter_keeps_only_that_type(browser: TestClient) -> None:
    names = browser.get("/ui/names", params={"q": "tomato", "type": "documents"}).text
    none = browser.get("/ui/names", params={"q": "tomato", "type": "pdf"}).text
    results = browser.get("/ui/results", params={"q": "soup", "type": "pdf"}).text

    assert "tomato_soup.md" in names
    assert none == ""
    assert "No files match" in results


def test_when_only_a_file_found_by_name_matches_the_list_says_no_other_files(
    browser: TestClient,
) -> None:
    """The file is listed above, under "Names"; "No files match" would contradict it."""
    names = browser.get("/ui/names", params={"q": "seating", "type": "sheets"}).text
    results = browser.get("/ui/results", params={"q": "seating", "type": "sheets"}).text

    assert "seating-plan.ods" in names
    assert "No other files match." in results


def test_spreadsheets_and_slides_are_found_by_what_is_in_them(tmp_path: Path) -> None:
    docs = tmp_path / "מסמכים"
    docs.mkdir()
    book = openpyxl.Workbook()
    book.worksheets[0].append(["Guest", "Meal"])
    book.worksheets[0].append(["Noa", "vegan lasagna"])
    book.save(docs / "wedding.xlsx")
    (docs / "rooms.csv").write_text("room,view\n12,sunset terrace\n", encoding="utf-8")
    deck = pptx.Presentation()
    title = deck.slides.add_slide(deck.slide_layouts[5]).shapes.title
    assert title is not None
    title.text = "פתיחת המאפייה"
    deck.save(str(docs / "plan.pptx"))
    storage = StorageSettings(
        db_path=tmp_path / "index.db", vectors_path=tmp_path / "vectors.usearch"
    )
    settings = Settings(index=IndexSettings(roots=[docs]), storage=storage)
    conn = connect(storage.db_path)
    try:
        index_folders([docs], conn=conn, embedder=FakeEmbedder(64), settings=settings)
    finally:
        conn.close()

    app = create_app(SearchService(settings, FakeEmbedder(64)), token=TOKEN, port=PORT)
    with TestClient(app, base_url=BASE, headers={TOKEN_HEADER: TOKEN}) as client:
        for query, kind, name, place in (
            ("lasagna", "sheets", "wedding.xlsx", "sheet 1"),
            ("sunset", "sheets", "rooms.csv", "lines 1-2"),
            ("המאפייה", "slides", "plan.pptx", "slide 1"),
        ):
            page = client.get("/ui/results", params={"q": query, "type": kind}).text
            assert name in page
            assert place in page


def test_the_images_filter_shows_name_matches_in_its_grid(browser: TestClient) -> None:
    """Phase 10: the Images filter shows one grid of photos, those found by name among them,
    not a separate "Names" list above it."""
    names = browser.get("/ui/names", params={"q": "holiday", "type": "images"}).text
    results = browser.get("/ui/results", params={"q": "holiday", "type": "images"}).text

    assert names == ""
    assert 'class="list grid"' in results
    assert "<bdi>holiday</bdi>.gif" in results


def test_the_documents_tab_shows_every_file_but_images(browser: TestClient) -> None:
    def pieces(query: str, kind: str) -> str:
        params = {"q": query, "type": kind}
        return browser.get("/ui/names", params=params).text + (
            browser.get("/ui/results", params=params).text
        )

    assert "holiday.gif" in pieces("holiday", "").replace("<bdi>holiday</bdi>", "holiday")
    assert "<bdi>holiday</bdi>.gif" not in pieces("holiday", "files")
    assert "<bdi>budget-notes</bdi>.txt" in pieces("budget", "files")
    assert "<bdi>seating-plan</bdi>.ods" in pieces("seating", "files")


def test_an_unknown_type_means_all_types(browser: TestClient) -> None:
    piece = browser.get("/ui/names", params={"q": "holiday", "type": "nonsense"}).text

    assert "holiday.gif" in piece


def test_an_empty_query_clears_the_sections(browser: TestClient) -> None:
    assert browser.get("/ui/names", params={"q": "  "}).text == ""
    assert "Type to search" in browser.get("/ui/results", params={"q": ""}).text


def test_a_very_long_query_is_cut_not_refused(browser: TestClient) -> None:
    response = browser.get("/ui/results", params={"q": "soup " * 300})

    assert response.status_code == 200


# --- preview and open -----------------------------------------------------------------------------


def test_the_preview_shows_the_passage_with_the_words_marked(browser: TestClient) -> None:
    file_id, chunk = ids(browser, "tomato soup")["tomato_soup.md"]

    piece = browser.get(f"/ui/preview/{file_id}", params={"chunk": chunk, "q": "basil"}).text

    assert "<bdi>tomato_soup</bdi>.md" in piece
    assert "<mark>basil</mark>" in piece
    assert "Simmer tomatoes" in piece
    assert f'hx-post="/ui/open/{file_id}"' in piece
    assert "<bdi>kitchen</bdi>" in piece


def test_a_file_found_by_name_only_has_no_passage(browser: TestClient) -> None:
    file_id, chunk = ids(browser, "holiday")["holiday.gif"]
    assert chunk is None

    piece = browser.get(f"/ui/preview/{file_id}").text

    assert "<bdi>holiday</bdi>.gif" in piece
    assert "Found by its name" in piece


def test_a_passage_of_another_file_is_refused(browser: TestClient) -> None:
    found = ids(browser, "soup")
    soup_id, _ = found["tomato_soup.md"]
    _, other_chunk = found["budget-notes.txt"]

    piece = browser.get(f"/ui/preview/{soup_id}", params={"chunk": other_chunk}).text

    assert 'class="message error"' in piece
    assert "budget review" not in piece


def test_a_missing_file_gives_a_message(browser: TestClient) -> None:
    piece = browser.get("/ui/preview/99999").text

    assert 'class="message error"' in piece
    assert "99999" in piece


def test_open_opens_the_file_and_says_so(browser: TestClient, opened: Opened, root: Path) -> None:
    file_id, _ = ids(browser, "tomato soup")["tomato_soup.md"]

    piece = browser.post(f"/ui/open/{file_id}").text

    assert "Opened tomato_soup.md" in piece
    assert opened.paths == [root / "kitchen" / "tomato_soup.md"]


def test_open_of_a_missing_file_gives_a_message(browser: TestClient, opened: Opened) -> None:
    piece = browser.post("/ui/open/99999").text

    assert 'class="message error"' in piece
    assert opened.paths == []


# --- show in folder -------------------------------------------------------------------------------


def make_revealing(settings: Settings, opened: Opened, revealed: Opened) -> TestClient:
    service = SearchService(settings, FakeEmbedder(64), opener=opened, revealer=revealed)
    client = TestClient(create_app(service, token=TOKEN, port=PORT), base_url=BASE)
    client.cookies.set(TOKEN_COOKIE, TOKEN)
    return client


def test_show_in_folder_shows_the_file_and_says_so(
    settings: Settings, opened: Opened, root: Path
) -> None:
    revealed = Opened()
    with make_revealing(settings, opened, revealed) as client:
        file_id, _ = ids(client, "tomato soup")["tomato_soup.md"]
        piece = client.post(f"/ui/reveal/{file_id}").text

    assert "Showing tomato_soup.md in its folder" in piece
    assert revealed.paths == [root / "kitchen" / "tomato_soup.md"]
    assert opened.paths == []  # the file itself isn't opened


def test_show_in_folder_of_a_missing_file_gives_a_message(
    settings: Settings, opened: Opened
) -> None:
    revealed = Opened()
    with make_revealing(settings, opened, revealed) as client:
        piece = client.post("/ui/reveal/99999").text

    assert 'class="message error"' in piece
    assert revealed.paths == []


def test_show_in_folder_needs_the_token(stranger: TestClient) -> None:
    assert stranger.post("/ui/reveal/1").status_code == 401


def test_each_result_and_the_preview_offer_show_in_folder(browser: TestClient) -> None:
    file_id, chunk = ids(browser, "tomato soup")["tomato_soup.md"]

    names = browser.get("/ui/names", params={"q": "tomato soup"}).text
    results = browser.get("/ui/results", params={"q": "tomato soup"}).text
    preview = browser.get(f"/ui/preview/{file_id}", params={"chunk": chunk, "q": "soup"}).text

    assert f'hx-post="/ui/reveal/{file_id}"' in names  # found by name, so listed there
    assert results.count('hx-post="/ui/reveal/') == results.count('class="hit"') > 0
    assert f'hx-post="/ui/reveal/{file_id}"' in preview
    assert "Show in folder" in preview


# --- inside the desktop app's window ------------------------------------------------------------


class FakeWindow:
    def __init__(self) -> None:
        self.hidden = 0
        self.closed = 0
        self.taskbar = True

    def hide(self) -> None:
        self.hidden += 1

    def close(self) -> None:
        self.closed += 1

    def pick_folder(self) -> str | None:
        return None

    def set_taskbar(self, on: bool) -> None:
        self.taskbar = on

    autostart: bool | None = None

    def set_autostart(self, on: bool) -> None:
        self.autostart = on

    full_screen = False

    def toggle_full_screen(self) -> bool:
        self.full_screen = not self.full_screen
        return self.full_screen


def make_window_app(settings: Settings, window: FakeWindow) -> TestClient:
    service = SearchService(settings, FakeEmbedder(64))
    return TestClient(create_app(service, token=TOKEN, port=PORT, window=window), base_url=BASE)


def test_in_the_window_the_page_can_hide_it(settings: Settings) -> None:
    window = FakeWindow()
    with make_window_app(settings, window) as client:
        client.cookies.set(TOKEN_COOKIE, TOKEN)
        page = client.get("/").text
        response = client.post("/ui/window/hide")

    assert 'data-window="1"' in page
    assert 'data-hide-on-blur="1"' in page
    assert response.status_code == 204
    assert window.hidden == 1


def test_in_the_window_the_page_can_close_it(settings: Settings) -> None:
    window = FakeWindow()
    with make_window_app(settings, window) as client:
        assert client.post("/ui/window/close").status_code == 401
        client.cookies.set(TOKEN_COOKIE, TOKEN)
        page = client.get("/").text
        other_site = client.post("/ui/window/close", headers={"Origin": "https://evil.example"})
        assert other_site.status_code == 403 and window.closed == 0
        response = client.post("/ui/window/close")

    assert 'hx-post="/ui/window/close"' in page and 'title="Close (Esc)' in page
    assert response.status_code == 204
    assert (window.closed, window.hidden) == (1, 0)


def test_hiding_on_blur_can_be_turned_off(settings: Settings) -> None:
    desktop = settings.desktop.model_copy(update={"hide_on_blur": False})
    calm = settings.model_copy(update={"desktop": desktop})
    with make_window_app(calm, FakeWindow()) as client:
        client.cookies.set(TOKEN_COOKIE, TOKEN)
        page = client.get("/").text

    assert 'data-window="1"' in page
    assert "data-hide-on-blur" not in page


def test_hiding_the_window_needs_the_token_and_this_site(settings: Settings) -> None:
    window = FakeWindow()
    with make_window_app(settings, window) as client:
        assert client.post("/ui/window/hide").status_code == 401
        client.cookies.set(TOKEN_COOKIE, TOKEN)
        other_site = client.post("/ui/window/hide", headers={"Origin": "https://evil.example"})

    assert other_site.status_code == 403
    assert window.hidden == 0


def test_in_a_browser_there_is_no_window_to_hide(browser: TestClient) -> None:
    page = browser.get("/").text

    assert "data-window" not in page
    assert "window-buttons" not in page
    assert browser.post("/ui/window/full-screen").status_code in (404, 405)
    assert browser.post("/ui/window/hide").status_code in (404, 405)
    assert browser.post("/ui/window/close").status_code in (404, 405)


def test_in_the_window_its_buttons_minimize_and_switch_full_screen(settings: Settings) -> None:
    window = FakeWindow()
    with make_window_app(settings, window) as client:
        client.cookies.set(TOKEN_COOKIE, TOKEN)
        page = client.get("/").text
        on = client.post("/ui/window/full-screen")
        page_in_full_screen = client.get("/").text
        off = client.post("/ui/window/full-screen")

    assert 'class="window-buttons"' in page
    assert 'hx-post="/ui/window/hide"' in page and 'title="Minimize"' in page
    assert 'id="full-screen"' in page and 'aria-pressed="false"' in page
    assert on.status_code == 200
    assert 'aria-pressed="true"' in on.text and "Exit full screen (F11)" in on.text
    assert 'aria-pressed="true"' in page_in_full_screen  # a reload shows the real state
    assert 'aria-pressed="false"' in off.text and not window.full_screen


def test_without_a_taskbar_button_the_minimize_button_hides_to_the_tray(
    settings: Settings,
) -> None:
    window = FakeWindow()
    window.taskbar = False
    with make_window_app(settings, window) as client:
        client.cookies.set(TOKEN_COOKIE, TOKEN)
        page = client.get("/").text

    assert 'title="Hide to the tray"' in page


def test_full_screen_needs_the_token_and_this_site(settings: Settings) -> None:
    window = FakeWindow()
    with make_window_app(settings, window) as client:
        assert client.post("/ui/window/full-screen").status_code == 401
        client.cookies.set(TOKEN_COOKIE, TOKEN)
        other_site = client.post(
            "/ui/window/full-screen", headers={"Origin": "https://evil.example"}
        )

    assert other_site.status_code == 403
    assert not window.full_screen
