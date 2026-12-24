"""Tables: Excel workbooks (.xlsx, .xlsm) and CSV files.

Search needs to know what a table is about, not every number in it, so only the first ``max_rows``
rows of each sheet are read (``index.table_rows``): a large data file would otherwise fill the
index and push documents down. After ``MAX_CHARS`` of text, the rest of a sheet is left out too,
and of the sheets after it only the name and the first row are read.

The rows are cut into blocks, and each block starts with the table's first row, usually the column
names, so a value is found together with what it means.

A table with a password column isn't read at all: browsers and password managers export saved
passwords as CSV files, and the index isn't encrypted. The file is still found by its name.
"""

import csv
import datetime
import io
import warnings
from collections.abc import Iterable, Iterator, Sequence
from itertools import accumulate, islice
from pathlib import Path

from deepsearch.ingest.extract.base import ExtractionError, Locator, Segment, clean_text
from deepsearch.ingest.extract.office import office_bytes
from deepsearch.ingest.extract.plain_text import decode
from deepsearch.ingest.fs import fs_path

DEFAULT_ROWS = 200
BLOCK_ROWS = 20
"""Rows in one segment, after the repeated first row."""
MAX_COLUMNS = 50
MAX_CHARS = 30_000
"""How much text one file gives (about 40 chunks of numbers): 200 rows can be 50 columns wide."""
CSV_BYTES = 1024 * 1024
"""How much of a CSV file is read: far more than its first rows need."""
DELIMITERS = ",;\t|"
PASSWORD_COLUMNS = frozenset(
    {"password", "passwords", "passwd", "login_password", "login password", "סיסמה", "סיסמא"}
)
"""Column names, compared in lower case and as a whole: "Password policy" is an ordinary column."""

Row = tuple[int, str]
"""A row's number in its sheet or file, and its text."""


def extract_xlsx(path: Path, max_rows: int = DEFAULT_ROWS) -> list[Segment]:
    """Each sheet's first rows, under the sheet's name; the locator is the sheet's number.
    A formula gives the value Excel saved for it."""
    import openpyxl  # here: it takes 0.3 s, and the app loads this module at every start

    data = office_bytes(path)
    segments: list[Segment] = []
    room = MAX_CHARS
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # styles and extensions openpyxl doesn't know
            book = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
            try:
                for number, sheet in enumerate(book.worksheets, start=1):
                    values = sheet.iter_rows(max_col=MAX_COLUMNS, values_only=True)
                    # Empty rows count too: a sheet can have a million formatted, empty ones.
                    rows = _rows(enumerate(islice(values, max_rows), start=1))
                    for block in _blocks(rows):
                        lines = [line for _, line in (block if room > 0 else block[:1])]
                        text = "\n".join([clean_text(sheet.title), *lines])
                        segments.append(Segment(text, Locator("sheet", number, number)))
                        room -= len(text)
                        if room <= 0:
                            break
            finally:
                book.close()
    except Exception as exc:  # openpyxl raises many kinds; all mean "not a readable .xlsx"
        raise ExtractionError(f"Not a readable Excel (.xlsx) file: {exc}") from exc
    return segments


def extract_csv(path: Path, max_rows: int = DEFAULT_ROWS) -> list[Segment]:
    """The file's first rows; the locator is their line numbers."""
    with Path(fs_path(path)).open("rb") as file:
        data = file.read(CSV_BYTES)
        if file.read(1):  # there is more: drop the line that was cut
            data = data[: data.rfind(b"\n") + 1] or data
    if not data.strip():
        return []
    text = decode(data)
    csv.field_size_limit(CSV_BYTES)  # a long text in one cell is no error
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=_delimiter(text))
    try:
        rows = _rows((reader.line_num, row[:MAX_COLUMNS]) for row in islice(reader, max_rows))
        blocks = list(_blocks(rows))
    except csv.Error as exc:
        raise ExtractionError(f"Not a readable CSV file: {exc}") from exc
    kept = list(accumulate(sum(len(line) for _, line in block) for block in blocks))
    blocks = [
        block for block, so_far in zip(blocks, [0, *kept], strict=False) if so_far < MAX_CHARS
    ]
    # A later block's first line is the repeated row of names; its place is that of its own rows.
    return [
        Segment(
            "\n".join(line for _, line in block),
            Locator("line", block[min(index, 1)][0], block[-1][0]),
        )
        for index, block in enumerate(blocks)
    ]


def _delimiter(text: str) -> str:
    """The character between the columns: the one the first line has most of. (``csv.Sniffer``
    looks for patterns and is easily wrong on a file with long texts.)"""
    first = text.lstrip().split("\n", 1)[0]
    return max(DELIMITERS, key=first.count)  # a tie, such as none at all: the comma


def _rows(numbered: Iterable[tuple[int, Sequence[object]]]) -> Iterator[Row]:
    """Rows as text, cells separated by `` | ``; empty rows are left out."""
    for number, values in numbered:
        cells = [_cell(value) for value in values]
        while cells and not cells[-1]:
            cells.pop()
        if any(cells):
            yield number, " | ".join(cells)


def _cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, datetime.datetime) and value.time() == datetime.time():
        return value.date().isoformat()  # Excel keeps a date as midnight of that day
    return " ".join(clean_text(str(value)).split())


def _blocks(rows: Iterator[Row]) -> Iterator[list[Row]]:
    """The first row and the ``BLOCK_ROWS`` after it, then the first row again with the next.
    Nothing for a table of passwords."""
    first = next(rows, None)
    if first is None:
        return
    names = {name.strip().lower() for name in first[1].split(" | ")}
    if names & PASSWORD_COLUMNS:
        return
    block = list(islice(rows, BLOCK_ROWS))
    yield [first, *block]
    while block := list(islice(rows, BLOCK_ROWS)):
        yield [first, *block]
