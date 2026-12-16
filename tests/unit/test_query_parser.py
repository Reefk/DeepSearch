"""Tests for the query parser (ROADMAP Phase 11, rules layer).

Two tables:

* the **practice table** below: the cases the rules are built on. Every one must pass.
* the **exam set** in ``eval/query_parser_cases.yaml``: written before the parser and never used to
  tune it. It must reach the 90% target (``test_exam_accuracy``).

Dates are inclusive. ``TODAY`` is a Wednesday; weeks start on Sunday.
"""

from datetime import date
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st

from deepsearch.search.query_parser import MONDAY, ParsedQuery, parse

REPO = Path(__file__).parents[2]
EXAM = REPO / "eval" / "query_parser_cases.yaml"
EXAM_TARGET = 0.9
EDGE = "\"'`.,;:!?()[]{}<>«»\u201c\u201d\u2018\u2019\u2026 "

TODAY = date(2026, 12, 16)  # a Wednesday

PDF = ("pdf",)
WORD = ("docx", "doc")
SLIDES = ("pptx", "ppt")
EXCEL = ("xlsx", "xls")


def case(
    query: str,
    text: str,
    *,
    category: str | None = None,
    ext: tuple[str, ...] = (),
    dates: tuple[str, str] | None = None,
) -> Any:
    expected = {
        "text": text,
        "category": category,
        "ext": list(ext),
        "date_from": dates[0] if dates else None,
        "date_to": dates[1] if dates else None,
    }
    return pytest.param(query, expected, id=query)


def same(query: str) -> Any:
    """A query that must come back unchanged, with no filter: a trap for the rules."""
    return case(query, query)


def doc(query: str, text: str, ext: tuple[str, ...] = (), **kwargs: Any) -> Any:
    return case(query, text, category="document", ext=ext, **kwargs)


