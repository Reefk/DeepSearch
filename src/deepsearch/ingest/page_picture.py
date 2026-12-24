"""One page of a PDF as a picture, for the search page's preview.

The page is drawn when it is asked for and never stored: it takes about 40 ms, and pictures of every
page would make the index many times larger. The search words are marked on it, like in the text.

PDFium must not be used from two threads at once, so one page is drawn at a time. (Indexing uses it
too, but in a process of its own.) The file is only read, never changed.
"""

import io
import threading
from collections.abc import Sequence
from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image, ImageChops, ImageDraw

from deepsearch.ingest.extract.base import ExtractionError
from deepsearch.ingest.fs import fs_path

MEDIA_TYPE = "image/jpeg"
"""WebP is half the size, but takes 230 ms to make instead of 11, and the picture only goes to this
computer's own window."""
WIDTH = 1400
"""Pixels across: sharp in the preview, also on a display scaled to 150%."""
MAX_HEIGHT = 2800
"""Of a very tall page; it gets narrower instead. At most ~12 MB in memory."""
QUALITY = 88
MARK_COLOUR = (255, 236, 153)
MAX_MARKS = 200
"""Marked places on one page: a common word on a full page."""

_one_at_a_time = threading.Lock()


def draw_page(path: Path, number: int, words: Sequence[str] = ()) -> bytes | None:
    """Page ``number`` (from 1) of the PDF as a JPEG, with ``words`` marked; None when there is no
    such page. Raises :class:`ExtractionError` for a PDF that can't be read."""
    with _one_at_a_time:
        data = Path(fs_path(path)).read_bytes()
        try:
            pdf = pdfium.PdfDocument(data)
        except pdfium.PdfiumError as exc:
            raise ExtractionError(f"Not a readable PDF: {exc}") from exc
        try:
            if not 1 <= number <= len(pdf):
                return None
            page = pdf[number - 1]
            try:
                picture = _picture(page, words)
            finally:
                page.close()
        except pdfium.PdfiumError as exc:
            raise ExtractionError(f"This page can't be drawn: {exc}") from exc
        finally:
            pdf.close()
    out = io.BytesIO()
    picture.save(out, "JPEG", quality=QUALITY)
    return out.getvalue()


def _picture(page: pdfium.PdfPage, words: Sequence[str]) -> Image.Image:
    width, height = page.get_size()
    scale = min(WIDTH / max(width, 1.0), MAX_HEIGHT / max(height, 1.0))
    bitmap = page.render(scale=scale)  # pyright: ignore[reportArgumentType] - its hint says int
    try:
        picture = bitmap.to_pil().convert("RGB")  # a copy: the bitmap's memory is freed here
        convert = bitmap.get_posconv(page)
        boxes = [
            (convert.to_bitmap(left, top), convert.to_bitmap(right, bottom))
            for left, bottom, right, top in _places(page, words)
        ]
    finally:
        bitmap.close()
    return _marked(picture, boxes)


def _places(page: pdfium.PdfPage, words: Sequence[str]) -> list[tuple[float, float, float, float]]:
    """Where ``words`` are on the page, in PDF points. A scanned page has no words to find."""
    places: list[tuple[float, float, float, float]] = []
    textpage = page.get_textpage()
    try:
        for word in _spellings(words):
            found = textpage.search(word, match_whole_word=True)
            try:
                while len(places) < MAX_MARKS and (at := found.get_next()) is not None:
                    index, count = at
                    places += [
                        textpage.get_rect(rect)
                        for rect in range(textpage.count_rects(index, count))
                    ]
            finally:
                found.close()
    finally:
        textpage.close()
    return places[:MAX_MARKS]


def _spellings(words: Sequence[str]) -> list[str]:
    """``words`` without repeats, and Hebrew ones also back to front: some PDFs store them so
    (``text/reversed_hebrew.py``)."""
    spelled: dict[str, None] = {}
    for word in words:
        if word:
            spelled[word.casefold()] = None
            if any("\u05d0" <= char <= "\u05ea" for char in word):
                spelled[word[::-1]] = None
    return list(spelled)


def _marked(
    picture: Image.Image, boxes: Sequence[tuple[tuple[int, int], tuple[int, int]]]
) -> Image.Image:
    """The picture with the boxes coloured as by a highlighter: the letters stay dark."""
    if not boxes:
        return picture
    ink = Image.new("RGB", picture.size, "white")
    pen = ImageDraw.Draw(ink)
    for (x1, y1), (x2, y2) in boxes:
        left, right, top, bottom = min(x1, x2), max(x1, x2), min(y1, y2), max(y1, y2)
        pen.rectangle((left - 2, top - 2, right + 2, bottom + 2), MARK_COLOUR)
    return ImageChops.multiply(picture, ink)
