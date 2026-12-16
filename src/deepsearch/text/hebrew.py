"""Hebrew normalizer for keyword search (Phase 5, ADR-001).

In simple words: Hebrew glues small words to the front of the next word. "ובבית" is "and in the
house", "וכשהלכתי" is "and when I went". A search for "בית" must still find "ובבית". The text can
also carry vowel points (niqqud), two forms of some letters (final ם and normal מ), and marks
typed in different ways (צה"ל with an ASCII quote or with the Hebrew ״). This module makes all of
those the same words, for the indexed text and the query alike (symmetric, see
:mod:`deepsearch.text.normalize`).

The text is handled **word by word, by script** (owner's decision, 2026-12-13): a Hebrew word
gets the Hebrew rules below, every other word ("Q3", "INV-2024-11", "invoice") the English ones
from :mod:`deepsearch.text.english`. So one normalizer serves Hebrew, English and mixed text, and
"דוח Q3 של INV-2024-11" keeps its identifier intact.

Hebrew rules:

1. **Marks off:** niqqud and cantillation marks (U+0591-U+05C7) are dropped; the English step
   drops every combining mark, which covers them.
2. **Final letters:** ך ם ן ף ץ become כ מ נ פ צ, so a word and its prefix-free variant agree
   however the letters fall.
3. **Maqaf** (־, the Hebrew hyphen) is read as "-": "דו־שנתי" gives "דושנתי", "דו" and "שנתי".
4. **Geresh and gershayim** inside a word are dropped, typed as ' " or as ׳ ״: "צה"ל" → "צהל",
   "ג'ירפה" → "גירפה".
5. **Prefixes**, one of :data:`PrefixMode`:

   * ``none``: the word as it is.
   * ``rules`` (option A, the default): the word, plus the word without each prefix that Hebrew
     grammar allows (ו, then ש / כש / מש, then ב כ ל מ ה; at most 3 letters, at least
     :data:`MIN_STEM` letters left). All variants go into the index; the whole word is always
     kept, so an exact match still counts most. Words in :data:`NOT_PREFIXED` keep only their
     whole form.
   * ``model`` (option B, measured against A): the word, plus its base form (lemma) as a model
     reads it in context (:class:`Lemmatizer`, e.g. DictaBERT-lex in
     :mod:`deepsearch.models.hebrew_lemmas`). The lemma drops prefixes and also endings
     ("ובבתים" → "בית").

A one-letter Hebrew word is dropped: it can only be a prefix cut off by a hyphen ("ה-API").
"""

import re
from collections.abc import Iterable, Sequence
from typing import Literal, Protocol, get_args

from deepsearch.text.english import EnglishNormalizer

PrefixMode = Literal["none", "rules", "model"]
"""How Hebrew prefixes are handled; see the module docstring."""
PREFIX_MODES: tuple[str, ...] = get_args(PrefixMode)
DEFAULT_PREFIX_MODE: PrefixMode = "rules"

MIN_STEM = 2
"""Letters that must remain after a prefix is cut off (ROADMAP Phase 5)."""
MAX_PREFIX = 3
"""Longest prefix cut off: "וכש" in "וכשהלכתי" leaves "הלכתי"."""

_FINALS = str.maketrans("ךםןףץ", "כמנפצ")
_HEBREW_MARKS = str.maketrans({"־": "-", "׳": "'", "״": '"'})
# A geresh or gershayim between two Hebrew letters, or a geresh after one (ג'ירפה, צה"ל, ז').
_IN_WORD_MARK = re.compile("(?<=[א-ת])(?:['\"](?=[א-ת])|'(?![א-ת]))")
_HEBREW_WORD = re.compile("[א-ת]+")


class Lemmatizer(Protocol):
    """Finds each word's base form in context (mode ``model``)."""

    def lemmas(self, words: Sequence[str]) -> list[str | None]:
        """One lemma per word (``None`` where there is none), in the same order."""
        ...


def _prefixes() -> frozenset[str]:
    """Every prefix Hebrew grammar allows, at most :data:`MAX_PREFIX` letters.

    The order is fixed: "and" (ו), then "that/when" (ש, כש, מש), then one of "in, as, to, from,
    the" (ב כ ל מ ה) or "from the" (מה). After ב כ ל the article ה is not written (בבית, not
    בהבית), so it never follows them."""
    first = ["", "ו"]
    second = ["", "ש", "כש", "מש"]
    third = ["", "ב", "כ", "ל", "מ", "ה", "מה"]
    combos = {a + b + c for a in first for b in second for c in third}
    return frozenset(p for p in combos if 0 < len(p) <= MAX_PREFIX)


PREFIXES = _prefixes()

