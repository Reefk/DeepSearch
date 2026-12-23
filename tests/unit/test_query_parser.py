"""Tests for the query parser (ROADMAP Phase 11, rules layer).

Two tables:

* the **practice table** below: the cases the rules are built on. Every one must pass.
* the **exam sets**, never used to tune the rules: ``eval/query_parser_cases.yaml``, written before
  the parser, and ``eval/query_parser_traps.yaml``, written before the "clear sign" rule for dates.
  Each must reach the 90% target (``test_exam_accuracy``).

**Dates follow the real calendar** (owner, 2026-12-16). An expected date is written in words
("last month", "about 2 weeks ago") and worked out from today's date by :func:`expected_dates`,
a small calendar written separately from the parser, so the tables read like the queries and
hold on any day. The practice table also runs on every day of two whole years
(``test_practice_on_every_day``), so a rule that breaks only in some month fails now, not then. A
few fixed-date tests stay for days the real calendar rarely lands on (a leap day, New Year).

Dates are inclusive; weeks start on Sunday.
"""

import calendar
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st

from deepsearch.search.query_parser import MONDAY, ParsedQuery, parse
from deepsearch.search.query_words import CATEGORY_EXTENSIONS

REPO = Path(__file__).parents[2]
EXAMS = [
    REPO / "eval" / "query_parser_cases.yaml",
    REPO / "eval" / "query_parser_traps.yaml",
]
EXAM_TARGET = 0.9
EDGE = "\"'`.,;:!?()[]{}<>«»\u201c\u201d\u2018\u2019\u2026 "

PDF = ("pdf",)
WORD = ("docx", "doc")
SLIDES = ("pptx", "ppt", "odp")
EXCEL = ("xlsx", "xls")
DOCS = CATEGORY_EXTENSIONS["document"]
IMAGES = CATEGORY_EXTENSIONS["image"]
AUDIO = CATEGORY_EXTENSIONS["audio"]
VIDEOS = CATEGORY_EXTENSIONS["video"]


# ---------------------------------------------------------------- expected dates, in words

SEASONS = {
    # season: (filter months, core months). The filter is padded (owner, 2026-12-16).
    "spring": ((2, 6), (3, 5)),
    "summer": ((4, 9), (6, 8)),
    "autumn": ((8, 12), (9, 11)),
    "winter": ((11, 3), (12, 2)),  # runs over New Year
}
MONTHS = {name.lower(): number for number, name in enumerate(calendar.month_name) if name}
HALF = {"day": 1, "week": 4, "month": 15, "year": 182}


