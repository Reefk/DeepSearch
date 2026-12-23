"""Text in scanned PDFs (Phase 12): which pages are read (ingest/scans.py), the scan pass of the
indexing run (ingest/pipeline.py) and what search finds afterwards. FakePageReader gives the
pages' texts."""

import io
import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest
from PIL import Image
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

from deepsearch.api.schemas import Result, SearchRequest
from deepsearch.api.service import SearchService
from deepsearch.core.config import (
    ChunkingSettings,
    ImageSettings,
    OcrSettings,
    Settings,
    StorageSettings,
    VectorIndexSettings,
)
from deepsearch.ingest.extract import ExtractionError, Locator, Segment
from deepsearch.ingest.pipeline import IndexingStopped, IndexReport, index_folders
from deepsearch.ingest.scans import MAX_SIDE, scanned_pages, with_scans
from deepsearch.models.fake import FakeEmbedder
from deepsearch.models.page_reader import FakePageReader, PageText
from deepsearch.models.registry import ModelError
from deepsearch.store.db import connect

TEXT = "This page has its own text, long enough to be used as it is: rent, dates and names. " * 2
SCAN = None
"""A page that is only a picture."""


def pdf(
    path: Path, *pages: str | None, stamp: str = "", size: tuple[float, float] = (595, 842)
) -> Path:
    """A PDF with a page per item: its text, or a picture over the whole page (``SCAN``), with
    ``stamp`` as real text on it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    picture = io.BytesIO()
    Image.new("RGB", (60, 80), (200, 200, 190)).save(picture, "PNG")
    canvas = Canvas(str(path), pagesize=size)
    for text in pages:
        if text is None:  # SCAN
            canvas.drawImage(ImageReader(picture), 0, 0, *size)
            canvas.drawString(40, 20, stamp)
        else:
            for row in range(0, len(text), 80):
                canvas.drawString(40, 780 - row // 4, text[row : row + 80])
        canvas.showPage()
    canvas.save()
    return path


@pytest.fixture
def root(tmp_path: Path) -> Path:
    folder = tmp_path / "מסמכים"
    folder.mkdir()
    return folder


@pytest.fixture
def settings(tmp_path: Path, root: Path) -> Settings:
    data = tmp_path / "data"
    base = Settings(
        storage=StorageSettings(db_path=data / "index.db", vectors_path=data / "vectors.index"),
        vector_index=VectorIndexSettings(kind="exact"),
        images=ImageSettings(search=False),
    )
    return base.model_copy(update={"index": base.index.model_copy(update={"roots": [root]})})


@pytest.fixture
def conn(settings: Settings) -> Iterator[sqlite3.Connection]:
    connection = connect(settings.storage.db_path)
    yield connection
    connection.close()


def index(
    root: Path,
    conn: sqlite3.Connection,
    settings: Settings,
    reader: FakePageReader | None,
    **options: object,
) -> IndexReport:
    return index_folders(
        [root],
        conn=conn,
        embedder=FakeEmbedder(),
        settings=settings,
        page_reader=reader,
        first_folders=(),
        **options,  # pyright: ignore[reportArgumentType]
    )


def status(conn: sqlite3.Connection, name: str) -> str:
    rows = conn.execute("SELECT path, status FROM files").fetchall()
    return next(str(row[1]) for row in rows if Path(row[0]).name == name)


def found(settings: Settings, query: str) -> list[Result]:
    service = SearchService(settings, FakeEmbedder())
    try:
        request = SearchRequest(query=query, mode="lexical")
        return service.search(request).results
    finally:
        service.close()


# --- which pages ---------------------------------------------------------------------------------


def numbers(path: Path, skip: set[int] | None = None, limit: int = 100) -> list[int]:
    return [number for number, _ in scanned_pages(path, skip=skip or set(), limit=limit)]


def test_only_pages_without_their_own_text_are_read(tmp_path: Path) -> None:
    assert numbers(pdf(tmp_path / "mixed.pdf", TEXT, SCAN, TEXT, SCAN)) == [2, 4]


def test_a_stamp_on_a_scan_does_not_hide_it(tmp_path: Path) -> None:
    assert numbers(pdf(tmp_path / "stamped.pdf", SCAN, stamp="Scanned with an app")) == [1]


def test_a_short_page_without_a_picture_is_not_a_scan(tmp_path: Path) -> None:
    assert numbers(pdf(tmp_path / "title.pdf", "Chapter one", TEXT)) == []


def test_a_page_whose_stored_text_is_nonsense_is_read(tmp_path: Path) -> None:
    """Hebrew stored under the wrong letters: it looks right, but its text can't be searched."""
    nonsense = "ùìåí òåìí æäå îñîê áòáøéú " * 6

    assert numbers(pdf(tmp_path / "broken.pdf", nonsense, TEXT)) == [1]


