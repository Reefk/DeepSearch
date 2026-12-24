"""Turn a search query into filters plus the words to search for (ROADMAP Phase 11, rules layer).

In simple words: "PDFs from last summer about budgets" holds three things: what to look for
("budgets"), which kind of file (PDF) and when (last summer). This module finds the file-type and
date words, turns them into filters, and keeps the rest as the search text::

    text "budgets" · category document · ext (pdf,) · dates 2026-04-01 → 2026-09-30

It is **careful** on purpose. A missed filter only shows a few more results; a wrong one hides the
file the user wants. So a word that may be the topic stays in the text: "presentation skills
notes" is a search, not a filter on slides; "summer camp" is not a date; "budget 2025" keeps its
year. Such words become filters only next to a clear sign ("my slides", "slides about ...",
"in the summer", "in 2025").

How it works, in four steps:

1. **Words.** The query is split on spaces. Each word gets a matching form (:func:`match_key`:
   lower case, niqqud off, Hebrew final letters as normal ones, punctuation at the edges off), so
   the lists in :mod:`deepsearch.search.query_words` match however the query was typed.
2. **Hebrew prefixes.** Hebrew glues "in", "from", "the" to the next word: "בקיץ" is "in summer",
   "מאתמול" "from yesterday". The first word of a phrase is also tried without each prefix
   Hebrew allows (:data:`deepsearch.text.hebrew.PREFIXES`). A prefix with ב or מ counts as a
   sign, like the English "in" or "from".
3. **Matches.** Left to right, the longest date, file-type or filler phrase starting at each word
   is taken. Weak file-type words, dates and fillers are then kept only next to a sign. A date's
   sign says it is about the *file* ("notes from last week", "PDFs in March", "that I saved last
   month"); without one it may be the topic ("errors in March") and stays in the text.
4. **Text.** The words no kept match took are the search text; small words left at its ends
   ("about", "of", "על") are dropped.

Dates are inclusive and relative to ``today``, which the caller passes in, so tests are exact.
They mean *last modified*: the only date the index keeps per file. A query with several dates
gets one range that covers them all (better a few extra results than a missed file).
"""

import re
import unicodedata
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Literal

from deepsearch.search import query_words as words
from deepsearch.search.query_words import Category, FileKind, Relative, SeasonSpan, Unit
from deepsearch.store.filters import FileFilter
from deepsearch.text.hebrew import PREFIXES, fold
from deepsearch.text.lang import Language, detect

MONDAY = 0
SUNDAY = 6
DEFAULT_WEEK_START = SUNDAY
"""Weeks start on Sunday, as in Israel (owner, 2026-12-16). Python counts Monday as 0."""

MIN_YEAR = 1970
"""Four digits below this are not a year ("1234" stays text)."""
MIN_STEM = 2
"""Letters that must remain after a Hebrew prefix is cut off."""

LONG_QUERY = 12
"""Searches for a file are short. In a longer query (a whole sentence), a weak file-type word
("the documents", "a picture of you") is part of the story, not a filter; "pdf" still is one."""

HALF_UNIT: dict[Unit, timedelta] = {
    # "2 weeks ago" is never exact: it covers that point give or take half a unit.
    "day": timedelta(days=1),
    "week": timedelta(days=4),
    "month": timedelta(days=15),
    "year": timedelta(days=182),
}

DateRange = tuple[date, date]


@dataclass(frozen=True)
class ParsedQuery:
    """A query split into search text and filters. No filter is ``None`` or an empty tuple."""

    text: str
    category: Category | None = None
    ext: tuple[str, ...] = ()
    date_from: date | None = None
    date_to: date | None = None
    lang: Language = "en"
    folder: str | None = None
    """Never read in the query: the page's folder menu sets it."""

    def file_filter(self) -> FileFilter:
        """The filters for the database (:mod:`deepsearch.store.filters`). The category needs
        no filter of its own: every category word already names all of its extensions."""
        return FileFilter(
            ext=self.ext, date_from=self.date_from, date_to=self.date_to, folder=self.folder
        )

    def related_ext(self) -> tuple[str, ...]:
        """The extensions close to those asked for (``query_words.RELATED``), without them:
        for "PDF", Word and other text documents. They rank after the type asked for."""
        related = dict.fromkeys(e for ext in self.ext for e in words.RELATED.get(ext, ()))
        return tuple(ext for ext in related if ext not in self.ext)

    def to_dict(self) -> dict[str, object]:
        """The ROADMAP's JSON shape, dates as ISO strings."""
        return {
            "text": self.text,
            "category": self.category,
            "ext": list(self.ext),
            "date_from": self.date_from.isoformat() if self.date_from else None,
            "date_to": self.date_to.isoformat() if self.date_to else None,
            "lang": self.lang,
        }