def _month_end(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def _months_back(day: date, months: int) -> date:
    """The same day ``months`` earlier, or the last day of a shorter month."""
    year, month = day.year, day.month - months
    while month < 1:
        month += 12
        year -= 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def _back(today: date, unit: str, count: int) -> date:
    unit = unit.removesuffix("s")
    if unit == "day":
        return today - timedelta(days=count)
    if unit == "week":
        return today - timedelta(days=7 * count)
    return _months_back(today, count if unit == "month" else 12 * count)


def _season(name: str, start_year: int) -> tuple[date, date, date, date]:
    """Core first day, core last day, filter first day, filter last day."""
    (pad_from, pad_to), (core_from, core_to) = SEASONS[name]
    core_end_year = start_year + 1 if core_to < core_from else start_year
    pad_end_year = start_year + 1 if pad_to < core_from else start_year
    return (
        date(start_year, core_from, 1),
        _month_end(core_end_year, core_to),
        date(start_year, pad_from, 1),
        _month_end(pad_end_year, pad_to),
    )


def expected_dates(words: str, today: date) -> tuple[date, date]:
    """The date range a phrase like "last month" or "about 2 weeks ago" means on ``today``."""
    sunday = today - timedelta(days=today.isoweekday() % 7)
    month_start = today.replace(day=1)
    match words.split():
        case ["today"]:
            return today, today
        case ["yesterday"]:
            return today - timedelta(days=1), today - timedelta(days=1)
        case ["day", "before", "yesterday"]:
            return today - timedelta(days=2), today - timedelta(days=2)
        case ["this", "week"]:
            return sunday, today
        case ["last", "week"]:
            return sunday - timedelta(days=7), sunday - timedelta(days=1)
        case ["past", "week"]:
            return today - timedelta(days=7), today
        case ["this", "month"]:
            return month_start, today
        case ["last", "month"]:
            end = month_start - timedelta(days=1)
            return end.replace(day=1), end
        case ["past", "month"]:
            return _months_back(today, 1), today
        case ["this", "year"]:
            return date(today.year, 1, 1), today
        case ["last", "year"]:
            return date(today.year - 1, 1, 1), date(today.year - 1, 12, 31)
        case ["past", "year"]:
            return _months_back(today, 12), today
        case ["about", count, unit, "ago"]:
            center = _back(today, unit, int(count))
            half = timedelta(days=HALF[unit.removesuffix("s")])
            return center - half, min(center + half, today)
        case ["last", count, unit] if count.isdigit():
            return _back(today, unit, int(count)), today
        case ["since", *rest]:
            start, end = expected_dates(" ".join(rest), today)
            return start, max(today, end)
        case ["year", year]:
            return date(int(year), 1, 1), date(int(year), 12, 31)
        case ["last", name] if name in SEASONS:
            # the latest season that is over
            year = next(
                y for y in range(today.year, today.year - 3, -1) if _season(name, y)[1] < today
            )
            return _season(name, year)[2:]
        case [name] | ["this", name] if name in SEASONS:
            # the latest season that has begun
            year = next(
                y for y in range(today.year, today.year - 3, -1) if _season(name, y)[0] <= today
            )
            return _season(name, year)[2:]
        case ["last", name] if name.lower() in MONTHS:
            month = MONTHS[name.lower()]
            year = today.year if _month_end(today.year, month) < today else today.year - 1
            return date(year, month, 1), _month_end(year, month)
        case [name] if name.lower() in MONTHS:
            month = MONTHS[name.lower()]
            year = today.year if date(today.year, month, 1) <= today else today.year - 1
            return date(year, month, 1), _month_end(year, month)
        case _:
            raise ValueError(f"no expected-date phrase {words!r}")


# ---------------------------------------------------------------- the practice table


def case(
    query: str,
    text: str,
    *,
    category: str | None = None,
    ext: tuple[str, ...] = (),
    dates: str | tuple[str, str] | None = None,
) -> Any:
    """``dates``: a phrase for :func:`expected_dates`, or fixed (from, to) ISO dates."""
    spec = {"text": text, "category": category, "ext": sorted(ext), "dates": dates}
    return pytest.param(query, spec, id=query)


def same(query: str) -> Any:
    """A query that must come back unchanged, with no filter: a trap for the rules."""
    return case(query, query)


def doc(query: str, text: str, ext: tuple[str, ...] = DOCS, **kwargs: Any) -> Any:
    return case(query, text, category="document", ext=ext, **kwargs)


def want(spec: dict[str, Any], today: date) -> dict[str, object]:
    dates = spec["dates"]
    if isinstance(dates, str):
        start, end = expected_dates(dates, today)
        dates = (start.isoformat(), end.isoformat())
    return {
        "text": spec["text"],
        "category": spec["category"],
        "ext": spec["ext"],
        "date_from": dates[0] if dates else None,
        "date_to": dates[1] if dates else None,
    }


def got(query: str, today: date) -> dict[str, object]:
    result = parse(query, today).to_dict()
    del result["lang"]
    result["ext"] = sorted(result["ext"])  # type: ignore[arg-type]
    return result


PRACTICE = [
    # ------------------------------------------------------------ English: fixed date phrases
    case("notes from today", "notes", dates="today"),
    case("yesterday's meeting notes", "meeting notes", dates="yesterday"),
    case("budget from the day before yesterday", "budget", dates="day before yesterday"),
    case("invoices this week", "invoices", dates="this week"),
    case("invoices last week", "invoices", dates="last week"),
    case("reports from the past week", "reports", dates="past week"),
    case("receipts this month", "receipts", dates="this month"),
    case("receipts last month", "receipts", dates="last month"),
    case("emails over the past month", "emails", dates="past month"),
    case("tax forms this year", "tax forms", dates="this year"),
    case("tax forms last year", "tax forms", dates="last year"),
    case("thesis drafts from the past year", "thesis drafts", dates="past year"),
    case("notes I edited recently", "notes", dates="past month"),
    # ------------------------------------------------------------ English: seasons (padded)
    case("travel plans from last summer", "travel plans", dates="last summer"),
    case("ski trip notes last winter", "ski trip notes", dates="last winter"),
    case("garden notes in the spring", "garden notes", dates="spring"),
    case("conference talks from fall 2025", "conference talks", dates=("2025-08-01", "2025-12-31")),
    case("winter 2025 heating bills", "heating bills", dates=("2024-11-01", "2025-03-31")),
    case(
        "photos from the summer of 2024",
        "",
        category="image",
        ext=IMAGES,
        dates=("2024-04-01", "2024-09-30"),
    ),
    # ------------------------------------------------------------ English: months and years
    case("lab results in March", "lab results", dates="march"),
    case("lab results in March 2025", "lab results", dates=("2025-03-01", "2025-03-31")),
    case("payslips since October", "payslips", dates="since october"),
    case("last December's report", "report", dates="last december"),
    case("invoices in 2024", "invoices", dates="year 2024"),
    case("contracts since 2023", "contracts", dates="since year 2023"),
    # ------------------------------------------------------------ English: "ago" and "the last N"
    case("notes from 5 days ago", "notes", dates="about 5 days ago"),
    case("a week ago", "", dates="about 1 week ago"),
    case("the contract from two months ago", "contract", dates="about 2 months ago"),
    case("logs from the last 3 days", "logs", dates="last 3 days"),
    # ------------------------------------------------------------ English: documents
    doc("pdf about mortgage rates", "mortgage rates", PDF),
    doc("word documents about the lease", "lease", WORD),
    doc("recipe text files", "recipe", ("txt",)),
    doc("readme markdown", "readme", ("md",)),
    doc("powerpoint on climate change", "climate change", SLIDES),
    doc("excel sheet of expenses", "expenses", EXCEL),
    doc("my slides", "", SLIDES),
    doc("slides about quarterly results", "quarterly results", SLIDES),
    doc("all documents about insurance", "insurance"),
    doc("pdf or word files about taxes", "taxes", ("pdf", "docx", "doc")),
    doc("notes.md and .rtf files", "notes.md", ("rtf",)),
    # ------------------------------------------------------------ English: photos, audio, video
    case("photos of the wedding", "wedding", category="image", ext=IMAGES),
    case("screenshots of the error", "error", category="image", ext=IMAGES),
    case("jpg", "", category="image", ext=("jpg", "jpeg")),
    case("heic photos", "", category="image", ext=IMAGES),
    case("voice memos from yesterday", "", category="audio", ext=AUDIO, dates="yesterday"),
    case("recordings from yesterday", "", category="audio", ext=AUDIO, dates="yesterday"),
    case("mp3 of the lecture", "lecture", category="audio", ext=("mp3",)),
    case("wav files", "", category="audio", ext=("wav",)),
    case("audio files about spanish", "spanish", category="audio", ext=AUDIO),
    case("voice messages from last week", "", category="audio", ext=AUDIO, dates="last week"),
    case("podcasts about history", "history", category="audio", ext=AUDIO),
    case("videos from the wedding", "wedding", category="video", ext=VIDEOS),
    case("mp4 files", "", category="video", ext=("mp4",)),
    case(".avi from the trip", "trip", category="video", ext=("avi",)),
    case("photos and pdfs from last week", "", ext=(*IMAGES, "pdf"), dates="last week"),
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
    same("email from avi"),
    same("magnum opus essay"),
    same("music theory notes"),
    same("video game reviews"),
    same("track changes in word"),
    # ------------------------------------------------------------ English: the date is the topic
    same("taxes this year"),
    same("taxes last year"),
    same("ski trip last winter"),
    same("projects since 2023"),
    same("errors in March"),
    same("what happens to vacation days I don't use this year"),
    same("how were the notes from last week graded"),
    # A question mark anywhere: people also ask in whole sentences (Kol-Zchut's real questions).
    same("my contract ended, is severance paid from this month?"),
    same("היי, האם משלמים על חופש מהחודש הראשון?"),
    same("פוטרתי מהעבודה מינואר, מה מגיע לי? תודה"),
    # A long sentence: "the documents" and "a picture" are part of the story.
    same("חתמתי על המסמכים של הבנק בלי לקרוא ועכשיו הם מסרבים לבטל את ההלוואה שלי"),
    same("my neighbour put a picture of our house on the internet and refuses to remove it"),
    # ------------------------------------------------------------ Hebrew: fixed date phrases
    case("חשבונית מהיום", "חשבונית", dates="today"),
    case("סיכומים מאתמול", "סיכומים", dates="yesterday"),
    case("הקבלות משלשום", "הקבלות", dates="day before yesterday"),
    case("דוחות מהשבוע", "דוחות", dates="this week"),
    case("פרוטוקול מהשבוע שעבר", "פרוטוקול", dates="last week"),
    case("קבלות בשבוע האחרון", "קבלות", dates="past week"),
    case("חשבונות החודש", "חשבונות", dates="this month"),
    case("חשבונות מהחודש הקודם", "חשבונות", dates="last month"),
    case("דוחות מס בשנה שעברה", "דוחות מס", dates="last year"),
    case("עבודות ששמרתי לאחרונה", "עבודות", dates="past month"),
    # ------------------------------------------------------------ Hebrew: seasons (padded)
    case("תמונות מהקיץ", "", category="image", ext=IMAGES, dates="summer"),
    doc("מסמכים מהחורף שעבר", "", dates="last winter"),
    case("סיכומים באביב 2025", "סיכומים", dates=("2025-02-01", "2025-06-30")),
    case("מתכונים מהסתיו האחרון", "מתכונים", dates="last autumn"),
    # ------------------------------------------------------------ Hebrew: months and years
    case("קבלות במרץ", "קבלות", dates="march"),
    case("קבלות במרץ 2025", "קבלות", dates=("2025-03-01", "2025-03-31")),
    case("דוחות בחודש מאי", "דוחות", dates="may"),
    case("דוחות ממאי", "דוחות", dates="may"),
    case("חוזים ביולי", "חוזים", dates="july"),
    case("חשבוניות משנת 2024", "חשבוניות", dates="year 2024"),
    case("חשבוניות ב-2023", "חשבוניות", dates="year 2023"),
    case("מאז מרץ", "", dates="since march"),
    # ------------------------------------------------------------ Hebrew: "ago" and "the last N"
    case("סיכומים מלפני שבוע", "סיכומים", dates="about 1 week ago"),
    doc("מסמכים מלפני 3 חודשים", "", dates="about 3 months ago"),
    case("הקלטה מלפני שלושה ימים", "", category="audio", ext=AUDIO, dates="about 3 days ago"),
    case("קבצים מלפני כשבועיים", "", dates="about 2 weeks ago"),
    case("דוחות ב-3 החודשים האחרונים", "דוחות", dates="last 3 months"),
    case("מיילים בשבועיים האחרונים", "מיילים", dates="last 2 weeks"),
    # ------------------------------------------------------------ a type word first (2026-12-23)
    case("photo dog", "dog", category="image", ext=IMAGES),
    case("Photos greece 2024", "greece 2024", category="image", ext=IMAGES),
    case("picture snow switzerland", "snow switzerland", category="image", ext=IMAGES),
    case("video birthday", "birthday", category="video", ext=VIDEOS),
    doc("document insurance", "insurance"),
    case("תמונות יוון", "יוון", category="image", ext=IMAGES),
    case("תמונה כלב", "כלב", category="image", ext=IMAGES),
    doc("מסמך ביטוח", "ביטוח"),
    same("documents needed for a passport?"),
    same("photo album software"),
    same("dog photo"),
    same("music theory"),
    # ------------------------------------------------------------ Hebrew: documents
    doc("קובץ PDF של המשכנתא", "המשכנתא", PDF),
    doc("המצגת על התקציב", "התקציב", SLIDES),
    doc("קבצי וורד", "", WORD),
    doc("פאוור פוינט של הכנס", "הכנס", SLIDES),
    doc("כל המסמכים על ביטוח", "ביטוח"),
    doc("גיליון אקסל", "", EXCEL),
    doc("pdf מאתמול", "", PDF, dates="yesterday"),
    doc("חוזה ב-PDF", "חוזה", PDF),
    doc("מצגות ומסמכים", ""),
    # ------------------------------------------------------------ Hebrew: photos, audio, video
    case("צילומים של הים", "הים", category="image", ext=IMAGES),
    case("צילומי מסך מאתמול", "", category="image", ext=IMAGES, dates="yesterday"),
    case("הקלטות שלי", "", category="audio", ext=AUDIO),
    case("קבצי שמע של השיעור", "השיעור", category="audio", ext=AUDIO),
    case("קובץ mp3", "", category="audio", ext=("mp3",)),
    case("הודעות קוליות", "", category="audio", ext=AUDIO),
    case("שירים של הלהקה", "הלהקה", category="audio", ext=AUDIO),
    case("סרטונים מהקיץ", "", category="video", ext=VIDEOS, dates="summer"),
    # ------------------------------------------------------------ Hebrew: traps (no filter)
    same("סוף השבוע בצפון"),  # the weekend, not "this week"
    same("ברכות לראש השנה"),  # Rosh Hashana, not "this year"
    same("בגדי קיץ"),  # summer clothes
    same("במאי הסרט"),  # the film's director, not "in May"
    same("המכתב מיולי"),  # the letter from Yuli, not "from July"
    same("לפני יום ההולדת"),  # before the birthday, not "a day ago"
    same("מצגת עסקית"),  # could be the topic: no sign, no filter
    same("מרץ ואנרגיה"),  # vigor, not March
    same("שיר יום הולדת"),  # a birthday song: the topic
    same("סרט תיעודי"),  # a documentary: the topic
    same("טבלה מחזורית"),  # the periodic table
    # ------------------------------------------------------------ Hebrew: the date is the topic
    same("מסים בשנה שעברה"),
    same("טיולים באביב 2025"),
    # ------------------------------------------------------------ niqqud, geresh, mixed
    case("מִלִּפְנֵי שְׁבוּעַיִם", "", dates="about 2 weeks ago"),
    case("בַּשָּׁנָה שֶׁעָבְרָה", "", dates="last year"),
    case("בַּחֹדֶשׁ הַקּוֹדֵם", "", dates="last month"),
    doc("קובץ וורד של צה״ל", "צה״ל", WORD),
    case('דו"ח מאתמול', 'דו"ח', dates="yesterday"),
    case("Q3 report מהחודש שעבר", "Q3 report", dates="last month"),
]

DATED = [param for param in PRACTICE if param.values[1]["dates"]]


@pytest.mark.parametrize(("query", "spec"), PRACTICE)
def test_practice(query: str, spec: dict[str, Any]) -> None:
    today = date.today()
    assert got(query, today) == want(spec, today)


def test_practice_on_every_day() -> None:
    """Every practice case with a date, on every day of two years (one of them a leap year)."""
    day, last = date(2027, 1, 1), date(2028, 12, 31)
    misses: list[str] = []
    while day <= last:
        for param in DATED:
            query, spec = param.values
            if got(query, day) != want(spec, day):
                misses.append(f"{day}: {query!r}: got {got(query, day)}, want {want(spec, day)}")
        day += timedelta(days=1)
    assert not misses, f"{len(misses)} misses, first ones:\n" + "\n".join(misses[:10])


# ---------------------------------------------------------------- calendar edges (fixed days)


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
    result = parse(query, today)
    assert (str(result.date_from), str(result.date_to)) == dates


def test_week_can_start_on_monday() -> None:
    result = parse("last week", date(2026, 12, 16), week_start=MONDAY)  # a Wednesday
    assert (result.date_from, result.date_to) == (date(2026, 12, 7), date(2026, 12, 13))


@pytest.mark.parametrize("query", ["in 1234", "in 2999", "ב-1969"])
def test_numbers_outside_the_year_range_are_not_years(query: str) -> None:
    today = date.today()
    assert parse(query, today) == ParsedQuery(text=query, lang=parse(query, today).lang)


# ---------------------------------------------------------------- output


def test_output_shape() -> None:
    result = parse("PDFs from last summer about budgets", date(2026, 12, 16))
    assert result.to_dict() == {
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
    assert parse(query, date.today()).lang == lang


def test_a_query_with_no_filter_keeps_its_words() -> None:
    assert parse("  what   is C++?  ", date.today()).text == "what is C++?"


def test_every_extension_belongs_to_one_category() -> None:
    every = [ext for exts in CATEGORY_EXTENSIONS.values() for ext in exts]
    assert len(every) == len(set(every))


# ---------------------------------------------------------------- filters the user removed


@pytest.mark.parametrize(
    ("ignore", "text", "ext", "dated"),
    [
        ((), "", AUDIO, True),
        (("date",), "yesterday", AUDIO, False),  # the type stays, though the date was its sign
        (("type",), "recordings", (), True),
        (("date", "type"), "recordings from yesterday", (), False),
    ],
)
def test_an_ignored_filter_goes_back_to_the_text(
    ignore: tuple[Any, ...], text: str, ext: tuple[str, ...], dated: bool
) -> None:
    result = parse("recordings from yesterday", date.today(), ignore=ignore)
    assert result.text == text
    assert result.ext == ext
    assert (result.date_from is not None) is dated


# ---------------------------------------------------------------- type families


@pytest.mark.parametrize(
    ("query", "has", "has_not"),
    [
        ("pdf about taxes", {"docx", "doc", "odt", "txt"}, {"pdf", "xlsx", "jpg"}),
        ("word file about taxes", {"pdf", "odt"}, {"docx", "doc", "jpg"}),
        ("my slides", {"pdf"}, {"pptx", "xlsx"}),
        ("excel of expenses", {"csv", "ods"}, {"xlsx", "pdf"}),
        ("jpg of the dog", {"png", "heic"}, {"jpg", "jpeg", "pdf"}),
        ("mp3 of the lecture", {"wav", "m4a"}, {"mp3", "mp4"}),
    ],
)
def test_related_types(query: str, has: set[str], has_not: set[str]) -> None:
    related = set(parse(query, date.today()).related_ext())
    assert has <= related
    assert not has_not & related


@pytest.mark.parametrize("query", ["budget", "photos of the dog", "all documents about tax"])
def test_nothing_is_related_when_no_type_or_a_whole_family_is_asked_for(query: str) -> None:
    assert parse(query, date.today()).related_ext() == ()


@pytest.mark.parametrize("word", ["photos", "pictures", "images", "pics"])
def test_words_for_photos_mean_the_same(word: str) -> None:
    assert parse(f"{word} of the dog", date.today()).ext == IMAGES


# ---------------------------------------------------------------- any text

SAMPLE_WORDS = [
    "last", "this", "past", "the", "in", "from", "since", "of", "ago", "a", "3", "2025", "1999",
    "summer", "fall", "march", "may", "week", "weeks", "month", "year", "pdf", "slides", "my",
    "about", "i", "saved", "word", "files", "לפני", "שבועיים", "כשבועיים", "בחודש", "שעבר", "מאז",
    "במאי", "ביוני", "בקיץ", "הקיץ", "ב-2025", "מ-2024", "ב-3", "החודשים", "האחרונים", "היום",
    "סדר", "המצגות", "שלי", "על", "ששמרתי", "חודש", "בשנת", "מצגת", "קבצי", "PDF", "?", "-",
    ".avi", "mp3", "and", "or", "photos", "ומסמכים", "שמע",
]  # fmt: skip

query_text = st.lists(
    st.one_of(st.sampled_from(SAMPLE_WORDS), st.text(min_size=1, max_size=6)), max_size=8
).map(" ".join)


@given(query_text)
def test_any_query_parses_and_keeps_only_its_own_words(query: str) -> None:
    result = parse(query, date.today())
    own = {word.strip(EDGE) for word in query.split()}
    for word in result.text.split():
        assert word.strip(EDGE) in own
    if result.date_from or result.date_to:
        assert result.date_from is not None and result.date_to is not None
        assert result.date_from <= result.date_to


# ---------------------------------------------------------------- exam set


def _exam(path: Path) -> list[dict[str, Any]]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))["cases"]


