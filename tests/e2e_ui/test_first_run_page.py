"""A first run's model download on the page, in a real browser (Phase 9, ADR-025): the progress
in Settings and the footer, the page moving on by itself once the model is there, and "Try
again" after a failure. Each test has a server of its own, with nothing indexed and download
processes that are fakes the test lets go."""

import socket
import threading
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path

import pytest
from playwright.sync_api import Browser, Page, expect

from deepsearch.api.app import create_app
from deepsearch.api.indexer import Indexer
from deepsearch.api.library import Library
from deepsearch.api.model_setup import ModelSetup
from deepsearch.api.service import SearchService
from deepsearch.core.config import SearchSettings, Settings, StorageSettings
from deepsearch.desktop.app import BackgroundServer
from deepsearch.ingest.worker import Message
from deepsearch.models.fake import FakeEmbedder

TOKEN = "e2e-first-run-token"
DIMS = 64
WAIT_SECONDS = 30.0
TIMEOUT_MS = 10_000


class FakeDownload:
    """Sends 100 of 500 MB, waits for the test's gate, then ``done`` (or ``failed``)."""

    def __init__(self, *, fail: str | None = None) -> None:
        self.gate = threading.Event()
        self.fail = fail

    def messages(self) -> Iterator[Message]:
        yield {"type": "progress", "done": 100_000_000, "total": 500_000_000, "received": 0}
        if not self.gate.wait(WAIT_SECONDS):
            return
        yield {"type": "failed", "message": self.fail} if self.fail else {"type": "done"}

    def kill(self) -> None:
        self.gate.set()

    def wait(self, timeout: float | None) -> bool:
        return True


@dataclass
class FirstRun:
    url: str
    downloads: list[FakeDownload]


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def serve(tmp_path: Path, downloads: list[FakeDownload]) -> Iterator[FirstRun]:
    settings = Settings(
        storage=StorageSettings(
            db_path=tmp_path / "index" / "index.db", vectors_path=tmp_path / "index" / "v.usearch"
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
        poll=0.05,
    )
    indexer = Indexer(
        settings=lambda: service.settings,
        embedder=lambda: FakeEmbedder(DIMS),
        wait_for_model=model.wait,
    )
    library = Library(service, indexer, tmp_path / "config" / "config.yaml", model)
    port = free_port()

    def stopped() -> None:  # on the server's thread, which owns the service's connection
        library.quit(10)
        service.close()

    server = BackgroundServer(
        create_app(service, token=TOKEN, port=port, library=library), port, stopped
    )
    server.start()
    library.keep_up_to_date()  # the app's start: the download begins
    try:
        yield FirstRun(f"http://127.0.0.1:{port}/?token={TOKEN}", downloads)
    finally:
        for download in downloads:
            download.gate.set()
        server.stop()


@pytest.fixture
def first_run(tmp_path: Path) -> Iterator[FirstRun]:
    yield from serve(tmp_path, [FakeDownload()])


@pytest.fixture
def failing_run(tmp_path: Path) -> Iterator[FirstRun]:
    failed = [FakeDownload(fail="Could not download: no internet") for _ in range(2)]
    for download in failed:
        download.gate.set()
    yield from serve(tmp_path, [*failed, FakeDownload()])


def open_page(browser: Browser, url: str) -> Page:
    context = browser.new_context(viewport={"width": 1100, "height": 700})
    page = context.new_page()
    page.goto(url)
    return page


def test_the_download_shows_in_settings_and_the_footer_then_clears(
    browser: Browser, first_run: FirstRun
) -> None:
    page = open_page(browser, first_run.url)
    settings = page.locator("#settings")  # a first run opens Settings by itself

    expect(settings).to_contain_text(
        "Downloading the search model (once): 100 of 500 MB", timeout=TIMEOUT_MS
    )
    expect(settings.locator("progress.download")).to_have_attribute("value", "100000000")
    expect(page.locator("#progress")).to_contain_text("Downloading the search model · 20%")

    first_run.downloads[0].gate.set()  # the download ends; the page polls and moves on

    expect(settings).not_to_contain_text("Downloading the search model", timeout=TIMEOUT_MS)
    expect(page.locator("#progress")).not_to_contain_text("search model", timeout=TIMEOUT_MS)
    page.context.close()


def test_try_again_after_a_failed_download(browser: Browser, failing_run: FirstRun) -> None:
    page = open_page(browser, failing_run.url)
    settings = page.locator("#settings")

    expect(settings).to_contain_text("Could not download: no internet", timeout=TIMEOUT_MS)
    expect(page.locator("#progress")).to_contain_text("Model download failed")

    settings.get_by_role("button", name="Try again").click()

    expect(settings).to_contain_text("Downloading the search model (once)", timeout=TIMEOUT_MS)
    failing_run.downloads[2].gate.set()
    run = settings.locator("#indexing")  # the note above it still says "Downloading ... again"
    expect(run).not_to_contain_text("Downloading the search model", timeout=TIMEOUT_MS)
    expect(run.get_by_role("button", name="Update index now")).to_be_visible()
    page.context.close()