FilterKind = Literal["date", "type"]


def parse(
    query: str,
    today: date,
    *,
    week_start: int = DEFAULT_WEEK_START,
    ignore: Collection[FilterKind] = (),
) -> ParsedQuery:
    """Split ``query`` into search text and filters, with dates relative to ``today``. Filters of
    a kind in ``ignore`` (the user removed them) are not made: their words stay search text."""
    tokens = [_token(raw) for raw in query.split()]
    reader = _Reader(tokens, today, week_start)
    hits = reader.hits()
    kept = _keep(hits, tokens, ignore)

    taken = {index for hit in kept for index in range(hit.start, hit.end)}
    taken |= _loose_words(kept, tokens, taken)
    rest = [token for index, token in enumerate(tokens) if index not in taken]
    if kept:
        while rest and (rest[0].key in _TRIM or not rest[0].key):
            rest.pop(0)
        while rest and (rest[-1].key in _TRIM or not rest[-1].key):
            rest.pop()
    text = " ".join(token.raw for token in rest)
    if kept:
        text = text.strip(_EDGE)

    dates = [hit.dates for hit in kept if hit.dates]
    kinds = [hit.file_kind for hit in kept if hit.file_kind]
    categories: set[Category] = {kind.category for kind in kinds}
    ext: tuple[str, ...] = ()
    if kinds and all(kind.ext for kind in kinds):
        ext = tuple(dict.fromkeys(e for kind in kinds for e in kind.ext))
    return ParsedQuery(
        text=text,
        category=categories.pop() if len(categories) == 1 else None,
        ext=ext,
        date_from=min(start for start, _ in dates) if dates else None,
        date_to=max(end for _, end in dates) if dates else None,
        lang=detect(query),
    )


# ---------------------------------------------------------------- words


_EDGE = "\"'`.,;:!?()[]{}<>«»\u201c\u201d\u2018\u2019\u2026 "
_OPENERS = "\"'`([{<\u00ab\u201c\u2018"
_POSSESSIVE = re.compile("['\u2019]s$")
_HEBREW_WORD = re.compile("[א-ת]+")
_HYPHEN_PREFIX = re.compile("^([א-ת]{1,3})-(.+)$")  # ב-2025, ב-PDF, ב-מרץ
_GLUED_PREFIX = re.compile("^([א-ת]{1,3})([^א-ת-].*)$")  # ב2025, בPDF
_PREFIXES_SHORT_FIRST = sorted(PREFIXES, key=lambda p: (len(p), p))


def match_key(word: str) -> str:
    """The form a word is matched in: lower case, niqqud and accents off, Hebrew final letters
    as normal ones, geresh and gershayim inside a word off, punctuation at the edges and an
    English "'s" off."""
    decomposed = unicodedata.normalize("NFKD", word.lower())
    plain = "".join(char for char in decomposed if not unicodedata.combining(char))
    plain = fold(plain.strip(_EDGE))
    return _POSSESSIVE.sub("", plain).strip(_EDGE)


@dataclass(frozen=True)
class _Token:
    raw: str
    """As typed: what goes back into the search text."""
    key: str
    forms: tuple[tuple[str, str], ...]
    """(key, prefix) pairs: the word as is, then without each Hebrew prefix it may carry."""


def _token(raw: str) -> _Token:
    key = match_key(raw)
    forms = [(key, "")]
    for pattern in (_HYPHEN_PREFIX, _GLUED_PREFIX):
        found = pattern.match(key)
        if found and found.group(1) in PREFIXES:
            forms.append((found.group(2), found.group(1)))
    if _HEBREW_WORD.fullmatch(key):
        forms.extend(
            (key[len(prefix) :], prefix)
            for prefix in _PREFIXES_SHORT_FIRST
            if key.startswith(prefix) and len(key) - len(prefix) >= MIN_STEM
        )
    return _Token(raw, key, tuple(forms))


def _keys(source: frozenset[str]) -> frozenset[str]:
    return frozenset(match_key(word) for word in source)


