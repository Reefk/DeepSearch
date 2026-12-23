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

Category = Literal["document", "image", "audio", "video"]
"""The kinds of file a query can ask for. Only documents are indexed today; images come in
Phase 10 and recordings are a future addition, but a query can already ask. ("video" was added
next to the ROADMAP's three, owner, 2026-12-16: "so it won't miss".)"""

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
    """What a file-type word asks for: a category and the extensions it means (lower case, no
    dot). A word for a whole category ("recording", "תמונות") means every extension of it, from
    :data:`CATEGORY_EXTENSIONS`; a format word ("mp3") only its own."""

    category: Category
    ext: tuple[str, ...]


@dataclass(frozen=True)
class SeasonSpan:
    """A season's months. The core is three months from ``core_start``; the extra months before
    and after widen the date filter so a file near the edge is not missed (owner, 2026-12-16:
    "summer" is April to September)."""

    core_start: int
    pad_before: int
    pad_after: int


# ---------------------------------------------------------------- file types

CATEGORY_EXTENSIONS: dict[Category, tuple[str, ...]] = {
    # Every extension a category word means: "recording" finds an .mp3, a .wav and a phone's .m4a
    # alike (owner, 2026-12-16). Grow these lists when a common format is missing.
    "document": (
        "pdf", "doc", "docx", "odt", "rtf", "txt", "md",
        "ppt", "pptx", "odp", "xls", "xlsx", "ods", "csv",
    ),
    "image": ("jpg", "jpeg", "png", "gif", "webp", "heic", "heif", "bmp", "tif", "tiff", "dng"),
    "audio": (
        "mp3", "wav", "m4a", "aac", "flac", "ogg", "oga", "opus", "wma", "amr", "aif", "aiff",
    ),
    "video": ("mp4", "mov", "avi", "mkv", "wmv", "webm", "m4v", "3gp"),
}  # fmt: skip

SAME_FORMAT: tuple[tuple[str, ...], ...] = (
    # Two spellings of one format: asking for one finds both.
    ("docx", "doc"),
    ("jpg", "jpeg"),
    ("tif", "tiff"),
    ("heic", "heif"),
    ("aif", "aiff"),
    ("ogg", "oga"),
)

NOT_ALONE = frozenset({"doc", "md", "opus", "avi", "oga", "amr", "aif", "tif", "dng", "3gp"})
"""Extensions that are also words or names ("Avi", "magnum opus", "MD"): they count alone only
with a dot (".avi") or next to "file" ("avi file", "קובץ avi")."""


def _format_kind(ext: str) -> FileKind:
    category: Category = next(c for c, exts in CATEGORY_EXTENSIONS.items() if ext in exts)
    return FileKind(category, next((g for g in SAME_FORMAT if ext in g), (ext,)))


EXTENSION_KINDS: dict[str, FileKind] = {
    ext: _format_kind(ext) for exts in CATEGORY_EXTENSIONS.values() for ext in exts
}
"""Each extension as its own file type: what ".mp3" or "קובץ mp3" asks for."""

PDF = EXTENSION_KINDS["pdf"]
WORD = EXTENSION_KINDS["docx"]
TEXT = EXTENSION_KINDS["txt"]
MARKDOWN = EXTENSION_KINDS["md"]
SLIDES = FileKind("document", ("pptx", "ppt", "odp"))
EXCEL = FileKind("document", ("xlsx", "xls"))
SPREADSHEET = FileKind("document", ("xlsx", "xls", "ods", "csv"))
CSV = EXTENSION_KINDS["csv"]
DOCUMENT = FileKind("document", CATEGORY_EXTENSIONS["document"])
IMAGE = FileKind("image", CATEGORY_EXTENSIONS["image"])
AUDIO = FileKind("audio", CATEGORY_EXTENSIONS["audio"])
VIDEO = FileKind("video", CATEGORY_EXTENSIONS["video"])