NOT_PREFIXED = frozenset(
    word.translate(_FINALS)
    for word in (
        # Common words whose first letter only looks like a prefix: cutting it gives another
        # word (מים → ים "sea", מספר → ספר "book", כלב → לב "heart") or noise (בית → ית).
        # Grown from the misses the measurements show (ROADMAP Phase 5).
        "בית",
        "בתים",
        "משה",
        "מים",
        "מספר",
        "מספרים",
        "כלב",
        "כסף",
        "לחם",
        "שנה",
        "שנים",
        "שלום",
        "שלוש",
        "שמש",
        "מלך",
        "משפחה",
        "מדינה",
        "מכונה",
        "מורה",
        "הר",
        "ילד",
    )
)


def fold(text: str) -> str:
    """The Hebrew spelling steps (marks, final letters, maqaf, geresh) on any text; other
    scripts are left alone. Run after the English step, which drops the niqqud."""
    text = text.translate(_HEBREW_MARKS)
    text = _IN_WORD_MARK.sub("", text)
    return text.translate(_FINALS)


def is_hebrew(word: str) -> bool:
    """True if the word is all Hebrew letters (after :func:`fold`)."""
    return _HEBREW_WORD.fullmatch(word) is not None


def prefix_variants(word: str) -> list[str]:
    """The word without each allowed prefix, longest stem first; empty for an excepted word."""
    if word in NOT_PREFIXED:
        return []
    return [
        word[len(prefix) :]
        for prefix in sorted(PREFIXES, key=lambda p: (len(p), p))
        if word.startswith(prefix) and len(word) - len(prefix) >= MIN_STEM
    ]


class HebrewNormalizer:
    """Keyword-search normalizer for Hebrew, English and mixed text, word by word by script."""

    lang = "he"

    def __init__(
        self, prefixes: PrefixMode = DEFAULT_PREFIX_MODE, lemmatizer: Lemmatizer | None = None
    ) -> None:
        if prefixes not in PREFIX_MODES:
            raise ValueError(f"Unknown Hebrew prefix mode {prefixes!r}; use one of {PREFIX_MODES}")
        if (prefixes == "model") != (lemmatizer is not None):
            raise ValueError("Prefix mode 'model', and only it, needs a lemmatizer")
        self.prefixes: PrefixMode = prefixes
        self._lemmatizer = lemmatizer
        self._english = EnglishNormalizer()

    def normalize(self, text: str) -> str:
        """Clean the text: the English steps, then the Hebrew ones. Idempotent."""
        return fold(self._english.normalize(text))

    def terms(self, text: str) -> list[str]:
        """The words for the keyword index, in order. A Hebrew word is followed by its prefix
        variants (mode ``rules``) or its lemmas (mode ``model``); every other word is as
        :class:`EnglishNormalizer` gives it."""
        normalized = self.normalize(text)
        lemmas = self._lemmas(text) if self._lemmatizer is not None else {}
        return list(self._expand(self._english.terms(normalized), lemmas))

    def term_groups(self, text: str) -> list[list[str]]:
        """The words of ``text`` once each, every one with the forms the index may hold for it:
        a Hebrew word with its prefix variants (or lemmas), any other word alone. Asks "is this
        word anywhere in the index?" fairly: "ובבית" counts as found when "בית" is (Phase 7)."""
        normalized = self.normalize(text)
        lemmas = self._lemmas(text) if self._lemmatizer is not None else {}
        groups: dict[str, list[str]] = {}
        for word in self._english.terms(normalized):
            if word not in groups:
                groups[word] = list(self._expand([word], lemmas))
        return [group for group in groups.values() if group]

    def _lemmas(self, text: str) -> dict[str, set[str]]:
        """Each Hebrew word of ``text`` (folded) with its lemmas there (folded, other than it).
        The model reads the words with their final letters, as they are written."""
        assert self._lemmatizer is not None
        cleaned = _IN_WORD_MARK.sub("", self._english.normalize(text).translate(_HEBREW_MARKS))
        words = _HEBREW_WORD.findall(cleaned)
        found: dict[str, set[str]] = {}
        for word, lemma in zip(words, self._lemmatizer.lemmas(words), strict=True):
            if lemma is None:
                continue
            word, lemma = fold(word), fold(lemma)
            if lemma != word and len(lemma) > 1 and is_hebrew(lemma):
                found.setdefault(word, set()).add(lemma)
        return found

    def _expand(self, words: Iterable[str], lemmas: dict[str, set[str]]) -> Iterable[str]:
        for word in words:
            if not is_hebrew(word):
                yield word
            elif len(word) > 1:
                yield word
                if self.prefixes == "rules":
                    yield from prefix_variants(word)
                elif self.prefixes == "model":
                    yield from sorted(lemmas.get(word, ()))
