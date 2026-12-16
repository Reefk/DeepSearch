"""The words the query parser knows (ROADMAP Phase 11, rules layer).

Only data lives here: file-type words, date words, and the small words around them. The logic is
in :mod:`deepsearch.search.query_parser`. Adding a word never means touching the logic.

Words are written in their normal spelling (with final letters, no niqqud). The parser brings
them, and every query, to the same matching form (lower case, niqqud off, final letters as normal
letters), so "PDF" and "pdf" match, and so do "שעבר" and "שֶׁעָבַר".

Phrases are space-separated words; the parser matches the longest phrase first.
"""

from dataclasses import dataclass
from typing import Literal

Category = Literal["document", "image", "audio"]
"""The kinds of file the ROADMAP's query structure names. Only documents are indexed today;
images come in Phase 10 and recordings are a future addition, but a query can already ask."""

Unit = Literal["day", "week", "month", "year"]

Relative = Literal[
    "today",
    "yesterday",
    "day_before_yesterday",
    "this_week",
    "last_week",
    "past_week",
    "this_month",
    "last_month",
    "past_month",
    "this_year",
    "last_year",
    "past_year",
]
"""Fixed date phrases. ``last_*`` is the whole previous calendar week, month or year; ``past_*``
is the stretch of time up to today (owner, 2026-12-16)."""

Season = Literal["spring", "summer", "autumn", "winter"]


@dataclass(frozen=True)
class FileKind:
    """What a file-type word asks for: a category and, when the word names a format, its
    extensions (lower case, no dot). No extensions means the whole category."""

    category: Category
    ext: tuple[str, ...] = ()


@dataclass(frozen=True)
class SeasonSpan:
    """A season's months. The core is three months from ``core_start``; the extra months before
    and after widen the date filter so a file near the edge is not missed (owner, 2026-12-16:
    "summer" is April to September)."""

    core_start: int
    pad_before: int
    pad_after: int


PDF = FileKind("document", ("pdf",))
WORD = FileKind("document", ("docx", "doc"))
TEXT = FileKind("document", ("txt",))
MARKDOWN = FileKind("document", ("md",))
SLIDES = FileKind("document", ("pptx", "ppt"))
EXCEL = FileKind("document", ("xlsx", "xls"))
SPREADSHEET = FileKind("document", ("xlsx", "xls", "csv"))
CSV = FileKind("document", ("csv",))
DOCUMENT = FileKind("document")
IMAGE = FileKind("image")
AUDIO = FileKind("audio")


def _each(kind: FileKind, *phrases: str) -> dict[str, FileKind]:
    return dict.fromkeys(phrases, kind)


STRONG_TYPES: dict[str, FileKind] = {
    # Words that can only mean a file format: always a filter.
    **_each(PDF, "pdf", "pdfs", "pdf file", "pdf files", "pdf document", "pdf documents"),
    **_each(PDF, "קובץ pdf", "קבצי pdf", "מסמך pdf", "מסמכי pdf"),
    **_each(WORD, "docx", "docx file", "docx files", "ms word"),
    **_each(WORD, "word doc", "word docs", "word document", "word documents"),
    **_each(WORD, "word file", "word files"),
    **_each(WORD, "וורד", "קובץ וורד", "קבצי וורד", "מסמך וורד", "מסמכי וורד"),
    **_each(WORD, "קובץ ורד", "קבצי ורד", "מסמך ורד", "מסמכי ורד"),
    **_each(WORD, "קובץ word", "קבצי word", "מסמך word", "מסמכי word"),
    **_each(TEXT, "txt", "txt file", "txt files", "text file", "text files"),
    **_each(TEXT, "קובץ טקסט", "קבצי טקסט", "קובץ txt", "קבצי txt"),
    **_each(MARKDOWN, "markdown", "markdown file", "markdown files", "md file", "md files"),
    **_each(SLIDES, "powerpoint", "powerpoints", "pptx", "ppt"),
    **_each(SLIDES, "powerpoint file", "powerpoint files", "powerpoint slides"),
    **_each(SLIDES, "powerpoint presentation", "powerpoint presentations"),
    **_each(SLIDES, "פאוורפוינט", "פאורפוינט", "פאוור פוינט", "פאואר פוינט"),
    **_each(SLIDES, "מצגת פאוורפוינט", "מצגות פאוורפוינט", "מצגת powerpoint", "מצגות powerpoint"),
    **_each(EXCEL, "excel", "xlsx", "xls", "excel file", "excel files", "excel sheet"),
    **_each(EXCEL, "excel sheets", "excel spreadsheet", "excel spreadsheets"),
    **_each(EXCEL, "אקסל", "קובץ אקסל", "קבצי אקסל", "גיליון אקסל", "גליון אקסל"),
    **_each(EXCEL, "גיליונות אקסל", "קובץ excel", "קבצי excel"),
    **_each(SPREADSHEET, "גיליון אלקטרוני", "גליון אלקטרוני", "גיליונות אלקטרוניים"),
    **_each(CSV, "csv", "csv file", "csv files", "קובץ csv", "קבצי csv"),
}