_TEXT_DOCUMENTS = ("pdf", "docx", "doc", "odt", "rtf", "txt", "md")
_SHEETS = ("xlsx", "xls", "ods", "csv")

RELATED: dict[str, tuple[str, ...]] = {
    # The other formats the same thing may be saved in (owner, 2026-12-22): someone who asks for a
    # PDF may remember a Word file. Shown after the type asked for, never instead of it.
    **dict.fromkeys(_TEXT_DOCUMENTS, _TEXT_DOCUMENTS),
    **dict.fromkeys(SLIDES.ext, (*SLIDES.ext, "pdf")),  # slides are often kept as a PDF
    **dict.fromkeys(_SHEETS, _SHEETS),
    **{e: exts for c, exts in CATEGORY_EXTENSIONS.items() if c != "document" for e in exts},
}


def _each(kind: FileKind, *phrases: str) -> dict[str, FileKind]:
    return dict.fromkeys(phrases, kind)


def _format_words() -> dict[str, FileKind]:
    """ "mp3", "mp3s", "mp3 file(s)", "קובץ mp3", "קבצי mp3" for each extension ("mp3" alone only
    if it is not in :data:`NOT_ALONE`)."""
    phrases: dict[str, FileKind] = {}
    for ext, kind in EXTENSION_KINDS.items():
        forms = [f"{ext} file", f"{ext} files", f"קובץ {ext}", f"קבצי {ext}"]
        if ext not in NOT_ALONE:
            forms += [ext, f"{ext}s"]
        phrases.update(dict.fromkeys(forms, kind))
    return phrases


STRONG_TYPES: dict[str, FileKind] = {
    # Words that can only mean a file format or kind: always a filter.
    **_format_words(),
    **_each(PDF, "pdf document", "pdf documents", "מסמך pdf", "מסמכי pdf", "פי די אף", "פידיאף"),
    **_each(WORD, "ms word", "word doc", "word docs", "word document", "word documents"),
    **_each(WORD, "word file", "word files"),
    **_each(WORD, "וורד", "קובץ וורד", "קבצי וורד", "מסמך וורד", "מסמכי וורד"),
    **_each(WORD, "קובץ ורד", "קבצי ורד", "מסמך ורד", "מסמכי ורד"),
    **_each(WORD, "קובץ word", "קבצי word", "מסמך word", "מסמכי word"),
    **_each(TEXT, "text file", "text files", "קובץ טקסט", "קבצי טקסט"),
    **_each(MARKDOWN, "markdown", "markdown file", "markdown files"),
    **_each(SLIDES, "powerpoint", "powerpoints", "powerpoint file", "powerpoint files"),
    **_each(SLIDES, "powerpoint slides", "powerpoint presentation", "powerpoint presentations"),
    **_each(SLIDES, "פאוורפוינט", "פאורפוינט", "פאוור פוינט", "פאואר פוינט"),
    **_each(SLIDES, "מצגת פאוורפוינט", "מצגות פאוורפוינט", "מצגת powerpoint", "מצגות powerpoint"),
    **_each(EXCEL, "excel", "excel file", "excel files", "excel sheet", "excel sheets"),
    **_each(EXCEL, "excel spreadsheet", "excel spreadsheets"),
    **_each(EXCEL, "אקסל", "קובץ אקסל", "קבצי אקסל", "גיליון אקסל", "גליון אקסל"),
    **_each(EXCEL, "גיליונות אקסל", "טבלת אקסל", "טבלאות אקסל", "קובץ excel", "קבצי excel"),
    **_each(SPREADSHEET, "גיליון אלקטרוני", "גליון אלקטרוני", "גיליונות אלקטרוניים"),
    **_each(DOCUMENT, "document file", "document files", "קובץ מסמך", "קבצי מסמכים"),
    **_each(IMAGE, "image file", "image files", "photo file", "photo files"),
    **_each(IMAGE, "screenshot", "screenshots", "screen shot", "screen shots"),
    **_each(IMAGE, "selfie", "selfies", "סלפי", "צילום מסך", "צילומי מסך"),
    **_each(IMAGE, "קובץ תמונה", "קבצי תמונה", "קבצי תמונות"),
    **_each(AUDIO, "audio file", "audio files", "sound file", "sound files"),
    **_each(AUDIO, "voice recording", "voice recordings", "audio recording", "audio recordings"),
    **_each(AUDIO, "voice memo", "voice memos", "voice note", "voice notes"),
    **_each(AUDIO, "voice message", "voice messages", "voicemail", "voicemails"),
    **_each(AUDIO, "קובץ שמע", "קבצי שמע", "קובץ אודיו", "קבצי אודיו"),
    **_each(AUDIO, "הקלטת קול", "הקלטות קול", "הקלטה קולית", "הקלטות קוליות"),
    **_each(AUDIO, "הודעה קולית", "הודעות קוליות", "תזכורת קולית", "תזכורות קוליות"),
    **_each(VIDEO, "video file", "video files", "screen recording", "screen recordings"),
    **_each(VIDEO, "קובץ וידאו", "קבצי וידאו", "קובץ וידיאו", "קבצי וידיאו"),
    **_each(VIDEO, "הקלטת מסך", "הקלטות מסך"),
}

