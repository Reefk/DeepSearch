"""How filters are shown (search/filtered.py); the searches are in the API's tests."""

from datetime import date

import pytest

from deepsearch.search.filtered import date_label, type_label
from deepsearch.search.query_words import CATEGORY_EXTENSIONS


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
