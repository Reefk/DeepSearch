"""PowerPoint (.pptx) files: one segment per slide, with its texts, tables and speaker notes."""

import io
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

from deepsearch.ingest.extract.base import ExtractionError, Locator, Segment, clean_text
from deepsearch.ingest.extract.office import office_bytes


def extract_pptx(path: Path) -> list[Segment]:
    import pptx  # here: it takes 0.2 s, and the app loads this module at every start

    data = office_bytes(path)
    segments: list[Segment] = []
    try:
        for number, slide in enumerate(pptx.Presentation(io.BytesIO(data)).slides, start=1):
            texts = list(_texts(slide.shapes))
            if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
                texts.append(slide.notes_slide.notes_text_frame.text)
            text = "\n".join(filter(None, (clean_text(text).strip() for text in texts)))
            if text:
                segments.append(Segment(text, Locator("slide", number, number)))
    except Exception as exc:  # python-pptx raises many kinds; all mean "not a readable .pptx"
        raise ExtractionError(f"Not a readable PowerPoint (.pptx) file: {exc}") from exc
    return segments


def _texts(shapes: Iterable[Any]) -> Iterator[str]:
    """The text of each shape, those inside groups included. ``Any``: the library's shape classes
    share these attributes, but not a type that says so."""
    for shape in shapes:
        if hasattr(shape, "shapes"):
            yield from _texts(shape.shapes)
        elif getattr(shape, "has_table", False):
            for row in shape.table.rows:
                yield " | ".join(" ".join(cell.text.split()) for cell in row.cells)
        elif shape.has_text_frame:
            yield shape.text_frame.text
