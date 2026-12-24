"""Word (.docx) files: paragraphs and tables, in document order.

Each paragraph and each table becomes one segment. The locator counts the document's blocks
(paragraphs and tables, empty ones included), so it points at the same place the user sees.
Not read yet: headers, footers, footnotes, comments and text boxes.
"""

import io
from pathlib import Path

import docx
from docx.table import Table

from deepsearch.ingest.extract.base import ExtractionError, Locator, Segment, clean_text
from deepsearch.ingest.extract.office import office_bytes


def extract_docx(path: Path) -> list[Segment]:
    try:
        data = office_bytes(path)
    except ExtractionError as exc:
        raise ExtractionError(f"Not a readable Word (.docx) file: {exc}") from exc
    try:
        document = docx.Document(io.BytesIO(data))
    except Exception as exc:  # python-docx raises many kinds; all mean "not a readable .docx"
        raise ExtractionError(f"Not a readable Word (.docx) file: {exc}") from exc

    segments: list[Segment] = []
    for number, block in enumerate(document.iter_inner_content(), start=1):
        raw = table_text(block) if isinstance(block, Table) else block.text
        text = clean_text(raw).strip()
        if text:
            segments.append(Segment(text, Locator("paragraph", number, number)))
    return segments


def table_text(table: Table) -> str:
    """One line per row, cells separated by `` | ``; a merged cell is written once."""
    lines: list[str] = []
    for row in table.rows:
        cells: list[str] = []
        previous = None
        for cell in row.cells:
            # python-docx repeats a horizontally merged cell once per grid column; it is the same
            # XML element each time.
            if cell._tc is previous:  # pyright: ignore[reportPrivateUsage]
                continue
            previous = cell._tc  # pyright: ignore[reportPrivateUsage]
            cells.append(" ".join(cell.text.split()))
        line = " | ".join(cells)
        if line.strip(" |"):
            lines.append(line)
    return "\n".join(lines)
