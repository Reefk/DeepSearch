"""Word (.docx) extraction: paragraphs and tables in order, merged cells, errors."""

from pathlib import Path

import docx
import pytest
from corpus_content import DOCUMENTS, DocxDoc
from docx.document import Document as DocxDocument

from deepsearch.ingest import fs
from deepsearch.ingest.extract import ExtractionError, Locator, Segment, extract, office

CORPUS = Path(__file__).parents[1] / "fixtures" / "corpus" / "en"
DOCX_DOCS = [doc for doc in DOCUMENTS if isinstance(doc, DocxDoc)]


def expected_blocks(doc: DocxDoc) -> list[str]:
    """The title, then each paragraph, and each table as `` | ``-separated rows."""
    blocks = [doc.title]
    for block in doc.blocks:
        if isinstance(block, str):
            blocks.append(block)
        else:
            blocks.append("\n".join(" | ".join(row) for row in block))
    return blocks


@pytest.mark.parametrize("doc", DOCX_DOCS, ids=lambda doc: doc.name)
def test_corpus_files_come_back_block_by_block(doc: DocxDoc) -> None:
    segments = extract(CORPUS / doc.name)
    assert [s.text for s in segments] == expected_blocks(doc)
    assert [s.locator for s in segments] == [
        Locator("paragraph", n, n) for n in range(1, len(segments) + 1)
    ]


def test_the_invoice_table_keeps_its_identifier() -> None:
    text = "\n".join(s.text for s in extract(CORPUS / "work/invoices/invoice-INV-2024-11.docx"))
    assert "INV-2024-11" in text


def save(document: DocxDocument, path: Path) -> Path:
    document.save(str(path))
    return path


def test_empty_paragraphs_are_skipped_but_still_counted(tmp_path: Path) -> None:
    document = docx.Document()
    for text in ["first", "", "   ", "fourth"]:
        document.add_paragraph(text)
    segments = extract(save(document, tmp_path / "gaps.docx"))
    assert segments == [
        Segment("first", Locator("paragraph", 1, 1)),
        Segment("fourth", Locator("paragraph", 4, 4)),
    ]


def test_a_merged_cell_is_written_once(tmp_path: Path) -> None:
    document = docx.Document()
    table = document.add_table(rows=2, cols=3)
    merged = table.cell(0, 0).merge(table.cell(0, 1))
    merged.text = "Quarterly total"
    table.cell(0, 2).text = "Q3"
    for column, text in enumerate(["6", "6", "12"]):
        table.cell(1, column).text = text  # equal neighbours that are NOT merged stay
    [segment] = extract(save(document, tmp_path / "merged.docx"))
    assert segment.text == "Quarterly total | Q3\n6 | 6 | 12"


def test_hebrew_and_mixed_text_is_kept(tmp_path: Path) -> None:
    document = docx.Document()
    document.add_paragraph("סיכום הפגישה: התקציב של Q3 אושר ב-15%")
    [segment] = extract(save(document, tmp_path / "hebrew.docx"))
    assert segment.text == "סיכום הפגישה: התקציב של Q3 אושר ב-15%"


@pytest.mark.parametrize(
    "content",
    [b"", b"plain text, not a zip", b"PK\x03\x04 broken zip"],
    ids=["empty", "text", "zip"],
)
def test_a_file_that_is_not_a_docx_is_an_extraction_error(tmp_path: Path, content: bytes) -> None:
    (tmp_path / "fake.docx").write_bytes(content)
    with pytest.raises(ExtractionError, match="Not a readable Word"):
        extract(tmp_path / "fake.docx")


def test_a_file_that_unpacks_to_too_much_is_not_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = save(docx.Document(), tmp_path / "bomb.docx")
    monkeypatch.setattr(office, "MAX_UNPACKED_BYTES", 100)

    with pytest.raises(ExtractionError, match="too much"):
        extract(path)


def test_long_paths_and_upper_case_extensions_work(tmp_path: Path) -> None:
    folder = tmp_path.joinpath(*["a-folder-with-a-long-name-" + "x" * 24] * 6)
    Path(fs.fs_path(folder)).mkdir(parents=True)
    file = folder / "REPORT.DOCX"
    assert len(str(file)) > 260
    document = docx.Document()
    document.add_paragraph("deep text")
    document.save(fs.fs_path(file))
    assert [s.text for s in extract(file)] == ["deep text"]