WEAK_TYPES: dict[str, FileKind] = {
    # Words that may be the topic instead ("presentation skills", "photo editing", "music
    # theory"): a filter only next to a clear sign (see the parser), else they stay in the text.
    **_each(SLIDES, "slides", "slide deck", "slide decks", "deck", "decks", "slideshow"),
    **_each(SLIDES, "presentation", "presentations", "keynote", "מצגת", "מצגות"),
    **_each(SPREADSHEET, "spreadsheet", "spreadsheets"),
    **_each(IMAGE, "photo", "photos", "picture", "pictures", "pic", "pics", "image", "images"),
    **_each(IMAGE, "תמונה", "תמונות", "צילום", "צילומים"),
    **_each(AUDIO, "recording", "recordings", "audio", "podcast", "podcasts"),
    **_each(AUDIO, "song", "songs", "music", "track", "tracks"),
    **_each(AUDIO, "הקלטה", "הקלטות", "אודיו", "שמע", "שיר", "שירים", "מוזיקה", "פודקאסט"),
    **_each(VIDEO, "video", "videos", "clip", "clips", "movie", "movies", "footage"),
    **_each(VIDEO, "סרטון", "סרטונים", "וידאו", "וידיאו", "קליפ"),
    # Left out: "סרט" (a film, also a ribbon) and "טבלה" (a table): too often the topic, even
    # with "the" ("במאי הסרט", "הטבלה בדוח").
    **_each(DOCUMENT, "document", "documents", "מסמך", "מסמכים"),
}

OPENING_TYPES = frozenset(
    {
        *("photo", "photos", "picture", "pictures", "pic", "pics", "image", "images"),
        *("document", "documents", "video", "videos"),
        *("תמונה", "תמונות", "צילום", "צילומים", "מסמך", "מסמכים", "סרטון", "סרטונים"),
    }
)
"""Weak words that are a filter as a search's first word: "photo dog", "document insurance" (owner,
2026-12-23). Not the words for slides and sound, which often open a topic ("presentation skills",
"music theory")."""

TOPIC_AFTER = frozenset(
    {
        *("editing", "editor", "processing", "recognition", "compression", "format", "formats"),
        *("album", "albums", "frame", "frames", "shoot", "booth", "paper", "printer", "gallery"),
        *("management", "scanner", "scanning", "classification", "retrieval", "template"),
        *("game", "games", "gaming", "call", "calls", "conference", "streaming", "production"),
        *("card", "store", "camera", "quality", "search"),
    }
)
"""After one of :data:`OPENING_TYPES`, these make it a topic: "photo editing tips", "document
management system", "video game reviews"."""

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

# ---------------------------------------------------------------- is a date about the file?