def _table[T](source: Mapping[str, T]) -> dict[tuple[str, ...], T]:
    return {tuple(match_key(w) for w in phrase.split()): value for phrase, value in source.items()}


def _single[T](source: Mapping[str, T]) -> dict[str, T]:
    return {match_key(word): value for word, value in source.items()}


_STRONG = _table(words.STRONG_TYPES)
_WEAK = _table(words.WEAK_TYPES)
_RELATIVE = _table(words.RELATIVE)
_FILLERS = _table(dict.fromkeys(words.FILLERS, True))
_MONTHS = _single(words.MONTHS)
_MONTH_PREFIX_LIMITS = _single(words.MONTH_PREFIX_LIMITS)
_SEASONS = _single(words.SEASONS)
_UNITS = _single(words.UNITS)
_DUAL_UNITS = _single(words.DUAL_UNITS)
_NUMBERS = _single(words.NUMBERS)
_CONSTRUCT_DATE_WORDS = _keys(words.CONSTRUCT_DATE_WORDS)
_CONSTRUCT_BEFORE = _keys(words.CONSTRUCT_BEFORE)
_DATE_CUES = _keys(words.DATE_CUES)
_SINCE = _keys(words.SINCE)
_LAST = _keys(words.LAST)
_THIS = _keys(words.THIS)
_AGO = _keys(words.AGO)
_BEFORE_HE = _keys(words.BEFORE_HE)
_LAST_AFTER_HE = _keys(words.LAST_AFTER_HE)
_THIS_AFTER_HE = _keys(words.THIS_AFTER_HE)
_RECENT_AFTER_HE = _keys(words.RECENT_AFTER_HE)
_YEAR_WORDS_HE = _keys(words.YEAR_WORDS_HE)
_MONTH_WORDS_HE = _keys(words.MONTH_WORDS_HE)
_CONNECTORS = _keys(words.CONNECTORS)
_OPENING_TYPES = _keys(words.OPENING_TYPES)
_FROM = _keys(words.FROM)
_FILE_NOUNS = _keys(words.FILE_NOUNS)
_SAVED = _table(dict.fromkeys(words.SAVED, True))
_SAVED_BESIDE = _keys(frozenset(words.SAVED_BESIDE))
_QUESTIONS = _keys(words.QUESTIONS)
_ARTICLES = frozenset({"the", "a", "an"})
_DETERMINERS = _keys(words.DETERMINERS)
_TRIM = _keys(words.TRIM_ALL)
_EXTENSIONS = words.EXTENSION_KINDS
_AND_OR = _keys(words.AND_OR)


@dataclass(frozen=True)
class _Found[T]:
    end: int
    value: T
    prefix: str


def _phrase_at[T](
    tokens: Sequence[_Token], i: int, table: Mapping[tuple[str, ...], T], *, prefixed: bool = True
) -> _Found[T] | None:
    """The longest phrase from ``table`` starting at word ``i``. Only its first word may carry a
    Hebrew prefix (and only when ``prefixed``)."""
    longest = max(len(phrase) for phrase in table)
    best: _Found[T] | None = None
    for first, prefix in tokens[i].forms if prefixed else tokens[i].forms[:1]:
        for size in range(min(longest, len(tokens) - i), 0, -1):
            phrase = (first, *(token.key for token in tokens[i + 1 : i + size]))
            if phrase in table:
                if best is None or i + size > best.end:
                    best = _Found(i + size, table[phrase], prefix)
                break
    return best


def _form_in(token: _Token, keys: frozenset[str] | Mapping[str, object]) -> str | None:
    """The prefix under which ``token`` is one of ``keys`` ("" for the word as is), or None."""
    for key, prefix in token.forms:
        if key in keys:
            return prefix
    return None


def _is_sign_prefix(prefix: str) -> bool:
    """A Hebrew prefix that works like "in" or "from" before a date: it holds ב or מ."""
    return "ב" in prefix or "מ" in prefix


def _number(key: str) -> int | None:
    if key.isdigit() and 0 < int(key) < 1000:
        return int(key)
    return _NUMBERS.get(key)


# ---------------------------------------------------------------- matches


@dataclass(frozen=True)
class _Hit:
    start: int
    end: int
    kind: Literal["date", "type", "filler"]
    dates: DateRange | None = None
    file_kind: FileKind | None = None
    weak: bool = False
    definite: bool = False
    """A weak type word with the Hebrew article ("המצגות", "the slides"): a sign by itself."""


