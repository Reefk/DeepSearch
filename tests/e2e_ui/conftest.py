"""The search page in a real browser (Playwright's Chromium) against a real server: uvicorn on its
own thread, as in the desktop app, searching an index of the synthetic corpus (made-up files in
``tests/fixtures/corpus/``: English, Hebrew and mixed) built with the fake model, so nothing is
downloaded. Three one-colour photos (red, green, blue) are indexed too, with the fake image model:
a search for "red" finds the red one by what it shows.

Plain Playwright, not the pytest-playwright plugin: the plugin needs python-slugify, whose
dependency text-unidecode is offered under a GPL licence, which the project's licence check
refuses (CLAUDE.md §7). The few fixtures it would give are here instead.

When a test fails, its screenshot and a Playwright trace go to ``test-results/<test>/``; open the
trace with ``uv run python -m playwright show-trace <file>``. CI uploads that folder.
"""

import os
import re
import socket
from collections.abc import Generator, Iterator
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from huggingface_hub import constants
from PIL import Image
from playwright.sync_api import Browser, Page, Playwright, sync_playwright
from ui_site import Recorded, Site

from deepsearch.api.app import create_app
from deepsearch.api.indexer import Indexer
from deepsearch.api.library import Library
from deepsearch.api.service import SearchService
from deepsearch.core.config import IndexSettings, SearchSettings, Settings, StorageSettings
from deepsearch.desktop.app import BackgroundServer
from deepsearch.ingest.pipeline import index_folders
from deepsearch.models.fake import FakeEmbedder
from deepsearch.models.image_model import FakeImageEmbedder
from deepsearch.models.page_reader import FakePageReader, PageText
from deepsearch.models.translator import FakeTranslator
from deepsearch.store.db import connect

CORPUS = Path(__file__).parents[1] / "fixtures" / "corpus" / "en"
HEBREW_CORPORA = [CORPUS.parent / "he", CORPUS.parent / "mixed"]
RESULTS = Path(__file__).parents[2] / "test-results"
TOKEN = "e2e-ui-token"
DIMS = 64
PHOTOS = {
    "IMG_0001.jpg": (230, 0, 0),
    "IMG_0002.jpg": (0, 210, 0),
    "IMG_0003.jpg": (0, 0, 230),
}
"""Photos by colour: red, green, blue. Named like a camera does, so only their colour finds them.
Pure colours: the fake image model scores a red photo near 0 for "green", under the threshold."""
TICKET = (
    "Boarding pass: gate closes at noon, passenger seat by the window\n"
    "שער העלייה למטוס נסגר בצהריים"
)
"""The text "in" the blue photo."""
DATED = {
    "greenhouse new.md": ("greenhouse orchids need misting", date.today() - timedelta(days=1)),
    "greenhouse old.md": ("greenhouse orchids need repotting", date(2020, 5, 5)),
}
"""Notes with a known last change, for searches with a date in them."""
_REPORTS = pytest.StashKey[dict[str, pytest.TestReport]]()


class BlueTicketReader(FakePageReader):
    """Finds text in the blue photo only."""

    def read(self, image: Image.Image, *, min_words: int = 1) -> PageText:
        pixel = image.getpixel((0, 0))
        blue = isinstance(pixel, tuple) and pixel[2] > 200 and pixel[0] < 60
        return PageText(TICKET, 0.95) if blue else PageText("", 0.0)


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture(scope="session")
def settings(tmp_path_factory: pytest.TempPathFactory) -> Settings:
    data = tmp_path_factory.mktemp("index")
    photos = tmp_path_factory.mktemp("photos") / "Camera Roll"
    photos.mkdir()
    for name, colour in PHOTOS.items():
        Image.new("RGB", (320, 240), colour).save(photos / name)
    dated = tmp_path_factory.mktemp("dated") / "Garden"
    dated.mkdir()
    for name, (text, day) in DATED.items():
        (dated / name).write_text(text, encoding="utf-8")
        noon = datetime(day.year, day.month, day.day, 12).timestamp()
        os.utime(dated / name, (noon, noon))
    roots = [folder.resolve() for folder in (CORPUS, *HEBREW_CORPORA, photos, dated)]
    settings = Settings(
        index=IndexSettings(roots=roots),
        storage=StorageSettings(db_path=data / "index.db", vectors_path=data / "vectors.usearch"),
        # By words and names: the fake model's "meaning" is noise, which would make the order of
        # results a coin toss. These tests check the page; ranking quality with the real model is
        # the quality gate's job (eval/, CI job quality-gate).
        search=SearchSettings(mode="lexical"),
    )
    conn = connect(settings.storage.db_path)
    try:
        index_folders(
            roots,
            conn=conn,
            embedder=FakeEmbedder(DIMS),
            settings=settings,
            image_model=FakeImageEmbedder(),
            page_reader=BlueTicketReader(),
        )
    finally:
        conn.close()
    return settings


@pytest.fixture(autouse=True)
def model_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An empty model cache of the test's own: the page can delete models, and the real cache is
    shared with other programs. (The server runs in this process, on a thread.)"""
    cache = tmp_path / "hub"
    cache.mkdir()
    monkeypatch.setattr(constants, "HF_HUB_CACHE", str(cache))
    return cache


@pytest.fixture(scope="session")
def site(settings: Settings, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Site]:
    recorded = Recorded()
    service = SearchService(
        settings,
        FakeEmbedder(DIMS),
        opener=recorded.opened.append,
        revealer=recorded.revealed.append,
        image_model=FakeImageEmbedder(),
        translate=FakeTranslator({"מכונית": "car", "אדומה": "red"}).translate,
    )
    indexer = Indexer(settings=lambda: service.settings, embedder=lambda: FakeEmbedder(DIMS))
    config_file = tmp_path_factory.mktemp("config") / "config.yaml"
    library = Library(service, indexer, config_file)
    port = free_port()

    def stopped() -> None:  # on the server's thread, which owns the service's connection
        library.stop(10)
        service.close()

    server = BackgroundServer(
        create_app(service, token=TOKEN, port=port, library=library), port, stopped
    )
    server.start()
    try:
        yield Site(f"http://127.0.0.1:{port}/?token={TOKEN}", recorded, CORPUS.resolve())
    finally:
        server.stop()


@pytest.fixture(scope="session")
def playwright() -> Iterator[Playwright]:
    with sync_playwright() as playwright:
        yield playwright


@pytest.fixture(scope="session")
def browser(playwright: Playwright) -> Iterator[Browser]:
    browser = playwright.chromium.launch()
    yield browser
    browser.close()


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(
    item: pytest.Item,
) -> Generator[None, pytest.TestReport, pytest.TestReport]:
    """Keep each phase's report on the test, so ``page`` knows at teardown whether it failed."""
    report = yield
    item.stash.setdefault(_REPORTS, {})[report.when] = report
    return report


@pytest.fixture
def page(browser: Browser, site: Site, request: pytest.FixtureRequest) -> Iterator[Page]:
    """A fresh page (its own cookies) with the search page open, logged in like the window."""
    context = browser.new_context(viewport={"width": 1100, "height": 700})
    context.tracing.start(screenshots=True, snapshots=True)
    page = context.new_page()
    page.goto(site.url)
    yield page
    reports = request.node.stash.get(_REPORTS, {})
    if any(report.failed for report in reports.values()):
        folder = RESULTS / re.sub(r"[^\w.-]+", "_", request.node.nodeid)
        folder.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=folder / "screenshot.png", full_page=True)
        context.tracing.stop(path=folder / "trace.zip")
    else:
        context.tracing.stop()
    context.close()
