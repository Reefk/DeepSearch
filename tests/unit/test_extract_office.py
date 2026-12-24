"""Excel, CSV and PowerPoint files, made here with the same libraries."""

import datetime
import zipfile
from pathlib import Path

import openpyxl
import pptx
import pytest
from pptx.util import Inches

from deepsearch.ingest.extract import office, tables
from deepsearch.ingest.extract.base import ExtractionError, Extractor
from deepsearch.ingest.extract.slides import extract_pptx
from deepsearch.ingest.extract.tables import extract_csv, extract_xlsx


def workbook(path: Path, **sheets: list[list[object]]) -> Path:
    book = openpyxl.Workbook()
    book.remove(book.worksheets[0])
    for title, rows in sheets.items():
        sheet = book.create_sheet(title)
        for row in rows:
            sheet.append(row)
    book.save(path)
    return path


def test_each_sheet_is_read_under_its_name(tmp_path: Path) -> None:
    path = workbook(
        tmp_path / "תקציב.xlsx",
        Budget=[["Item", "Cost", "Due"], ["Rent", 4200.0, datetime.datetime(2026, 3, 1)]],
        הוצאות=[["פריט", "סכום"], [None, None], ["חשמל", 310.5]],
    )

    first, second = extract_xlsx(path)

    assert first.text == "Budget\nItem | Cost | Due\nRent | 4200 | 2026-03-01"
    assert (first.locator.kind, first.locator.start) == ("sheet", 1)
    assert second.text == "הוצאות\nפריט | סכום\nחשמל | 310.5"
    assert second.locator.start == 2


def test_only_the_first_rows_are_read_and_every_block_has_the_column_names(tmp_path: Path) -> None:
    rows: list[list[object]] = [["Name", "Number"], *([f"person{n}", n] for n in range(1, 500))]
    path = workbook(tmp_path / "big.xlsx", People=rows)

    segments = extract_xlsx(path, max_rows=50)

    assert all(segment.text.startswith("People\nName | Number\n") for segment in segments)
    assert "person49 | 49" in segments[-1].text  # the names and 49 rows
    assert not any("person50" in segment.text for segment in segments)


def test_a_wide_table_gives_limited_text_and_later_sheets_their_names(tmp_path: Path) -> None:
    wide: list[list[object]] = [[n * 1000 + c for c in range(50)] for n in range(200)]
    path = workbook(tmp_path / "wide.xlsx", Numbers=wide, Later=[["Owner"], ["Dana"]])

    *numbers, later = extract_xlsx(path)

    assert tables.MAX_CHARS <= sum(len(s.text) for s in numbers) < tables.MAX_CHARS * 1.3
    assert later.text == "Later\nOwner"

    csv_path = tmp_path / "wide.csv"
    csv_path.write_text("\n".join(",".join(map(str, row)) for row in wide), encoding="utf-8")
    assert sum(len(s.text) for s in extract_csv(csv_path)) < tables.MAX_CHARS * 1.3


def test_a_very_long_csv_cell_is_read(tmp_path: Path) -> None:
    path = tmp_path / "letters.csv"
    path.write_text("name,letter\nDana," + "word " * 60_000, encoding="utf-8")

    (segment,) = extract_csv(path)

    assert segment.text.startswith("name | letter\nDana | word word")


def test_an_empty_workbook_has_no_text(tmp_path: Path) -> None:
    assert extract_xlsx(workbook(tmp_path / "empty.xlsx", Sheet1=[])) == []


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "cp1255"])
@pytest.mark.parametrize("delimiter", [",", ";", "\t"])
def test_a_hebrew_csv_is_read_in_any_encoding(
    tmp_path: Path, encoding: str, delimiter: str
) -> None:
    lines = [["שם", "עיר", "הערות"], ["דנה", "חיפה", "משלמת בזמן"], ["יוסי", "ירושלים", "שכר דירה"]]
    path = tmp_path / "דיירים.csv"
    path.write_bytes("\r\n".join(delimiter.join(line) for line in lines).encode(encoding))

    (segment,) = extract_csv(path)

    assert segment.text == "\n".join(" | ".join(line) for line in lines)
    assert (segment.locator.kind, segment.locator.start, segment.locator.end) == ("line", 1, 3)


