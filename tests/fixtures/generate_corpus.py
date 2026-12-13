"""Generate the synthetic test corpora into ``tests/fixtures/corpus/``: English (``en/``), and
from Phase 5 Hebrew (``he/``) and mixed Hebrew/English (``mixed/``).

The content lives in ``corpus_content.py`` and ``corpus_content_he.py``. The output is
byte-for-byte deterministic, so regenerating produces no git diff unless the content changes,
and a unit test can check that the committed files are up to date:

- PDF (reportlab): ``invariant`` mode fixes the document ID and dates; streams are not compressed.
  reportlab's built-in fonts have no Hebrew, so Hebrew runs use Noto Sans Hebrew
  (``fonts/``, SIL Open Font License 1.1) and the rest Helvetica. reportlab has no bidi, so a
  paragraph with Hebrew is wrapped here and each line is drawn in visual order, as PDF makers
  do; a PDF reader then extracts it in reading order. ``reversed_hebrew`` draws the lines in
  reading order instead: the PDF shows and extracts reversed, like broken PDFs in the wild.
- DOCX (python-docx): fixed document properties, and the zip is rewritten with fixed timestamps
  and a fixed "created on" system. Deflate output can still differ between zlib builds, so the
  test compares the unzipped parts of a DOCX, not its raw bytes.

Usage::

    uv run python tests/fixtures/generate_corpus.py [--root DIR]
"""

import argparse
import io
import re
import sys
import zipfile
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import cast
from xml.sax.saxutils import escape

from corpus_content import DOCUMENTS, DocxDoc, PdfDoc, TextDoc
from corpus_content_he import HEBREW, MIXED
from docx import Document
from reportlab.lib.enums import TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer
from reportlab.platypus.flowables import Flowable

CORPUS_ROOT = Path(__file__).parent / "corpus"
DEFAULT_OUT = CORPUS_ROOT / "en"
CORPORA: dict[str, Sequence[TextDoc | DocxDoc | PdfDoc]] = {
    "en": DOCUMENTS,
    "he": HEBREW,
    "mixed": MIXED,
}
HEBREW_FONT = "NotoSansHebrew"
HEBREW_FONT_FILE = Path(__file__).parent / "fonts" / "NotoSansHebrew-Regular.ttf"
LATIN_FONT = "Helvetica"  # the font of the default paragraph styles
LINE_WIDTH = 420  # points; the text frame of an A4 page with default margins is 439
HEBREW = "\u0590-\u05ff\ufb1d-\ufb4f"
HEBREW_RUN = re.compile(f"[{HEBREW}]+")
HEBREW_SPAN = re.compile(f"[{HEBREW}](?:[^A-Za-z0-9]*[{HEBREW}])?")
LEFT_TO_RIGHT_SPAN = re.compile(f"[A-Za-z0-9](?:[^{HEBREW}]*[A-Za-z0-9])?")
HEBREW_LETTER = re.compile("[\u05d0-\u05ea]")
LATIN_LETTER = re.compile("[A-Za-z]")
LETTER_WITH_MARKS = re.compile("(?s).[\u0591-\u05bd\u05bf\u05c1\u05c2\u05c4\u05c5\u05c7]*")
MIRROR = str.maketrans("()[]", ")(][")
AUTHOR = "DeepSearch test fixtures"
FIXED_DATETIME = datetime(2026, 1, 1)
FIXED_ZIP_TIME = (1980, 1, 1, 0, 0, 0)  # the earliest time a zip entry can store


def write_text(doc: TextDoc, out_dir: Path) -> Path:
    path = out_dir / doc.name
    path.write_bytes(doc.text.encode(doc.encoding))
    return path


def write_docx(doc: DocxDoc, out_dir: Path) -> Path:
    document = Document()
    props = document.core_properties
    props.title = doc.title
    props.author = AUTHOR
    props.last_modified_by = AUTHOR
    props.created = FIXED_DATETIME
    props.modified = FIXED_DATETIME
    props.revision = 1

    document.add_heading(doc.title, level=1)
    for block in doc.blocks:
        if isinstance(block, str):
            document.add_paragraph(block)
            continue
        header, *rows = block
        table = document.add_table(rows=1, cols=len(header))
        table.style = "Table Grid"
        for cell, text in zip(table.rows[0].cells, header, strict=True):
            cell.text = text
        for row in rows:
            for cell, text in zip(table.add_row().cells, row, strict=True):
                cell.text = text

    buffer = io.BytesIO()
    document.save(buffer)
    path = out_dir / doc.name
    path.write_bytes(_deterministic_zip(buffer.getvalue()))
    return path


def _deterministic_zip(data: bytes) -> bytes:
    """Rewrite a zip so that the same content always gives the same bytes."""
    output = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(data)) as source,
        zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as target,
    ):
        for entry in source.infolist():
            fixed = zipfile.ZipInfo(entry.filename, date_time=FIXED_ZIP_TIME)
            fixed.compress_type = zipfile.ZIP_DEFLATED
            fixed.create_system = 0  # otherwise 0 on Windows and 3 on Linux
            fixed.external_attr = 0
            target.writestr(fixed, source.read(entry.filename))
    return output.getvalue()