WEAK_TYPES: dict[str, FileKind] = {
    # Words that may be the topic instead ("presentation skills", "photo editing"): a filter only
    # next to a clear sign (see the parser), else they stay in the search text.
    **_each(SLIDES, "slides", "slide deck", "slide decks", "deck", "decks"),
    **_each(SLIDES, "presentation", "presentations", "מצגת", "מצגות"),
    **_each(SPREADSHEET, "spreadsheet", "spreadsheets"),
    **_each(IMAGE, "photo", "photos", "picture", "pictures", "pic", "pics", "image", "images"),
    **_each(IMAGE, "תמונה", "תמונות", "צילום", "צילומים"),
    **_each(AUDIO, "recording", "recordings", "audio", "voice memo", "voice memos"),
    **_each(AUDIO, "voice note", "voice notes", "הקלטה", "הקלטות", "הקלטת קול", "הקלטות קול"),
    **_each(DOCUMENT, "document", "documents", "מסמך", "מסמכים"),
}

RELATIVE: dict[str, Relative] = {
    "today": "today",
    "yesterday": "yesterday",
    "day before yesterday": "day_before_yesterday",
    "the day before yesterday": "day_before_yesterday",
    "this week": "this_week",
    "earlier this week": "this_week",
    "last week": "last_week",
    "past week": "past_week",
    "the past week": "past_week",
    "the last week": "past_week",
    "this past week": "past_week",
    "this month": "this_month",
    "earlier this month": "this_month",
    "last month": "last_month",
    "past month": "past_month",
    "the past month": "past_month",
    "the last month": "past_month",
    "this past month": "past_month",
    "recently": "past_month",
    "lately": "past_month",
    "this year": "this_year",
    "earlier this year": "this_year",
    "last year": "last_year",
    "past year": "past_year",
    "the past year": "past_year",
    "the last year": "past_year",
    "this past year": "past_year",
    "היום": "today",
    "אתמול": "yesterday",
    "שלשום": "day_before_yesterday",
    "השבוע": "this_week",
    "שבוע שעבר": "last_week",
    "שבוע הקודם": "last_week",
    "שבוע האחרון": "past_week",
    "החודש": "this_month",
    "חודש שעבר": "last_month",
    "חודש הקודם": "last_month",
    "חודש האחרון": "past_month",
    # Text with niqqud is often written without the vowel letters: "חֹדֶשׁ" is "חדש", not "חודש".
    # Only in phrases: "חדש" alone means "new".
    "חדש שעבר": "last_month",
    "חדש הקודם": "last_month",
    "לאחרונה": "past_month",
    "השנה": "this_year",
    "שנה שעברה": "last_year",
    "שנה הקודמת": "last_year",
    "שנה האחרונה": "past_year",
}