class _Reader:
    """Finds the date, file-type and filler phrases in one query."""

    def __init__(self, tokens: Sequence[_Token], today: date, week_start: int) -> None:
        self.tokens = tokens
        self.today = today
        self.week_start = week_start

    def hits(self) -> list[_Hit]:
        """Left to right, the longest phrase at each word; words inside a phrase are skipped."""
        found: list[_Hit] = []
        i = 0
        while i < len(self.tokens):
            hit = self.hit_at(i)
            if hit is None:
                i += 1
            else:
                found.append(hit)
                i = hit.end
        return found

    def hit_at(self, i: int) -> _Hit | None:
        candidates = [self.date_at(i), self.type_at(i), self.filler_at(i)]
        # max() keeps the first of equal lengths: a date, then a type, then a filler.
        return max((c for c in candidates if c), key=lambda hit: hit.end, default=None)

    def type_at(self, i: int) -> _Hit | None:
        token = self.tokens[i]
        if token.raw.lstrip(_OPENERS).startswith(".") and token.key in _EXTENSIONS:
            # ".avi", ".md": a dot makes any extension a file type, even one that is also a word.
            return _Hit(i, i + 1, "type", file_kind=_EXTENSIONS[token.key])
        strong = _phrase_at(self.tokens, i, _STRONG)
        weak = _phrase_at(self.tokens, i, _WEAK)
        if strong and (weak is None or strong.end >= weak.end):
            return _Hit(i, strong.end, "type", file_kind=strong.value)
        if weak:
            definite = "ה" in weak.prefix
            return _Hit(i, weak.end, "type", file_kind=weak.value, weak=True, definite=definite)
        return None

    def filler_at(self, i: int) -> _Hit | None:
        found = _phrase_at(self.tokens, i, _FILLERS, prefixed=False)
        return _Hit(i, found.end, "filler") if found else None

    # ------------------------------------------------------------ dates

    def date_at(self, i: int, cued: bool = False) -> _Hit | None:
        """The longest date phrase starting at word ``i``. ``cued``: a sign came just before
        ("in", "from", "since"), so a bare month, season or year counts."""
        candidates = [
            self._cue(i),
            self._since(i),
            self._relative(i),
            self._ago(i),
            self._past(i),
            self._month(i, cued),
            self._season(i, cued),
            self._year(i, cued),
        ]
        return max((c for c in candidates if c), key=lambda hit: hit.end, default=None)

    def _cue(self, i: int) -> _Hit | None:
        """ "in March", "from last week", "over the past month"."""
        if self.tokens[i].key not in _DATE_CUES or i + 1 >= len(self.tokens):
            return None
        inner = self.date_at(i + 1, cued=True)
        return replace(inner, start=i) if inner else None

    def _since(self, i: int) -> _Hit | None:
        """ "since March", "מאז החודש שעבר": from that date until today."""
        if self.tokens[i].key not in _SINCE or i + 1 >= len(self.tokens):
            return None
        inner = self.date_at(i + 1, cued=True)
        if inner is None or inner.dates is None:
            return None
        start, end = inner.dates
        return _Hit(i, inner.end, "date", dates=(start, max(self.today, end)))

    def _relative(self, i: int) -> _Hit | None:
        """ "yesterday", "last month", "בשבוע שעבר", "השנה"..."""
        found = _phrase_at(self.tokens, i, _RELATIVE)
        if found is None:
            return None
        if (
            not found.prefix
            and self.tokens[i].key in _CONSTRUCT_DATE_WORDS
            and i > 0
            and _form_in(self.tokens[i - 1], _CONSTRUCT_BEFORE) is not None
        ):
            return None  # "סדר היום" is the agenda, "ראש השנה" the new year
        return _Hit(i, found.end, "date", dates=self._relative_range(found.value))

    def _ago(self, i: int) -> _Hit | None:
        """ "2 weeks ago", "לפני שבועיים", "לפני 3 חודשים", "לפני חודש"."""
        tokens = self.tokens
        count = _number(tokens[i].key)
        if count is not None and i + 2 < len(tokens):
            unit = _UNITS.get(tokens[i + 1].key)
            if unit and tokens[i + 2].key in _AGO:
                return _Hit(i, i + 3, "date", dates=self._about(count, unit))
        if i + 1 < len(tokens) and _form_in(tokens[i], _BEFORE_HE) is not None:
            amount = self._amount(i + 1)
            if amount:
                count, unit, end = amount
                return _Hit(i, end, "date", dates=self._about(count, unit))
        return None

    def _amount(self, j: int) -> tuple[int, Unit, int] | None:
        """A Hebrew amount of time after "לפני": "שבועיים", "3 חודשים", "שלושה ימים", and a bare
        unit for one ("חודש"). "כ" in front means "about" and is skipped ("כשבועיים")."""
        tokens = self.tokens
        key = tokens[j].key
        keys = [key, key[1:]] if key.startswith("כ") and len(key) > MIN_STEM + 1 else [key]
        for word in keys:
            if word in _DUAL_UNITS:
                return 2, _DUAL_UNITS[word], j + 1
            if word in _UNITS and self._free_after(j + 1):
                # "לפני חודש" is a month ago, but "לפני יום ההולדת" is "before the birthday".
                return 1, _UNITS[word], j + 1
            count = _number(word)
            if count is not None and j + 1 < len(tokens) and tokens[j + 1].key in _UNITS:
                return count, _UNITS[tokens[j + 1].key], j + 2
        return None

    def _past(self, i: int) -> _Hit | None:
        """ "the last 3 months", "past 10 days", "ב-3 החודשים האחרונים", "בשבועיים האחרונים"."""
        tokens = self.tokens
        j = i + 1 if tokens[i].key == "the" else i
        if j + 2 < len(tokens) and tokens[j].key in _LAST:
            count = _number(tokens[j + 1].key)
            unit = _UNITS.get(tokens[j + 2].key)
            if count is not None and unit:
                return _Hit(i, j + 3, "date", dates=(self._back(unit, count), self.today))
        for key, _ in tokens[i].forms:
            if key in _DUAL_UNITS and i + 1 < len(tokens) and tokens[i + 1].key in _RECENT_AFTER_HE:
                return _Hit(i, i + 2, "date", dates=(self._back(_DUAL_UNITS[key], 2), self.today))
            count = _number(key)
            if count is not None and i + 2 < len(tokens) and tokens[i + 2].key in _RECENT_AFTER_HE:
                unit: Unit | None = next(
                    (_UNITS[k] for k, p in tokens[i + 1].forms if p in ("", "ה") and k in _UNITS),
                    None,
                )
                if unit:
                    return _Hit(i, i + 3, "date", dates=(self._back(unit, count), self.today))
        return None

    def _month(self, i: int, cued: bool) -> _Hit | None:
        """ "in March", "March 2025", "last May", "במרץ", "בחודש מאי", "מרץ שעבר"."""
        tokens = self.tokens
        j = i
        mod: Literal["last", "this"] | None = None
        if i + 1 < len(tokens) and _form_in(tokens[i], _MONTH_WORDS_HE) is not None:
            if tokens[i + 1].key not in _MONTHS:
                return None
            j, cued = i + 1, True
        elif tokens[i].key in _LAST:
            j, mod = i + 1, "last"
        elif tokens[i].key in _THIS:
            j, mod = i + 1, "this"
        if j >= len(tokens):
            return None
        forms = tokens[j].forms if j == i else tokens[j].forms[:1]
        found = next(((k, p) for k, p in forms if k in _MONTHS), None)
        if found is None:
            return None
        name, prefix = found
        month = _MONTHS[name]
        end, year, after = self._year_or_modifier(j + 1)
        mod = after or mod
        if not (cued or mod or year or self._month_prefix_ok(name, prefix)):
            return None
        if not self._english_bare_ok(name, year, mod, end):
            return None
        if year is None:
            year = self.today.year
            if mod == "last" and self.today.month <= month:
                year -= 1
            elif mod is None and self.today.month < month:
                year -= 1  # "in October" means the last October that has begun
        return _Hit(i, end, "date", dates=_month_range(year, month))

    def _season(self, i: int, cued: bool) -> _Hit | None:
        """ "last summer", "in the fall", "winter 2025", "בקיץ שעבר", "הקיץ", "קיץ 2025"."""
        tokens = self.tokens
        j = i
        mod: Literal["last", "this"] | None = None
        if tokens[i].key in _LAST:
            j, mod = i + 1, "last"
        elif tokens[i].key in _THIS:
            j, mod = i + 1, "this"
        elif tokens[i].key == "the" and cued:
            j = i + 1
        if j >= len(tokens):
            return None
        forms = tokens[j].forms if j == i else tokens[j].forms[:1]
        found = next(((k, p) for k, p in forms if k in _SEASONS), None)
        if found is None:
            return None
        name, prefix = found
        end, year, after = self._year_or_modifier(j + 1)
        mod = after or mod
        if prefix in ("ה", "וה") and mod is None:
            mod = "this"  # "הקיץ" is "this summer"
        if not (cued or mod or year or _is_sign_prefix(prefix)):
            return None
        if not self._english_bare_ok(name, year, mod, end):
            return None
        span = words.SEASON_SPANS[_SEASONS[name]]
        if year is not None:
            # A season is named by the year it starts in, except winter, named by its January.
            start_year = year - 1 if span.core_start + 2 > 12 else year
        elif mod == "last":
            start_year = self.today.year
            while _season_core(span, start_year)[1] >= self.today:
                start_year -= 1
        else:
            start_year = self.today.year
            if _season_core(span, start_year)[0] > self.today:
                start_year -= 1
        return _Hit(i, end, "date", dates=_season_padded(span, start_year))

    def _year(self, i: int, cued: bool) -> _Hit | None:
        """ "in 2025", "since 2024", "ב-2025", "בשנת 2025". A bare year stays text ("budget
        2025" is about the 2025 budget, which may well have been written in 2024)."""
        tokens = self.tokens
        if i + 1 < len(tokens) and _form_in(tokens[i], _YEAR_WORDS_HE) is not None:
            year = self._year_value(tokens[i + 1].key)
            if year is not None:
                return _Hit(i, i + 2, "date", dates=(date(year, 1, 1), date(year, 12, 31)))
        for key, prefix in tokens[i].forms:
            year = self._year_value(key)
            if year is not None and (cued or _is_sign_prefix(prefix)):
                return _Hit(i, i + 1, "date", dates=(date(year, 1, 1), date(year, 12, 31)))
        return None

    # ------------------------------------------------------------ date helpers

    def _year_value(self, key: str) -> int | None:
        if len(key) == 4 and key.isdigit() and MIN_YEAR <= int(key) <= self.today.year + 1:
            return int(key)
        return None

    def _year_or_modifier(self, j: int) -> tuple[int, int | None, Literal["last", "this"] | None]:
        """What follows a month or season: a year ("2025", "of 2025") or a Hebrew "last" / "this"
        ("שעבר", "הזה"). Returns the end, the year and the modifier."""
        tokens = self.tokens
        if j >= len(tokens):
            return j, None, None
        key = tokens[j].key
        if key == words.OF and j + 1 < len(tokens):
            year = self._year_value(tokens[j + 1].key)
            if year is not None:
                return j + 2, year, None
        year = self._year_value(key)
        if year is not None:
            return j + 1, year, None
        if key in _LAST_AFTER_HE:
            return j + 1, None, "last"
        if key in _THIS_AFTER_HE:
            return j + 1, None, "this"
        return j, None, None

    def _month_prefix_ok(self, name: str, prefix: str) -> bool:
        """A Hebrew prefix that makes a month a date: "במרץ", "ממרץ". Months that are also words
        or names take only some prefixes ("במאי" is also "director")."""
        if not prefix:
            return False
        limits = _MONTH_PREFIX_LIMITS.get(name)
        return prefix in limits if limits is not None else _is_sign_prefix(prefix)

    def _english_bare_ok(
        self, name: str, year: int | None, mod: Literal["last", "this"] | None, end: int
    ) -> bool:
        """An English month or season with only "in" / "from" before it must end the phrase:
        "notes from summer school" and "in the fall of Rome" are topics, not dates. (Hebrew puts
        such names second, "קייטנת קיץ", so the rule is not needed there.)"""
        if year is not None or mod is not None or _HEBREW_WORD.fullmatch(name):
            return True
        if end < len(self.tokens) and self.tokens[end].key == words.OF:
            return False
        return self._free_after(end)

    def _free_after(self, j: int) -> bool:
        """Nothing that could belong to the phrase comes at word ``j``: the end, a small word, or
        the start of another date, file type or filler."""
        if j >= len(self.tokens):
            return True
        key = self.tokens[j].key
        if not key or key in _TRIM:
            return True
        return (
            self.type_at(j) is not None
            or self.filler_at(j) is not None
            or self.date_at(j) is not None
        )

    def _relative_range(self, kind: Relative) -> DateRange:
        today = self.today
        week = today - timedelta(days=(today.weekday() - self.week_start) % 7)
        month = today.replace(day=1)
        match kind:
            case "today":
                return today, today
            case "yesterday":
                return today - timedelta(days=1), today - timedelta(days=1)
            case "day_before_yesterday":
                return today - timedelta(days=2), today - timedelta(days=2)
            case "this_week":
                return week, today
            case "last_week":
                return week - timedelta(days=7), week - timedelta(days=1)
            case "past_week":
                return today - timedelta(days=7), today
            case "this_month":
                return month, today
            case "last_month":
                end = month - timedelta(days=1)
                return end.replace(day=1), end
            case "past_month":
                return _add_months(today, -1), today
            case "this_year":
                return date(today.year, 1, 1), today
            case "last_year":
                return date(today.year - 1, 1, 1), date(today.year - 1, 12, 31)
            case "past_year":
                return _add_months(today, -12), today

    def _back(self, unit: Unit, count: int) -> date:
        """The day ``count`` units before today."""
        match unit:
            case "day":
                return self.today - timedelta(days=count)
            case "week":
                return self.today - timedelta(weeks=count)
            case "month":
                return _add_months(self.today, -count)
            case "year":
                return _add_months(self.today, -12 * count)

    def _about(self, count: int, unit: Unit) -> DateRange:
        """ "``count`` units ago", give or take half a unit, never past today."""
        center = self._back(unit, count)
        return center - HALF_UNIT[unit], min(center + HALF_UNIT[unit], self.today)


