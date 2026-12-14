"""PDF files: the text of each page, read with PDFium (the PDF engine inside Chrome).

One segment per page that has text. Hebrew lines that the PDF stores reversed (visual order) are
put back in reading order (``text/reversed_hebrew.py``). A scanned page (only an image) has no
text until OCR (Phase 10), so a fully scanned PDF gives no segments. The file is read into memory
first, so no file handle stays open, and every PDFium object is closed explicitly.
"""

from pathlib import Path

import pypdfium2 as pdfium

from deepsearch.ingest.extract.base import ExtractionError, Locator, Segment, clean_text
from deepsearch.ingest.fs import fs_path
from deepsearch.text.reversed_hebrew import fix_reversed_hebrew


def extract_pdf(path: Path) -> list[Segment]:
    data = Path(fs_path(path)).read_bytes()
    try:
        pdf = pdfium.PdfDocument(data)
    except pdfium.PdfiumError as exc:
        raise ExtractionError(f"Not a readable PDF (damaged or password-protected): {exc}") from exc
    try:
        segments: list[Segment] = []
        for index in range(len(pdf)):
            text = fix_reversed_hebrew(clean_text(_page_text(pdf, index))).strip()
            if text:
                segments.append(Segment(text, Locator("page", index + 1, index + 1)))
        return segments
    except pdfium.PdfiumError as exc:
        raise ExtractionError(f"A page of this PDF can't be read: {exc}") from exc
    finally:
        pdf.close()


def _page_text(pdf: pdfium.PdfDocument, index: int) -> str:
    page = pdf[index]
    try:
        textpage = page.get_textpage()
        try:
            return textpage.get_text_range()  # lines end with "\r\n"; clean_text() unifies them
        finally:
            textpage.close()
    finally:
        page.close()
