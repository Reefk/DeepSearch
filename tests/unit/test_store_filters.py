"""Which files a query's filters keep: type and last-change date (store/filters.py)."""

import hashlib
import os
import sqlite3
from collections.abc import Iterator
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from deepsearch.search.query_parser import parse
from deepsearch.store.catalog import FileFacts, folders_inside, write_file, write_name_only
from deepsearch.store.db import connect
from deepsearch.store.filters import FileFilter, matching_contents, matching_files


@pytest.fixture
def db(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    conn = connect(tmp_path / "index.db")
    yield conn
    conn.close()  # Windows can't delete the temp folder while the file is open


def ns(when: datetime) -> int:
    """A time as ``files.mtime_ns`` stores it. A naive time is local, like the filter's days."""
    return int(when.timestamp()) * 1_000_000_000


def add(conn: sqlite3.Connection, path: str, when: datetime, *, same_as: str | None = None) -> int:
    """Store a file changed at ``when``, with its own content or the same content as ``same_as``."""
    content = hashlib.sha256((same_as or path).encode("utf-8")).hexdigest()
    ext = path.rsplit(".", 1)[-1]
    facts = FileFacts(path=path, ext=ext, size=10, mtime_ns=ns(when), content_hash=content)
    return write_file(conn, facts, []).file_id


SUMMER = FileFilter(date_from=date(2026, 4, 1), date_to=date(2026, 9, 30))


def test_an_empty_filter_keeps_every_file_without_a_query(db: sqlite3.Connection) -> None:
    add(db, "C:/docs/a.pdf", datetime(2026, 5, 1, tzinfo=UTC))
    assert matching_files(db, FileFilter()) is None
    assert matching_contents(db, FileFilter()) is None


def test_the_type_filter_keeps_only_those_extensions(db: sqlite3.Connection) -> None:
    pdf = add(db, "C:/docs/a.pdf", datetime(2026, 5, 1, tzinfo=UTC))
    docx = add(db, "C:/docs/b.docx", datetime(2026, 5, 1, tzinfo=UTC))
    add(db, "C:/docs/c.txt", datetime(2026, 5, 1, tzinfo=UTC))
    assert matching_files(db, FileFilter(ext=("pdf", "docx", "doc"))) == {pdf, docx}
    assert matching_files(db, FileFilter(ext=(".PDF",))) == {pdf}  # any case, with or without dot


def test_the_folder_filter_keeps_files_at_any_depth_and_no_look_alike(
    db: sqlite3.Connection,
) -> None:
    root = Path("C:/docs") if os.name == "nt" else Path("/docs")
    when = datetime(2026, 5, 1, tzinfo=UTC)
    kept = {
        add(db, str(root / "עבודה" / name), when) for name in ("a.txt", str(Path("deep") / "b.txt"))
    }
    add(db, str(root / "עבודה ישנה" / "c.txt"), when)  # the same start, another folder
    add(db, str(root / "d.txt"), when)

    assert matching_files(db, FileFilter(folder=str(root / "עבודה"))) == kept
    assert len(matching_files(db, FileFilter(folder=str(root))) or ()) == 4
    assert folders_inside(db, str(root), 10) == ["עבודה", "עבודה ישנה"]
    assert folders_inside(db, str(root), 1) == ["עבודה"]


def test_a_percent_or_underscore_in_a_folder_name_is_only_a_letter(db: sqlite3.Connection) -> None:
    root = Path("C:/docs") if os.name == "nt" else Path("/docs")
    when = datetime(2026, 5, 1, tzinfo=UTC)
    mine = add(db, str(root / "100%_done" / "a.txt"), when)
    add(db, str(root / "100 xdone" / "b.txt"), when)

    assert matching_files(db, FileFilter(folder=str(root / "100%_done"))) == {mine}


def test_both_ends_of_the_date_range_are_whole_days(db: sqlite3.Connection) -> None:
    first = add(db, "C:/docs/first.txt", datetime(2026, 4, 1, 0, 0, tzinfo=UTC))
    last = add(db, "C:/docs/last.txt", datetime(2026, 9, 30, 23, 59, 59, tzinfo=UTC))
    add(db, "C:/docs/before.txt", datetime(2026, 3, 31, 23, 59, 59, tzinfo=UTC))
    add(db, "C:/docs/after.txt", datetime(2026, 10, 1, 0, 0, tzinfo=UTC))
    assert matching_files(db, SUMMER, tz=UTC) == {first, last}


def test_days_are_in_local_time_by_default(db: sqlite3.Connection) -> None:
    late = add(db, "C:/docs/late.txt", datetime(2026, 9, 30, 23, 30))  # local: still September
    add(db, "C:/docs/next.txt", datetime(2026, 10, 1, 0, 30))  # local: already October
    assert matching_files(db, SUMMER) == {late}


def test_an_open_ended_range(db: sqlite3.Connection) -> None:
    old = add(db, "C:/docs/old.txt", datetime(2020, 1, 1, tzinfo=UTC))
    new = add(db, "C:/docs/new.txt", datetime(2026, 12, 1, tzinfo=UTC))
    assert matching_files(db, FileFilter(date_from=date(2026, 1, 1)), tz=UTC) == {new}
    assert matching_files(db, FileFilter(date_to=date(2025, 12, 31)), tz=UTC) == {old}


def test_type_and_date_must_both_pass(db: sqlite3.Connection) -> None:
    keep = add(db, "C:/docs/summer.pdf", datetime(2026, 7, 1, tzinfo=UTC))
    add(db, "C:/docs/winter.pdf", datetime(2026, 1, 1, tzinfo=UTC))
    add(db, "C:/docs/summer.docx", datetime(2026, 7, 1, tzinfo=UTC))
    both = FileFilter(ext=("pdf",), date_from=SUMMER.date_from, date_to=SUMMER.date_to)
    assert matching_files(db, both, tz=UTC) == {keep}


def test_copies_share_a_content_but_only_the_passing_file_is_kept(db: sqlite3.Connection) -> None:
    pdf = add(db, "C:/docs/report.pdf", datetime(2026, 7, 1, tzinfo=UTC))
    add(db, "C:/backup/report.txt", datetime(2026, 7, 1, tzinfo=UTC), same_as="C:/docs/report.pdf")
    content = db.execute("SELECT content_id FROM files WHERE id = ?", (pdf,)).fetchone()[0]
    only_pdf = FileFilter(ext=("pdf",))
    assert matching_files(db, only_pdf) == {pdf}
    assert matching_contents(db, only_pdf) == {content}


def test_a_file_known_by_name_only_has_no_content_to_search(db: sqlite3.Connection) -> None:
    facts = FileFacts(
        path="C:/docs/scan.pdf", ext="pdf", size=10, mtime_ns=ns(datetime(2026, 7, 1, tzinfo=UTC)),
        content_hash=None,
    )  # fmt: skip
    name_only = write_name_only(db, facts).file_id
    assert matching_files(db, FileFilter(ext=("pdf",))) == {name_only}
    assert matching_contents(db, FileFilter(ext=("pdf",))) == frozenset()


@pytest.mark.parametrize(
    "file_filter",
    [
        FileFilter(date_from=date(1969, 12, 31), date_to=date(1970, 1, 1)),  # local time pre-1970
        FileFilter(date_from=date(2026, 1, 1), date_to=date.max),
    ],
)
def test_extreme_days_do_not_break(db: sqlite3.Connection, file_filter: FileFilter) -> None:
    add(db, "C:/docs/a.txt", datetime(2026, 5, 1, tzinfo=UTC))
    assert matching_files(db, file_filter) is not None


def test_a_parsed_query_filters_the_index(db: sqlite3.Connection) -> None:
    """From words to files: "PDFs from last summer" on 2026-12-16."""
    keep = add(db, "C:/docs/budget.pdf", datetime(2026, 7, 15, 12, 0))
    add(db, "C:/docs/budget-winter.pdf", datetime(2026, 1, 15, 12, 0))
    add(db, "C:/docs/budget.docx", datetime(2026, 7, 15, 12, 0))
    query = parse("PDFs from last summer", date(2026, 12, 16))
    assert matching_files(db, query.file_filter()) == {keep}
    assert parse("budget", date(2026, 12, 16)).file_filter().is_empty