def _keep(
    hits: Sequence[_Hit], tokens: Sequence[_Token], ignore: Collection[FilterKind]
) -> list[_Hit]:
    """The matches that become filters: every strong file type; a weak file type or a date only
    next to a sign; a filler only right next to a kept date or file type. A match of an ignored
    kind still counts as a sign for the others: removing the date of "recordings from yesterday"
    must not remove its type too."""
    covers_all = sum(hit.end - hit.start for hit in hits) == len(tokens)
    kept = [
        hit
        for hit in hits
        if hit.kind == "type"
        and (
            not hit.weak
            or covers_all
            or (
                len(tokens) <= LONG_QUERY
                and (_opens_search(hit, tokens) or _weak_sign(hit, hits, tokens))
            )
        )
    ]
    typed = bool(kept)
    kept += [
        hit
        for hit in hits
        if hit.kind == "date" and (covers_all or typed or _date_sign(hit, tokens))
    ]
    kept = [hit for hit in kept if hit.kind not in ignore]
    for hit in hits:
        if hit.kind == "filler" and any(_touch(hit, other) for other in kept):
            kept.append(hit)
    return sorted(kept, key=lambda hit: hit.start)


def _date_sign(hit: _Hit, tokens: Sequence[_Token]) -> bool:
    """Whether a date in a query without a file type is about the file, not the topic (owner,
    2026-12-22): "notes from last week", "invoices in June", "the lease I saved last month", but
    not "errors in March", "what happened last week" or "is it paid from the first day?"."""
    if any(_phrase_at(tokens, i, _SAVED, prefixed=False) for i in range(len(tokens))):
        return True
    if any(_phrase_ends_or_starts(tokens, hit, phrase) for phrase in _SAVED_BESIDE):
        return True
    if tokens[0].key in _QUESTIONS or any("?" in token.raw for token in tokens):
        return False
    return _says_from(hit, tokens) or _file_noun_beside(hit, tokens)