def test_pages_read_before_count_for_the_limit_but_are_not_drawn_again(tmp_path: Path) -> None:
    path = pdf(tmp_path / "long.pdf", *[SCAN] * 5)

    assert numbers(path, skip={1, 2}, limit=3) == [3]


def test_a_huge_page_is_drawn_smaller(tmp_path: Path) -> None:
    path = pdf(tmp_path / "poster.pdf", SCAN, size=(6000, 3000))

    [(_, picture)] = scanned_pages(path, skip=set(), limit=1)

    assert max(picture.size) <= MAX_SIDE + 1


def test_a_damaged_pdf_is_an_extraction_error(tmp_path: Path) -> None:
    path = tmp_path / "damaged.pdf"
    path.write_bytes(b"%PDF-1.7 not really")

    with pytest.raises(ExtractionError):
        numbers(path)


def test_the_text_of_a_scan_takes_the_place_of_the_pages_own() -> None:
    own = [Segment("one", Locator("page", 1, 1)), Segment("stamp", Locator("page", 2, 2))]

    merged = with_scans(own, {2: "read", 3: "more"})

    assert [(s.text, s.locator.start) for s in merged] == [("one", 1), ("read", 2), ("more", 3)]


# --- the scan pass -------------------------------------------------------------------------------


def test_text_that_is_only_in_a_scan_is_found_with_its_page(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    pdf(root / "contract.pdf", TEXT, SCAN)
    pdf(root / "letter.pdf", SCAN)
    reader = FakePageReader("the plumber's telephone number", "ביטוח דירה לשנת 2025")

    report = index(root, conn, settings, reader)

    assert (report.pages_scanned, report.scans, report.read) == (2, 2, 2)
    assert (status(conn, "contract.pdf"), status(conn, "letter.pdf")) == ("indexed", "indexed")
    places = {r.name: r.place for q in ("plumber", "ביטוח") for r in found(settings, q)}
    assert sorted(places) == ["contract.pdf", "letter.pdf"]
    assert places["letter.pdf"] == "page 1 (scan)"
    assert "(scan)" in places["contract.pdf"]


def test_a_page_of_its_own_text_is_not_called_a_scan(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    pdf(root / "contract.pdf", TEXT)

    index(root, conn, settings, FakePageReader("never read"))

    assert [r.place for r in found(settings, "rent")] == ["page 1"]


def test_pages_are_read_once(root: Path, conn: sqlite3.Connection, settings: Settings) -> None:
    pdf(root / "letter.pdf", SCAN)
    pdf(root / "text.pdf", TEXT)
    reader = FakePageReader("a letter from the bank")

    index(root, conn, settings, reader)
    again = index(root, conn, settings, reader)

    assert reader.pages_read == 1
    assert (again.pages_scanned, again.embedded, again.saves) == (0, 0, 0)


def test_copies_share_the_text_of_a_scan(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    original = pdf(root / "letter.pdf", SCAN)
    (root / "copy.pdf").write_bytes(original.read_bytes())
    reader = FakePageReader("a letter from the bank")

    index(root, conn, settings, reader)

    assert reader.pages_read == 1
    assert (status(conn, "letter.pdf"), status(conn, "copy.pdf")) == ("indexed", "indexed")


def test_a_stopped_run_goes_on_with_the_next_page(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    pdf(root / "long.pdf", SCAN, SCAN, SCAN)
    first = FakePageReader("page one", "page two", "page three")

    with pytest.raises(IndexingStopped):
        index(root, conn, settings, first, should_stop=lambda: first.pages_read == 2)
    second = FakePageReader("the third page about giraffes")
    index(root, conn, settings, second)

    assert (first.pages_read, second.pages_read) == (2, 1)
    assert [r.name for r in found(settings, "giraffes")] == ["long.pdf"]
    text = conn.execute("SELECT COUNT(*) FROM scanned_pages").fetchone()[0]
    assert text == 3


def test_text_the_model_was_not_sure_of_is_left_out(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    pdf(root / "drawing.pdf", SCAN)

    report = index(root, conn, settings, FakePageReader("xq zzkw", confidence=0.5))

    assert (report.pages_scanned, report.scans) == (1, 0)
    assert status(conn, "drawing.pdf") == "empty"


def test_only_the_first_pages_of_a_long_scan_are_read(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    pdf(root / "book.pdf", *[SCAN] * 4)
    limited = settings.model_copy(update={"ocr": OcrSettings(max_pages_per_file=2)})
    reader = FakePageReader("a page")

    index(root, conn, limited, reader)
    index(root, conn, limited, reader)

    assert reader.pages_read == 2


def test_a_model_that_cannot_be_downloaded_does_not_fail_the_run(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    pdf(root / "letter.pdf", SCAN)

    class Offline(FakePageReader):
        def read(self, image: Image.Image, *, min_words: int = 1) -> PageText:
            raise ModelError("no network")

    report = index(root, conn, settings, Offline())
    later = index(root, conn, settings, FakePageReader("a letter from the bank"))

    assert (report.pages_scanned, report.failed) == (0, 0)
    assert later.pages_scanned == 1  # tried again


def test_an_error_in_one_file_does_not_stop_the_others(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    pdf(root / "a.pdf", SCAN)
    pdf(root / "b.pdf", SCAN, SCAN)

    class Broken(FakePageReader):
        def read(self, image: Image.Image, *, min_words: int = 1) -> PageText:
            page = super().read(image, min_words=min_words)
            if self.pages_read == 1:
                raise RuntimeError("a strange picture")
            return page

    index(root, conn, settings, Broken("first", "second"))

    assert [r.name for r in found(settings, "second")] == ["b.pdf"]


def test_another_reader_reads_the_pages_again(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    pdf(root / "letter.pdf", SCAN)
    index(root, conn, settings, FakePageReader("old words"))

    index(root, conn, settings, FakePageReader("better words", key="new-reader"))

    assert found(settings, "old") == []
    assert [r.name for r in found(settings, "better")] == ["letter.pdf"]


def test_a_file_read_again_keeps_the_text_of_its_scans(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    """New chunk sizes: every file is read again, but not its slow pages."""
    pdf(root / "letter.pdf", SCAN)
    reader = FakePageReader("a letter from the bank")
    index(root, conn, settings, reader)
    smaller = settings.model_copy(
        update={"chunking": ChunkingSettings(max_tokens=64, overlap_tokens=8)}
    )

    index(root, conn, smaller, reader)

    assert reader.pages_read == 1
    assert [r.name for r in found(smaller, "bank")] == ["letter.pdf"]


def test_a_removed_file_takes_its_scanned_text_with_it(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    path = pdf(root / "letter.pdf", SCAN)
    index(root, conn, settings, FakePageReader("a letter from the bank"))
    path.unlink()

    index(root, conn, settings, FakePageReader())

    for table in ("scanned_pages", "scans"):
        assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0


def test_without_a_reader_scans_stay_without_text(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    pdf(root / "letter.pdf", SCAN)

    index(root, conn, settings, None)

    assert status(conn, "letter.pdf") == "empty"