PRACTICE = [
    # ------------------------------------------------------------ English: fixed date phrases
    case("notes from today", "notes", dates=("2026-12-16", "2026-12-16")),
    case("yesterday's meeting notes", "meeting notes", dates=("2026-12-15", "2026-12-15")),
    case("budget from the day before yesterday", "budget", dates=("2026-12-14", "2026-12-14")),
    case("invoices this week", "invoices", dates=("2026-12-13", "2026-12-16")),
    case("invoices last week", "invoices", dates=("2026-12-06", "2026-12-12")),
    case("reports from the past week", "reports", dates=("2026-12-09", "2026-12-16")),
    case("receipts this month", "receipts", dates=("2026-12-01", "2026-12-16")),
    case("receipts last month", "receipts", dates=("2026-11-01", "2026-11-30")),
    case("emails over the past month", "emails", dates=("2026-11-16", "2026-12-16")),
    case("taxes this year", "taxes", dates=("2026-01-01", "2026-12-16")),
    case("taxes last year", "taxes", dates=("2025-01-01", "2025-12-31")),
    case("thesis drafts from the past year", "thesis drafts", dates=("2025-12-16", "2026-12-16")),
    case("notes I edited recently", "notes", dates=("2026-11-16", "2026-12-16")),
    # ------------------------------------------------------------ English: seasons (padded)
    case("travel plans from last summer", "travel plans", dates=("2026-04-01", "2026-09-30")),
    case("ski trip last winter", "ski trip", dates=("2025-11-01", "2026-03-31")),
    case("garden notes in the spring", "garden notes", dates=("2026-02-01", "2026-06-30")),
    case("conference talks from fall 2025", "conference talks", dates=("2025-08-01", "2025-12-31")),
    case("winter 2025 heating bills", "heating bills", dates=("2024-11-01", "2025-03-31")),
    case(
        "photos from the summer of 2024",
        "",
        category="image",
        dates=("2024-04-01", "2024-09-30"),
    ),
    # ------------------------------------------------------------ English: months and years
    case("lab results in March", "lab results", dates=("2026-03-01", "2026-03-31")),
    case("lab results in March 2025", "lab results", dates=("2025-03-01", "2025-03-31")),
    case("payslips since October", "payslips", dates=("2026-10-01", "2026-12-16")),
    case("last December's report", "report", dates=("2025-12-01", "2025-12-31")),
    case("invoices in 2024", "invoices", dates=("2024-01-01", "2024-12-31")),
    case("projects since 2023", "projects", dates=("2023-01-01", "2026-12-16")),
    # ------------------------------------------------------------ English: "ago" and "the last N"
    case("notes from 5 days ago", "notes", dates=("2026-12-10", "2026-12-12")),
    case("a week ago", "", dates=("2026-12-05", "2026-12-13")),
    case("the contract from two months ago", "contract", dates=("2026-10-01", "2026-10-31")),
    case("logs from the last 3 days", "logs", dates=("2026-12-13", "2026-12-16")),
    # ------------------------------------------------------------ English: file types
    doc("pdf about mortgage rates", "mortgage rates", PDF),
    doc("word documents about the lease", "lease", WORD),
    doc("recipe text files", "recipe", ("txt",)),
    doc("readme markdown", "readme", ("md",)),
    doc("powerpoint on climate change", "climate change", SLIDES),
    doc("excel sheet of expenses", "expenses", EXCEL),
    doc("my slides", "", SLIDES),
    doc("slides about quarterly results", "quarterly results", SLIDES),
    case("photos of the wedding", "wedding", category="image"),
    case("voice memos from yesterday", "", category="audio", dates=("2026-12-15", "2026-12-15")),
    doc("all documents about insurance", "insurance"),
    doc("pdf or word files about taxes", "taxes", ("pdf", "docx", "doc")),
    # ------------------------------------------------------------ English: traps (no filter)
    same("presentation skills workshop"),
    same("photo editing tips"),
    same("recording studio rental"),
    same("word count limits"),
    same("summer school schedule"),
    same("notes from summer school"),
    same("the fall of rome essay"),
    same("may the force be with you"),
    same("budget 2025"),
    same("rfc 4180"),
    same("ACME-2024-001 invoice"),
    same("last chapter of the book"),
    same("document management system"),
    same("what is C++?"),
    # ------------------------------------------------------------ Hebrew: fixed date phrases
    case("חשבונית מהיום", "חשבונית", dates=("2026-12-16", "2026-12-16")),
    case("סיכומים מאתמול", "סיכומים", dates=("2026-12-15", "2026-12-15")),
    case("הקבלות משלשום", "הקבלות", dates=("2026-12-14", "2026-12-14")),
    case("דוחות מהשבוע", "דוחות", dates=("2026-12-13", "2026-12-16")),
    case("פרוטוקול מהשבוע שעבר", "פרוטוקול", dates=("2026-12-06", "2026-12-12")),
    case("קבלות בשבוע האחרון", "קבלות", dates=("2026-12-09", "2026-12-16")),
    case("חשבונות החודש", "חשבונות", dates=("2026-12-01", "2026-12-16")),
    case("חשבונות מהחודש הקודם", "חשבונות", dates=("2026-11-01", "2026-11-30")),
    case("מסים בשנה שעברה", "מסים", dates=("2025-01-01", "2025-12-31")),
    case("עבודות ששמרתי לאחרונה", "עבודות", dates=("2026-11-16", "2026-12-16")),
    # ------------------------------------------------------------ Hebrew: seasons (padded)
    case("תמונות מהקיץ", "", category="image", dates=("2026-04-01", "2026-09-30")),
    doc("מסמכים מהחורף שעבר", "", dates=("2025-11-01", "2026-03-31")),
    case("טיולים באביב 2025", "טיולים", dates=("2025-02-01", "2025-06-30")),
    case("מתכונים מהסתיו האחרון", "מתכונים", dates=("2026-08-01", "2026-12-31")),
    # ------------------------------------------------------------ Hebrew: months and years
    case("קבלות במרץ", "קבלות", dates=("2026-03-01", "2026-03-31")),
    case("קבלות במרץ 2025", "קבלות", dates=("2025-03-01", "2025-03-31")),
    case("דוחות בחודש מאי", "דוחות", dates=("2026-05-01", "2026-05-31")),
    case("דוחות ממאי", "דוחות", dates=("2026-05-01", "2026-05-31")),
    case("חוזים ביולי", "חוזים", dates=("2026-07-01", "2026-07-31")),
    case("חשבוניות משנת 2024", "חשבוניות", dates=("2024-01-01", "2024-12-31")),
    case("חשבוניות ב-2023", "חשבוניות", dates=("2023-01-01", "2023-12-31")),
    case("מאז מרץ", "", dates=("2026-03-01", "2026-12-16")),
    # ------------------------------------------------------------ Hebrew: "ago" and "the last N"
    case("סיכומים מלפני שבוע", "סיכומים", dates=("2026-12-05", "2026-12-13")),
    doc("מסמכים מלפני 3 חודשים", "", dates=("2026-09-01", "2026-10-01")),
    case("הקלטה מלפני שלושה ימים", "", category="audio", dates=("2026-12-12", "2026-12-14")),
    case("קבצים מלפני כשבועיים", "", dates=("2026-11-28", "2026-12-06")),
    case("דוחות ב-3 החודשים האחרונים", "דוחות", dates=("2026-09-16", "2026-12-16")),
    case("מיילים בשבועיים האחרונים", "מיילים", dates=("2026-12-02", "2026-12-16")),
    # ------------------------------------------------------------ Hebrew: file types
    doc("קובץ PDF של המשכנתא", "המשכנתא", PDF),
    doc("המצגת על התקציב", "התקציב", SLIDES),
    doc("קבצי וורד", "", WORD),
    doc("פאוור פוינט של הכנס", "הכנס", SLIDES),
    case("צילומים של הים", "הים", category="image"),
    doc("כל המסמכים על ביטוח", "ביטוח"),
    case("הקלטות שלי", "", category="audio"),
    doc("גיליון אקסל", "", EXCEL),
    doc("pdf מאתמול", "", PDF, dates=("2026-12-15", "2026-12-15")),
    doc("חוזה ב-PDF", "חוזה", PDF),
    # ------------------------------------------------------------ Hebrew: traps (no filter)
    same("סוף השבוע בצפון"),  # the weekend, not "this week"
    same("ברכות לראש השנה"),  # Rosh Hashana, not "this year"
    same("בגדי קיץ"),  # summer clothes
    same("במאי הסרט"),  # the film's director, not "in May"
    same("המכתב מיולי"),  # the letter from Yuli, not "from July"
    same("לפני יום ההולדת"),  # before the birthday, not "a day ago"
    same("מצגת עסקית"),  # could be the topic: no sign, no filter
    same("מרץ ואנרגיה"),  # vigor, not March
    # ------------------------------------------------------------ niqqud, geresh, mixed
    case("מִלִּפְנֵי שְׁבוּעַיִם", "", dates=("2026-11-28", "2026-12-06")),
    case("בַּשָּׁנָה שֶׁעָבְרָה", "", dates=("2025-01-01", "2025-12-31")),
    case("בַּחֹדֶשׁ הַקּוֹדֵם", "", dates=("2026-11-01", "2026-11-30")),
    doc("קובץ וורד של צה״ל", "צה״ל", WORD),
    case('דו"ח מאתמול', 'דו"ח', dates=("2026-12-15", "2026-12-15")),
    case("Q3 report מהחודש שעבר", "Q3 report", dates=("2026-11-01", "2026-11-30")),
]