def _phrase_ends_or_starts(tokens: Sequence[_Token], hit: _Hit, word: str) -> bool:
    before = hit.start > 0 and tokens[hit.start - 1].key == word
    return before or (hit.end < len(tokens) and tokens[hit.end].key == word)


def _says_from(hit: _Hit, tokens: Sequence[_Token]) -> bool:
    """ "from March", "מאתמול", "ממרץ", "מ-2024"."""
    first = tokens[hit.start]
    if first.key in _FROM:
        return True
    if first.key in _MONTHS:  # "מרץ" and "מאי" only start with the letter
        return False
    return any("מ" in prefix for _, prefix in first.forms)


def _file_noun_beside(hit: _Hit, tokens: Sequence[_Token]) -> bool:
    """A word for a written thing that the date describes: just before it ("invoices last
    week"), the last word after it ("last week's status report"), before "about" or another
    connector ("reports about sales last month"), or, in Hebrew, where the main noun comes
    first, the first word ("חשבוניות חשמל בינואר")."""

    def noun(i: int) -> bool:
        return _form_in(tokens[i], _FILE_NOUNS) is not None

    if hit.start > 0 and noun(hit.start - 1):
        return True
    if hit.end < len(tokens) and noun(len(tokens) - 1):
        return True
    if any(noun(i) and tokens[i + 1].key in _CONNECTORS for i in range(hit.start - 1)):
        return True
    return _HEBREW_WORD.fullmatch(tokens[0].key) is not None and noun(0)


