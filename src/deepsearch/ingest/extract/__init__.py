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

EXTRACTORS: dict[str, Extractor] = {
    "txt": extract_text_file,
    "md": extract_text_file,
    "docx": extract_docx,
    "pdf": extract_pdf,
    **dict.fromkeys(sorted(IMAGE_EXTENSIONS), extract_image),
}
"""File extension (lower case, no dot) -> extractor."""


def extract(path: Path) -> list[Segment]:
    """The text of ``path`` as segments in reading order; ``[]`` if it has no text.

    Raises :class:`ExtractionError` for a file that can't be read, so the caller can record the
    error and go on with the next file.
    """
    ext = path.suffix.lower().removeprefix(".")
    extractor = EXTRACTORS.get(ext)
    if extractor is None:
        raise ExtractionError(f"No extractor for .{ext} files")
    try:
        return extractor(path)
    except OSError as exc:
        raise ExtractionError(f"Can't read the file: {exc.strerror or exc}") from exc