FROM = frozenset({"from"})
"""Before a date: "from March" says when the file is from; "in March" may be the topic. In Hebrew
the prefix מ says it ("מאתמול"), ב doesn't ("במרץ")."""

FILE_NOUNS = frozenset(
    {
        # Words for a written thing: a date beside one is the file's ("invoices last week"). Left
        # out: words that are as often the topic ("budget", "taxes", "project", "plan").
        *("note", "notes", "report", "reports", "summary", "summaries", "draft", "drafts"),
        *("invoice", "invoices", "receipt", "receipts", "bill", "bills", "statement", "statements"),
        *("payslip", "payslips", "contract", "contracts", "agreement", "agreements"),
        *("letter", "letters", "email", "emails", "mail", "mails", "memo", "memos", "minutes"),
        *("essay", "essays", "article", "articles", "form", "forms", "log", "logs", "results"),
        *("exports", "transcript", "transcripts", "certificate", "certificates"),
        *("חשבונית", "חשבוניות", "קבלה", "קבלות", "חשבון", "חשבונות", "דוח", "דוחות"),
        *("סיכום", "סיכומים", "חוזה", "חוזים", "הסכם", "הסכמים", "מכתב", "מכתבים"),
        *("מייל", "מיילים", "פרוטוקול", "פרוטוקולים", "טיוטה", "טיוטות", "מאמר", "מאמרים"),
        *("תלוש", "תלושים", "תלושי", "טופס", "טפסים", "אישור", "אישורים", "רשימות"),
    }
)

SAVED: tuple[str, ...] = (
    # The user (or someone) made or changed the file: "where did I save the lease last month".
    # Left out: "I took", "I made" ("the trip I took last summer").
    *("i save", "i saved", "i've saved", "i write", "i wrote", "i've written", "i edit"),
    *("i edited", "i create", "i created", "i changed", "i updated", "i download"),
    *("i downloaded", "i recorded", "i worked on"),
    *("ששמרתי", "שמרתי", "שכתבתי", "כתבתי", "שערכתי", "ערכתי", "ששיניתי", "שעדכנתי"),
    *("שיצרתי", "שהקלטתי", "שהורדתי", "הורדתי", "שעבדתי עליו", "שעבדתי עליה", "שעבדתי עליהם"),
)
"""Signs anywhere in the query."""

SAVED_BESIDE: tuple[str, ...] = (
    *("saved", "created", "modified", "edited", "updated", "written"),
    *("שנשמר", "שנשמרה", "שנשמרו", "שנכתבו", "שנוצרו"),
)
"""Signs only right beside the date: "files modified last week", but not "the updated rules"."""

QUESTIONS = frozenset(
    {
        *("what", "what's", "why", "how", "when", "who", "who's", "where", "which", "did", "do"),
        *("does", "is", "are", "was", "were", "can", "should", "will", "has", "have"),
        *("מה", "למה", "מדוע", "איך", "כיצד", "מתי", "מי", "איפה", "היכן", "כמה", "האם", "איזה"),
    }
)
"""A query that starts with one asks about the topic, so its dates are the topic's ("why were
refunds from last month rejected"), unless it names a file type or says "I saved"."""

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

AND_OR = frozenset({"and", "or", "או"})
"""Join two file types: "photos and pdfs" ("ו" is a Hebrew prefix: "מצגות ומסמכים")."""

DETERMINERS = frozenset({"my", "our", "all", "these", "those", "כל"})
"""Before a weak type word, these show it names the file: "my slides". ("the" is left out: "the
presentation skills workshop".)"""

TRIM = CONNECTORS | DETERMINERS | frozenset({"the", "a", "an", "in", "during", "and", "or"})
TRIM_HE = frozenset({"את", "או", "ו", "קבצים", "קובץ", "קבצי"})
TRIM_ALL = TRIM | TRIM_HE | frozenset({"files", "file", "any"})
"""Left over at either end of the search text once filters are taken out: dropped
("PDFs from last summer about budgets" → "budgets", not "about budgets")."""
