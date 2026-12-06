"""Generate the synthetic English test corpus into ``tests/fixtures/corpus/en/``.

The content lives in ``corpus_content.py``. The output is byte-for-byte deterministic, so
regenerating produces no git diff unless the content changes, and a unit test can check that
the committed files are up to date:

- PDF (reportlab): ``invariant`` mode fixes the document ID and dates; streams are not compressed.
- DOCX (python-docx): fixed document properties, and the zip is rewritten with fixed timestamps
  and a fixed "created on" system. Deflate output can still differ between zlib builds, so the
  test compares the unzipped parts of a DOCX, not its raw bytes.

Usage::

    uv run python tests/fixtures/generate_corpus.py [--out DIR]
"""

import argparse
import io
import sys
import zipfile
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape

from corpus_content import DOCUMENTS, DocxDoc, PdfDoc, TextDoc
from docx import Document
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer
from reportlab.platypus.flowables import Flowable

DEFAULT_OUT = Path(__file__).parent / "corpus" / "en"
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


def write_pdf(doc: PdfDoc, out_dir: Path) -> Path:
    styles = getSampleStyleSheet()
    story: list[Flowable] = [Paragraph(escape(doc.title), styles["Title"])]
    for page_number, paragraphs in enumerate(doc.pages):
        if page_number > 0:
            story.append(PageBreak())
        for text in paragraphs:
            story.append(Paragraph(escape(text), styles["BodyText"]))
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


def generate(out_dir: Path) -> list[Path]:
    """Write every document in ``DOCUMENTS`` to ``out_dir`` and return the paths."""
    written: list[Path] = []
    for doc in DOCUMENTS:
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
    parser = argparse.ArgumentParser(description="Generate the English test corpus.")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="output folder")
    args = parser.parse_args(argv)
    written = generate(args.out)
    sys.stdout.write(f"Wrote {len(written)} files to {args.out}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
