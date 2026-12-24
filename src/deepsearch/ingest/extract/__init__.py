"""Text extraction: one extractor per file type, all returning segments with locators.

Usage: ``extract(path)``. A new file type is one new function plus one line in ``EXTRACTORS``;
callers don't change.
"""

from pathlib import Path

from deepsearch.ingest.extract.base import (
    ExtractionError,
    Extractor,
    Locator,
    LocatorKind,
    Segment,
    clean_text,
)
from deepsearch.ingest.extract.image import IMAGE_EXTENSIONS, extract_image
from deepsearch.ingest.extract.pdf import extract_pdf
from deepsearch.ingest.extract.plain_text import extract_text_file
from deepsearch.ingest.extract.slides import extract_pptx
from deepsearch.ingest.extract.tables import DEFAULT_ROWS, extract_csv, extract_xlsx
from deepsearch.ingest.extract.word import extract_docx

__all__ = [
    "EXTRACTORS",
    "ExtractionError",
    "Extractor",
    "Locator",
    "LocatorKind",
    "Segment",
    "clean_text",
    "extract",
]

TABLE_READERS = {"xlsx": extract_xlsx, "xlsm": extract_xlsx, "csv": extract_csv}
"""These also take how many rows to read."""

EXTRACTORS: dict[str, Extractor] = {
    "txt": extract_text_file,
    "md": extract_text_file,
    "docx": extract_docx,
    "pdf": extract_pdf,
    "pptx": extract_pptx,
    **TABLE_READERS,
    **dict.fromkeys(sorted(IMAGE_EXTENSIONS), extract_image),
}
"""File extension (lower case, no dot) -> extractor."""


def extract(path: Path, *, table_rows: int = DEFAULT_ROWS) -> list[Segment]:
    """The text of ``path`` as segments in reading order; ``[]`` if it has no text. Of a table,
    the first ``table_rows`` rows of each sheet.

    Raises :class:`ExtractionError` for a file that can't be read, so the caller can record the
    error and go on with the next file.
    """
    ext = path.suffix.lower().removeprefix(".")
    extractor = EXTRACTORS.get(ext)
    if extractor is None:
        raise ExtractionError(f"No extractor for .{ext} files")
    try:
        if ext in TABLE_READERS:
            return TABLE_READERS[ext](path, table_rows)
        return extractor(path)
    except OSError as exc:
        raise ExtractionError(f"Can't read the file: {exc.strerror or exc}") from exc