def test_a_csv_block_points_to_its_own_lines(tmp_path: Path) -> None:
    path = tmp_path / "log.csv"
    path.write_text("day,note\n" + "".join(f"{n},n{n}\n" for n in range(1, 100)), encoding="utf-8")

    first, second = extract_csv(path, max_rows=31)

    assert (first.locator.start, first.locator.end) == (1, 21)
    assert second.text.startswith("day | note\n21 | n21\n")
    assert (second.locator.start, second.locator.end) == (22, 31)


def test_quotes_and_line_breaks_inside_a_csv_cell(tmp_path: Path) -> None:
    path = tmp_path / "notes.csv"
    path.write_text('name,note\n"Levi, Dana","first\nsecond"\n', encoding="utf-8")

    (segment,) = extract_csv(path)

    assert segment.text == "name | note\nLevi, Dana | first second"


def test_a_huge_csv_is_read_only_at_its_start(tmp_path: Path) -> None:
    path = tmp_path / "huge.csv"
    path.write_text("a,b\n" + "x,y\n" * 600_000 + "last,row\n", encoding="utf-8")

    segments = extract_csv(path, max_rows=1_000_000)

    assert not any("last" in segment.text for segment in segments)


@pytest.mark.parametrize(
    "columns",
    ["name,url,username,password,note", "folder,login_username,login_password", "אתר,סיסמה"],
)
def test_exported_passwords_are_not_read(tmp_path: Path, columns: str) -> None:
    rows = [columns.split(","), ["example.com", "me", "hunter2"]]
    path = tmp_path / "export.csv"
    path.write_text("\n".join(",".join(row) for row in rows), encoding="utf-8")

    assert extract_csv(path) == []
    book = workbook(tmp_path / "export.xlsx", Logins=[list(row) for row in rows], Other=[["Tea"]])
    assert [segment.text for segment in extract_xlsx(book)] == ["Other\nTea"]


def test_an_ordinary_column_about_passwords_is_read(tmp_path: Path) -> None:
    path = tmp_path / "policies.csv"
    path.write_text("Password policy,Owner\n12 characters,Dana\n", encoding="utf-8")

    assert "12 characters" in extract_csv(path)[0].text


def test_an_empty_csv_has_no_text(tmp_path: Path) -> None:
    (tmp_path / "empty.csv").write_text("\n", encoding="utf-8")

    assert extract_csv(tmp_path / "empty.csv") == []


def test_slides_with_a_table_a_group_and_notes(tmp_path: Path) -> None:
    deck = pptx.Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[5])
    assert slide.shapes.title is not None
    slide.shapes.title.text = "תוכנית שיווק"
    box = (Inches(1), Inches(2), Inches(4), Inches(1))
    table = slide.shapes.add_table(1, 2, *box).table
    table.cell(0, 0).text, table.cell(0, 1).text = "Q1", "Launch"
    slide.shapes.add_group_shape().shapes.add_textbox(*box).text_frame.text = "inside a group"
    notes = slide.notes_slide.notes_text_frame
    assert notes is not None
    notes.text = "thank the team"
    deck.slides.add_slide(deck.slide_layouts[6])  # nothing on it
    deck.save(str(tmp_path / "deck.pptx"))

    (segment,) = extract_pptx(tmp_path / "deck.pptx")

    assert segment.text == "תוכנית שיווק\nQ1 | Launch\ninside a group\nthank the team"
    assert (segment.locator.kind, segment.locator.start) == ("slide", 1)


@pytest.mark.parametrize("read", [extract_xlsx, extract_pptx])
def test_a_damaged_file_is_an_extraction_error(tmp_path: Path, read: Extractor) -> None:
    (tmp_path / "bad").write_bytes(b"not a zip")
    with zipfile.ZipFile(tmp_path / "other", "w") as archive:
        archive.writestr("hello.txt", "a zip, but no document")

    for name in ("bad", "other"):
        with pytest.raises(ExtractionError):
            read(tmp_path / name)


def test_a_file_that_unpacks_to_too_much_is_not_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = workbook(tmp_path / "bomb.xlsx", Sheet1=[["a"]])
    monkeypatch.setattr(office, "MAX_UNPACKED_BYTES", 100)

    with pytest.raises(ExtractionError, match="too much"):
        extract_xlsx(path)