def _loose_words(kept: Sequence[_Hit], tokens: Sequence[_Token], taken: set[int]) -> set[int]:
    """The connector, and an article after it, left hanging in the middle of the text once the
    file type before them is taken out: "old photo of a bridge" is "old bridge", not "old of a
    bridge"."""
    loose: set[int] = set()
    for hit in kept:
        i = hit.end
        if hit.kind != "type" or i >= len(tokens) or i in taken:
            continue
        if tokens[i].key in _CONNECTORS:
            loose.add(i)
            if i + 1 < len(tokens) and tokens[i + 1].key in _ARTICLES:
                loose.add(i + 1)
    return loose


def _opens_search(hit: _Hit, tokens: Sequence[_Token]) -> bool:
    """A photo, document or video word that starts the search: "photo dog", "מסמך ביטוח". Not in
    a question ("documents needed for a passport?"), or when the next word makes it a topic
    ("photo editing")."""
    if hit.start != 0 or hit.end != 1 or any("?" in token.raw for token in tokens):
        return False
    topic = len(tokens) > 1 and tokens[1].key in words.TOPIC_AFTER
    return tokens[0].key in _OPENING_TYPES and not topic


def _weak_sign(hit: _Hit, hits: Sequence[_Hit], tokens: Sequence[_Token]) -> bool:
    """A weak file-type word names the file when it has the Hebrew article ("המצגות"), follows
    "my" / "all" / "כל", comes before "about" / "of" / "על" / "שלי", touches another match
    ("slides from last week", "מצגת מאתמול"), or is joined to a file type by "and" / "or"
    ("photos and pdfs")."""
    if hit.definite:
        return True
    if hit.start > 0 and tokens[hit.start - 1].key in _DETERMINERS:
        return True
    if hit.end < len(tokens) and tokens[hit.end].key in _CONNECTORS:
        return True
    if any(other is not hit and _touch(hit, other) for other in hits):
        return True
    types = [other for other in hits if other is not hit and other.kind == "type"]
    after = hit.end < len(tokens) and tokens[hit.end].key in _AND_OR
    before = hit.start > 0 and tokens[hit.start - 1].key in _AND_OR
    return any(
        (after and other.start == hit.end + 1) or (before and other.end == hit.start - 1)
        for other in types
    )