CONSTRUCT_DATE_WORDS = frozenset({"היום", "השבוע", "החודש", "השנה"})
"""Hebrew date words that also mean "the day / week / month / year" after a noun."""
CONSTRUCT_BEFORE = frozenset(
    {"ראש", "סוף", "תחילת", "אמצע", "חצי", "מחצית", "ימי", "פרשת", "סדר", "אור", "רבע"}
)
"""After these words the date words above are part of a name, not a date: "סדר היום" (the
agenda), "ראש השנה" (the new year), "סוף השבוע" (the weekend)."""

MONTHS: dict[str, int] = {
    "january": 1,
    "jan": 1,
    "february": 2,
    "feb": 2,
    "march": 3,
    "mar": 3,
    "april": 4,
    "apr": 4,
    "may": 5,
    "june": 6,
    "jun": 6,
    "july": 7,
    "jul": 7,
    "august": 8,
    "aug": 8,
    "september": 9,
    "sep": 9,
    "sept": 9,
    "october": 10,
    "oct": 10,
    "november": 11,
    "nov": 11,
    "december": 12,
    "dec": 12,
    "ינואר": 1,
    "פברואר": 2,
    "מרץ": 3,
    "מרס": 3,
    "אפריל": 4,
    "מאי": 5,
    "יוני": 6,
    "יולי": 7,
    "אוגוסט": 8,
    "ספטמבר": 9,
    "אוקטובר": 10,
    "נובמבר": 11,
    "דצמבר": 12,
}

MONTH_PREFIX_LIMITS: dict[str, frozenset[str]] = {
    # Hebrew months that are also everyday words or names: only these prefixes make them a date.
    # "במאי" is also "director", "מיוני" also "from Yoni", "מיולי" also "from Yuli".
    "מאי": frozenset({"מ", "ומ"}),
    "יוני": frozenset({"ב", "וב"}),
    "יולי": frozenset({"ב", "וב"}),
}

SEASONS: dict[str, Season] = {
    "spring": "spring",
    "summer": "summer",
    "autumn": "autumn",
    "fall": "autumn",
    "winter": "winter",
    "אביב": "spring",
    "קיץ": "summer",
    "סתיו": "autumn",
    "חורף": "winter",
}

SEASON_SPANS: dict[Season, SeasonSpan] = {
    "spring": SeasonSpan(core_start=3, pad_before=1, pad_after=1),  # February - June
    "summer": SeasonSpan(core_start=6, pad_before=2, pad_after=1),  # April - September
    "autumn": SeasonSpan(core_start=9, pad_before=1, pad_after=1),  # August - December
    "winter": SeasonSpan(core_start=12, pad_before=1, pad_after=1),  # November - March
}

UNITS: dict[str, Unit] = {
    "day": "day",
    "days": "day",
    "week": "week",
    "weeks": "week",
    "month": "month",
    "months": "month",
    "year": "year",
    "years": "year",
    "יום": "day",
    "ימים": "day",
    "שבוע": "week",
    "שבועות": "week",
    "חודש": "month",
    "חודשים": "month",
    "שנה": "year",
    "שנים": "year",
}

DUAL_UNITS: dict[str, Unit] = {
    # Hebrew has one word for "two days / weeks / months / years".
    "יומיים": "day",
    "שבועיים": "week",
    "חודשיים": "month",
    "שנתיים": "year",
    # As written with niqqud, with one yod: "יוֹמַיִם", "שְׁבוּעַיִם", "שְׁנָתַיִם". ("חָדְשַׁיִם" is
    # left out: without niqqud it is "חדשים", "new".)
    "יומים": "day",
    "שבועים": "week",
    "שנתים": "year",
}

NUMBERS: dict[str, int] = {
    "a": 1,
    "an": 1,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "אחד": 1,
    "אחת": 1,
    "שניים": 2,
    "שתיים": 2,
    "שני": 2,
    "שתי": 2,
    "שלושה": 3,
    "שלוש": 3,
    "שלושת": 3,
    "ארבעה": 4,
    "ארבע": 4,
    "ארבעת": 4,
    "חמישה": 5,
    "חמש": 5,
    "חמשת": 5,
    "שישה": 6,
    "שש": 6,
    "ששת": 6,
    "שבעה": 7,
    "שבע": 7,
    "שבעת": 7,
    "שמונה": 8,
    "שמונת": 8,
    "תשעה": 9,
    "תשע": 9,
    "תשעת": 9,
    "עשרה": 10,
    "עשר": 10,
    "עשרת": 10,
}

