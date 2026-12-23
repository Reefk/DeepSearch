"""Scanned pages of a PDF: which pages need the page reader, and their pictures (Phase 12, ADR-012).

A page needs it when its own text can't be used:

* it has no text at all;
* it has only a few letters (a stamp such as "Scanned with ...") on a picture that fills most of
  the page;
* its text is mostly nonsense: some PDFs store Hebrew under the wrong letters, so it looks right on
  the screen but reads as "\u00f9\u00ec\u00e5\u00ed".

The files are only read, never changed.
"""

from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
from PIL import Image

from deepsearch.ingest.extract.base import ExtractionError, Locator, Segment, clean_text
from deepsearch.ingest.extract.plain_text import implausible_words
from deepsearch.ingest.fs import fs_path

DPI = 150
"""Dots per inch a page is drawn at. More was slower and read no better (ADR-012)."""
MAX_SIDE = 2500
"""The longest side of a page's picture, in pixels, whatever the page's size: at most ~19 MB."""
FEW_LETTERS = 100
PICTURE_SHARE = 0.5
"""A page with fewer letters than that is a scan if pictures cover this much of it."""
NONSENSE_SHARE = 0.3
"""A page with more nonsense words than this is read from its picture."""


def scanned_pages(path: Path, *, skip: set[int], limit: int) -> Iterator[tuple[int, Image.Image]]:
    """The first ``limit`` pages that need the page reader, as ``(page number, picture)``. Pages in
    ``skip`` were read before: they count, but aren't drawn."""
    data = Path(fs_path(path)).read_bytes()
    try:
        pdf = pdfium.PdfDocument(data)
    except pdfium.PdfiumError as exc:
        raise ExtractionError(f"Not a readable PDF: {exc}") from exc
    try:
        count = 0
        for index in range(len(pdf)):
            if count >= limit:
                return
            page = pdf[index]
            try:
                if index + 1 in skip:
                    count += 1
                elif _needs_reading(page):
                    count += 1
                    yield index + 1, _picture(page)
            finally:
                page.close()
    except pdfium.PdfiumError as exc:
        raise ExtractionError(f"A page of this PDF can't be read: {exc}") from exc
    finally:
        pdf.close()


def with_scans(segments: Sequence[Segment], pages: Mapping[int, str]) -> list[Segment]:
    """A PDF's own text and the text of its scanned pages, in page order. A scanned page's text
    takes the place of what the PDF stores for that page."""
    if not pages:
        return list(segments)
    own = [segment for segment in segments if segment.locator.start not in pages]
    read = [Segment(text, Locator("page", page, page)) for page, text in pages.items()]
    return sorted([*own, *read], key=lambda segment: segment.locator.start)


def _needs_reading(page: pdfium.PdfPage) -> bool:
    textpage = page.get_textpage()
    try:
        text = clean_text(textpage.get_text_range())
    finally:
        textpage.close()
    letters = sum(char.isalnum() for char in text)
    if letters == 0:
        return True
    if letters < FEW_LETTERS:
        return _picture_share(page) >= PICTURE_SHARE
    return implausible_words(text) > NONSENSE_SHARE * len(text.split())


def _picture_share(page: pdfium.PdfPage) -> float:
    """How much of the page its pictures cover (overlaps count twice: a scan in layers is one)."""
    width, height = page.get_size()
    covered = 0.0
    for picture in page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_IMAGE]):
        left, bottom, right, top = picture.get_bounds()
        covered += max(0.0, min(right, width) - max(left, 0)) * max(
            0.0, min(top, height) - max(bottom, 0)
        )
    return covered / max(width * height, 1.0)


def _picture(page: pdfium.PdfPage) -> Image.Image:
    scale = min(DPI / 72, MAX_SIDE / max(*page.get_size(), 1.0))
    bitmap = page.render(scale=scale)  # pyright: ignore[reportArgumentType] - its hint says int
    try:
        return bitmap.to_pil().convert("RGB")  # a copy: the bitmap's memory is freed here
    finally:
        bitmap.close()