def markup(text: str) -> str:
    """Paragraph markup that sets each run of Hebrew in the Hebrew font."""
    parts: list[str] = []
    end = 0
    for match in HEBREW_RUN.finditer(text):
        parts.append(escape(text[end : match.start()]))
        parts.append(f'<font name="{HEBREW_FONT}">{escape(match.group())}</font>')
        end = match.end()
    parts.append(escape(text[end:]))
    return "".join(parts)


def text_width(text: str, size: float) -> float:
    """Width of a line in points, with Hebrew runs in the Hebrew font."""
    width = 0.0
    end = 0
    for match in HEBREW_RUN.finditer(text):
        width += stringWidth(text[end : match.start()], LATIN_FONT, size)
        width += stringWidth(match.group(), HEBREW_FONT, size)
        end = match.end()
    return width + stringWidth(text[end:], LATIN_FONT, size)


def wrap(text: str, size: float) -> list[str]:
    """Break a paragraph into lines that fit the page, in reading order."""
    lines: list[str] = []
    line = ""
    for word in text.split(" "):
        candidate = f"{line} {word}" if line else word
        if line and text_width(candidate, size) > LINE_WIDTH:
            lines.append(line)
            line = word
        else:
            line = candidate
    lines.append(line)
    return lines


def right_to_left(text: str) -> bool:
    """True if most letters are Hebrew: the paragraph reads right to left, as in a Word file."""
    return len(HEBREW_LETTER.findall(text)) >= len(LATIN_LETTER.findall(text))


def reverse(text: str) -> str:
    """Reverse a string letter by letter, keeping niqqud after its letter, mirroring brackets."""
    return "".join(reversed(LETTER_WITH_MARKS.findall(text))).translate(MIRROR)


def visual(line: str) -> str:
    """A line in visual order, as PDF makers draw right-to-left text: left to right on the page."""
    if right_to_left(line):
        return LEFT_TO_RIGHT_SPAN.sub(lambda match: reverse(match.group()), reverse(line))
    return HEBREW_SPAN.sub(lambda match: reverse(match.group()), line)


def paragraph(text: str, style: ParagraphStyle, reversed_hebrew: bool) -> Paragraph:
    if not HEBREW_RUN.search(text):
        return Paragraph(escape(text), style)
    # reportlab has no bidi: wrap first, then lay each line out on its own.
    lines = wrap(text, style.fontSize)
    if not reversed_hebrew:
        lines = [visual(line) for line in lines]
    rtl = right_to_left(text)
    alignment = TA_RIGHT if rtl and style.alignment == TA_LEFT else style.alignment
    hebrew_style = ParagraphStyle(f"{style.name}-he", parent=style, alignment=alignment)
    return Paragraph("<br/>".join(markup(line) for line in lines), hebrew_style)


def write_pdf(doc: PdfDoc, out_dir: Path) -> Path:
    if HEBREW_FONT not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(HEBREW_FONT, str(HEBREW_FONT_FILE)))
    styles = getSampleStyleSheet()
    title = cast(ParagraphStyle, styles["Title"])
    body = cast(ParagraphStyle, styles["BodyText"])
    story: list[Flowable] = [paragraph(doc.title, title, doc.reversed_hebrew)]
    for page_number, paragraphs in enumerate(doc.pages):
        if page_number > 0:
            story.append(PageBreak())
        for text in paragraphs:
            story.append(paragraph(text, body, doc.reversed_hebrew))
            story.append(Spacer(1, 6))

    buffer = io.BytesIO()
    SimpleDocTemplate(
        buffer,
        pagesize=A4,
        title=doc.title,
        author=AUTHOR,
        invariant=1,
        pageCompression=0,
    ).build(story)
    path = out_dir / doc.name
    path.write_bytes(buffer.getvalue())
    return path


def generate(
    out_dir: Path, documents: Sequence[TextDoc | DocxDoc | PdfDoc] = DOCUMENTS
) -> list[Path]:
    """Write every document of one corpus to ``out_dir`` and return the paths."""
    written: list[Path] = []
    for doc in documents:
        (out_dir / doc.name).parent.mkdir(parents=True, exist_ok=True)
        match doc:
            case TextDoc():
                written.append(write_text(doc, out_dir))
            case DocxDoc():
                written.append(write_docx(doc, out_dir))
            case PdfDoc():
                written.append(write_pdf(doc, out_dir))
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate the test corpora.")
    parser.add_argument("--root", type=Path, default=CORPUS_ROOT, help="folder of the corpora")
    args = parser.parse_args(argv)
    for name, documents in CORPORA.items():
        written = generate(args.root / name, documents)
        sys.stdout.write(f"Wrote {len(written)} files to {args.root / name}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