@pytest.mark.parametrize(("query", "expected"), PRACTICE)
def test_practice(query: str, expected: dict[str, object]) -> None:
    got = parse(query, TODAY).to_dict()
    del got["lang"]
    assert got == expected


# ---------------------------------------------------------------- calendar edges


@pytest.mark.parametrize(
    ("query", "today", "dates"),
    [
        # In the middle of summer, "last summer" is the year before.
        ("last summer", date(2026, 7, 8), ("2025-04-01", "2025-09-30")),
        ("this summer", date(2026, 7, 8), ("2026-04-01", "2026-09-30")),
        # Winter runs over New Year.
        ("this winter", date(2027, 1, 10), ("2026-11-01", "2027-03-31")),
        ("last winter", date(2027, 1, 10), ("2025-11-01", "2026-03-31")),
        # Month and year boundaries.
        ("last month", date(2027, 1, 5), ("2026-12-01", "2026-12-31")),
        ("last week", date(2027, 1, 5), ("2026-12-27", "2027-01-02")),
        ("past month", date(2026, 3, 31), ("2026-02-28", "2026-03-31")),
        ("a month ago", date(2026, 3, 31), ("2026-02-13", "2026-03-15")),
        ("past year", date(2028, 2, 29), ("2027-02-28", "2028-02-29")),
        # "in October" when it is not October yet: last year's.
        ("in October", date(2026, 7, 8), ("2025-10-01", "2025-10-31")),
        # "since" a date still to come ends with that date, never before it starts.
        ("since 2027", date(2026, 12, 16), ("2027-01-01", "2027-12-31")),
    ],
)
def test_calendar_edges(query: str, today: date, dates: tuple[str, str]) -> None:
    got = parse(query, today)
    assert (str(got.date_from), str(got.date_to)) == dates