# ---------------------------------------------------------------- small words around dates

DATE_CUES = frozenset({"in", "during", "from", "over"})
"""English words before a date that make a month, season or year count as a date ("in March")."""
SINCE = frozenset({"since", "מאז"})
"""Before a date: from that date until today."""
LAST = frozenset({"last", "past"})
THIS = frozenset({"this"})
AGO = frozenset({"ago"})
BEFORE_HE = frozenset({"לפני"})
"""Hebrew "ago" comes first: "לפני שבועיים" is "two weeks ago"."""
LAST_AFTER_HE = frozenset({"שעבר", "שעברה", "הקודם", "הקודמת", "האחרון", "האחרונה"})
THIS_AFTER_HE = frozenset({"הזה", "הזאת", "הזו", "הנוכחי", "הנוכחית"})
RECENT_AFTER_HE = frozenset({"האחרונים", "האחרונות"})
"""After a number of days, weeks...: "ב-3 החודשים האחרונים" is "in the last 3 months"."""
YEAR_WORDS_HE = frozenset({"שנת"})
"""Before a year: "בשנת 2025"."""
MONTH_WORDS_HE = frozenset({"חודש"})
"""Before a month: "בחודש מרץ"."""
OF = "of"

# ---------------------------------------------------------------- words around file types

FILLERS: tuple[str, ...] = (
    # "the summaries I saved last month": the verb only points at the date, so it goes with it.
    # Removed only right next to a date or a file type.
    "i saved",
    "that i saved",
    "i've saved",
    "i wrote",
    "that i wrote",
    "i made",
    "that i made",
    "i created",
    "that i created",
    "i edited",
    "that i edited",
    "i changed",
    "i updated",
    "i took",
    "i recorded",
    "i downloaded",
    "i worked on",
    "we made",
    "saved",
    "created",
    "modified",
    "edited",
    "updated",
    "written",
    "ששמרתי",
    "שמרתי",
    "שכתבתי",
    "כתבתי",
    "שערכתי",
    "ערכתי",
    "ששיניתי",
    "שעדכנתי",
    "שיצרתי",
    "שעשיתי",
    "שהכנתי",
    "שצילמתי",
    "שהקלטתי",
    "שהורדתי",
    "שקיבלתי",
    "שנשמר",
    "שנשמרה",
    "שנשמרו",
    "שנכתבו",
    "שנוצרו",
    "שעבדתי עליו",
    "שעבדתי עליה",
    "שעבדתי עליהם",
)

CONNECTORS = frozenset(
    {
        # After a weak type word, these show it names the file: "slides about ...".
        "about",
        "on",
        "regarding",
        "from",
        "of",
        "with",
        "for",
        "containing",
        "mentioning",
        "that",
        "which",
        "i",
        "we",
        "על",
        "של",
        "עם",
        "בנושא",
        "לגבי",
        "אודות",
        "שלי",
        "שלנו",
        "שמכיל",
        "שמכילה",
        "שמכילים",
        "שמכילות",
    }
)

DETERMINERS = frozenset({"my", "our", "all", "these", "those", "כל"})
"""Before a weak type word, these show it names the file: "my slides". ("the" is left out: "the
presentation skills workshop".)"""

TRIM = CONNECTORS | DETERMINERS | frozenset({"the", "a", "an", "in", "during", "and", "or"})
TRIM_HE = frozenset({"את", "או", "ו", "קבצים", "קובץ", "קבצי"})
TRIM_ALL = TRIM | TRIM_HE | frozenset({"files", "file", "any"})
"""Left over at either end of the search text once filters are taken out: dropped
("PDFs from last summer about budgets" → "budgets", not "about budgets")."""