each_exam = pytest.mark.parametrize("exam", EXAMS, ids=lambda path: path.stem)


def _exam_miss(today: date, item: dict[str, Any]) -> str | None:
    """Why the parser gets one exam case wrong, or None when every field matches.

    ``dates`` is a phrase for :func:`expected_dates`; fixed dates use ``date_from`` / ``date_to``.
    ``ext: [all]`` means every extension of the case's category."""
    result = parse(item["query"], today)
    ext = item.get("ext", [])
    if ext == ["all"]:
        ext = list(CATEGORY_EXTENSIONS[item["category"]])
    dates = (item.get("date_from"), item.get("date_to"))
    if "dates" in item:
        dates = expected_dates(item["dates"], today)
    want_ = (" ".join(item.get("text", "").casefold().split()), item.get("category"), sorted(ext))
    have = (" ".join(result.text.casefold().split()), result.category, sorted(result.ext))
    if (*have, result.date_from, result.date_to) == (*want_, *dates):
        return None
    return f"{item['query']!r}: got {have, result.date_from, result.date_to}, want {want_, dates}"


@each_exam
def test_exam_cases_are_well_formed(exam: Path) -> None:
    cases = _exam(exam)
    assert len(cases) >= 25
    fields = {"query", "text", "category", "ext", "dates", "date_from", "date_to"}
    for item in cases:
        assert set(item) <= fields, item
        assert "query" in item and "text" in item, item
        if "dates" in item:
            expected_dates(item["dates"], date.today())  # a phrase the helper knows


@each_exam
def test_exam_accuracy(exam: Path) -> None:
    today = date.today()
    cases = _exam(exam)
    misses = [miss for item in cases if (miss := _exam_miss(today, item))]
    accuracy = 1 - len(misses) / len(cases)
    assert accuracy >= EXAM_TARGET, f"exam accuracy {accuracy:.0%}:\n" + "\n".join(misses)