def test_week_can_start_on_monday() -> None:
    got = parse("last week", TODAY, week_start=MONDAY)
    assert (got.date_from, got.date_to) == (date(2026, 12, 7), date(2026, 12, 13))


@pytest.mark.parametrize("query", ["in 1234", "in 2099", "ב-1969"])
def test_numbers_outside_the_year_range_are_not_years(query: str) -> None:
    assert parse(query, TODAY) == ParsedQuery(text=query, lang=parse(query, TODAY).lang)


# ---------------------------------------------------------------- output


def test_output_shape() -> None:
    got = parse("PDFs from last summer about budgets", TODAY)
    assert got.to_dict() == {
        "text": "budgets",
        "category": "document",
        "ext": ["pdf"],
        "date_from": "2026-04-01",
        "date_to": "2026-09-30",
        "lang": "en",
    }


@pytest.mark.parametrize(
    ("query", "lang"),
    [("budget slides", "en"), ("מצגת תקציב", "he"), ("מצגת budget review", "mixed"), ("", "en")],
)
def test_lang(query: str, lang: str) -> None:
    assert parse(query, TODAY).lang == lang


def test_a_query_with_no_filter_keeps_its_words() -> None:
    assert parse("  what   is C++?  ", TODAY).text == "what is C++?"


# ---------------------------------------------------------------- any text

SAMPLE_WORDS = [
    "last", "this", "past", "the", "in", "from", "since", "of", "ago", "a", "3", "2025", "1999",
    "summer", "fall", "march", "may", "week", "weeks", "month", "year", "pdf", "slides", "my",
    "about", "i", "saved", "word", "files", "לפני", "שבועיים", "כשבועיים", "בחודש", "שעבר", "מאז",
    "במאי", "ביוני", "בקיץ", "הקיץ", "ב-2025", "מ-2024", "ב-3", "החודשים", "האחרונים", "היום",
    "סדר", "המצגות", "שלי", "על", "ששמרתי", "חודש", "בשנת", "מצגת", "קבצי", "PDF", "?", "-",
]  # fmt: skip

query_text = st.lists(
    st.one_of(st.sampled_from(SAMPLE_WORDS), st.text(min_size=1, max_size=6)), max_size=8
).map(" ".join)


@given(query_text)
def test_any_query_parses_and_keeps_only_its_own_words(query: str) -> None:
    got = parse(query, TODAY)
    own = {word.strip(EDGE) for word in query.split()}
    for word in got.text.split():
        assert word.strip(EDGE) in own
    if got.date_from or got.date_to:
        assert got.date_from is not None and got.date_to is not None
        assert got.date_from <= got.date_to


# ---------------------------------------------------------------- exam set


def _exam() -> tuple[date, list[dict[str, Any]]]:
    data = yaml.safe_load(EXAM.read_text(encoding="utf-8"))
    return data["today"], data["cases"]


def _exam_miss(today: date, item: dict[str, Any]) -> str | None:
    """Why the parser gets one exam case wrong, or None when every field matches."""
    got = parse(item["query"], today)
    want = (
        " ".join(item.get("text", "").casefold().split()),
        item.get("category"),
        sorted(item.get("ext", [])),
        item.get("date_from"),
        item.get("date_to"),
    )
    have = (
        " ".join(got.text.casefold().split()),
        got.category,
        sorted(got.ext),
        got.date_from,
        got.date_to,
    )
    return None if have == want else f"{item['query']!r}: got {have}, want {want}"


def test_exam_cases_are_well_formed() -> None:
    today, cases = _exam()
    assert isinstance(today, date)
    assert len(cases) >= 40
    fields = {"query", "text", "category", "ext", "date_from", "date_to"}
    for item in cases:
        assert set(item) <= fields, item
        assert "query" in item and "text" in item, item


def test_exam_accuracy() -> None:
    today, cases = _exam()
    misses = [miss for item in cases if (miss := _exam_miss(today, item))]
    accuracy = 1 - len(misses) / len(cases)
    assert accuracy >= EXAM_TARGET, f"exam accuracy {accuracy:.0%}:\n" + "\n".join(misses)
