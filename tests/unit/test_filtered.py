"""How filters are shown (search/filtered.py); the searches are in the API's tests."""

from datetime import date

import pytest

from deepsearch.search.filtered import _with_related, date_label, type_label  # pyright: ignore[reportPrivateUsage]
from deepsearch.search.query_words import CATEGORY_EXTENSIONS
from deepsearch.search.results import NAME_LOCATOR, FileHit


def hits(*names: str) -> list[FileHit]:
    return [FileHit(name, 1.0, 0, NAME_LOCATOR, 0, 0, "") for name in names]


@pytest.mark.parametrize(
    ("good", "shown"),
    [
        (("a.pdf", "b.pdf"), ["a.pdf", "b.pdf", "x.docx", "c.pdf"]),
        (("b.pdf",), ["a.pdf", "b.pdf", "x.docx", "c.pdf"]),  # the PDFs keep their order
        ((), ["x.docx", "a.pdf", "b.pdf", "c.pdf"]),
        (("a.pdf", "b.pdf", "c.pdf"), ["a.pdf", "b.pdf", "c.pdf", "x.docx"]),
        (None, ["a.pdf", "b.pdf", "c.pdf", "x.docx"]),
    ],
)
def test_a_good_related_file_comes_before_files_that_dont_match(
    good: tuple[str, ...] | None, shown: list[str]
) -> None:
    asked = hits("a.pdf", "b.pdf", "c.pdf")

    merged = _with_related(asked, hits("x.docx"), 10, good=None if good is None else hits(*good))

    assert [hit.path for hit in merged] == shown


@pytest.mark.parametrize(
    ("ext", "label"),
    [
        ((), ""),
        (("pdf",), "PDF"),
        (("docx", "doc"), "DOCX, DOC"),
        (CATEGORY_EXTENSIONS["image"], "Image"),
        (CATEGORY_EXTENSIONS["document"], "Document"),
    ],
)
def test_type_label(ext: tuple[str, ...], label: str) -> None:
    assert type_label(ext) == label


@pytest.mark.parametrize(
    ("start", "end", "label"),
    [
        (None, None, ""),
        (date(2026, 12, 21), date(2026, 12, 21), "21 December 2026"),
        (date(2026, 11, 1), date(2026, 11, 30), "November 2026"),
        (date(2024, 2, 1), date(2024, 2, 29), "February 2024"),
        (date(2025, 1, 1), date(2025, 12, 31), "2025"),
        (date(2026, 4, 1), date(2026, 9, 30), "1 April 2026 - 30 September 2026"),
        (date(2026, 12, 13), date(2026, 12, 19), "13 December 2026 - 19 December 2026"),
    ],
)
def test_date_label(start: date | None, end: date | None, label: str) -> None:
    assert date_label(start, end) == label
