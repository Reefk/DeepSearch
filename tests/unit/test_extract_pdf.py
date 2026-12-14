"""PDF extraction: text per page, page locators, empty pages, broken and locked files."""

from pathlib import Path

import pytest
from corpus_content import DOCUMENTS, PdfDoc
from corpus_content_he import HEBREW
from reportlab.pdfgen.canvas import Canvas

from deepsearch.ingest import fs
from deepsearch.ingest.extract import ExtractionError, Locator, extract

CORPUS = Path(__file__).parents[1] / "fixtures" / "corpus" / "en"
HEBREW_CORPUS = CORPUS.parent / "he"
PDF_DOCS = [doc for doc in DOCUMENTS if isinstance(doc, PdfDoc)]


def words(text: str) -> str:
    """Compare text without caring where the PDF wrapped its lines."""
    return " ".join(text.split())


def write_pdf(path: Path, pages: list[str], password: str | None = None) -> Path:
    """One line of text per page; an empty string makes a page with no text (like a scan)."""
    canvas = Canvas(str(path), encrypt=password)
    for text in pages:
        if text:
            canvas.drawString(72, 720, text)
        canvas.showPage()
    canvas.save()
    return path


@pytest.mark.parametrize("doc", PDF_DOCS, ids=lambda doc: doc.name)
def test_corpus_files_come_back_page_by_page(doc: PdfDoc) -> None:
    segments = extract(CORPUS / doc.name)
    expected = [list(paragraphs) for paragraphs in doc.pages]
    expected[0].insert(0, doc.title)
    assert [words(s.text) for s in segments] == [words(" ".join(page)) for page in expected]
    assert [s.locator for s in segments] == [
        Locator("page", n, n) for n in range(1, len(doc.pages) + 1)
    ]


def test_windows_line_endings_from_pdfium_are_unified() -> None:
    for segment in extract(CORPUS / "home/insurance/car-insurance-policy.pdf"):
        assert "\r" not in segment.text
        assert "\n" in segment.text  # the PDF's line breaks are kept as "\n"


def test_pages_without_text_are_skipped_but_keep_the_page_numbers(tmp_path: Path) -> None:
    pdf = write_pdf(tmp_path / "gap.pdf", ["first page", "", "third page"])
    assert [(s.text, s.locator.start) for s in extract(pdf)] == [
        ("first page", 1),
        ("third page", 3),
    ]


def test_a_pdf_with_no_text_at_all_gives_no_segments(tmp_path: Path) -> None:
    assert extract(write_pdf(tmp_path / "scanned.pdf", ["", ""])) == []


def test_a_password_protected_pdf_is_an_extraction_error(tmp_path: Path) -> None:
    pdf = write_pdf(tmp_path / "locked.pdf", ["secret plans"], password="hunter2")
    with pytest.raises(ExtractionError, match="password-protected"):
        extract(pdf)


@pytest.mark.parametrize(
    "content", [b"", b"plain text, not a PDF", b"%PDF-1.7\n broken"], ids=["empty", "text", "cut"]
)
def test_a_file_that_is_not_a_pdf_is_an_extraction_error(tmp_path: Path, content: bytes) -> None:
    (tmp_path / "fake.pdf").write_bytes(content)
    with pytest.raises(ExtractionError, match="Not a readable PDF"):
        extract(tmp_path / "fake.pdf")


def test_the_file_is_not_left_open(tmp_path: Path) -> None:
    pdf = write_pdf(tmp_path / "a.pdf", ["text"])
    extract(pdf)
    pdf.unlink()  # Windows refuses to delete a file that is still open


def test_long_paths_and_upper_case_extensions_work(tmp_path: Path) -> None:
    folder = tmp_path.joinpath(*["a-folder-with-a-long-name-" + "x" * 24] * 6)
    Path(fs.fs_path(folder)).mkdir(parents=True)
    file = folder / "SCAN.PDF"
    assert len(str(file)) > 260
    write_pdf(tmp_path / "short.pdf", ["deep text"]).replace(fs.fs_path(file))
    assert [s.text for s in extract(file)] == ["deep text"]


# ---------------------------------------------------------------- Hebrew

HEBREW_PDFS = [doc for doc in HEBREW if isinstance(doc, PdfDoc)]


@pytest.mark.parametrize("doc", HEBREW_PDFS, ids=lambda doc: doc.name)
def test_hebrew_pdfs_come_back_in_reading_order(doc: PdfDoc) -> None:
    """Also the one the PDF stores reversed (visual order): the extractor repairs it."""
    extracted = words(" ".join(s.text for s in extract(HEBREW_CORPUS / doc.name)))
    assert words(doc.title) in extracted
    assert words(doc.pages[0][0]) in extracted