def _touch(a: _Hit, b: _Hit) -> bool:
    return a.end == b.start or b.end == a.start


# ---------------------------------------------------------------- calendar


def _month_end(year: int, month: int) -> date:
    first_of_next = date(year + month // 12, month % 12 + 1, 1)
    return first_of_next - timedelta(days=1)


def _month_range(year: int, month: int) -> DateRange:
    return date(year, month, 1), _month_end(year, month)


def _add_months(day: date, months: int) -> date:
    """The same day ``months`` later (earlier when negative), or the month's last day when it is
    shorter: March 31 minus one month is February 28 (or 29)."""
    index = day.year * 12 + day.month - 1 + months
    year, month = index // 12, index % 12 + 1
    return date(year, month, min(day.day, _month_end(year, month).day))


def _season_core(span: SeasonSpan, start_year: int) -> DateRange:
    """The season's three core months, starting in ``start_year``."""
    first = date(start_year, span.core_start, 1)
    last = _add_months(first, 2)
    return first, _month_end(last.year, last.month)


def _season_padded(span: SeasonSpan, start_year: int) -> DateRange:
    """The core months plus the extra months before and after: the date filter."""
    first, last = _season_core(span, start_year)
    padded_last = _add_months(last.replace(day=1), span.pad_after)
    return _add_months(first, -span.pad_before), _month_end(padded_last.year, padded_last.month)
