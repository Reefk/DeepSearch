"""Guess the language of a piece of text: Hebrew, English, or a mix of both.

It only counts letters. Hebrew letters (with or without niqqud) count for Hebrew, Latin letters
(A-Z, a-z and accented ones such as "é") count for English. Digits, punctuation, spaces and other
scripts are ignored. The share of Hebrew among those letters decides the answer.

The result fills the ``lang`` column of files and chunks, for statistics and the per-language
evaluation. Search does not read it: keyword search looks at the script of each word.
"""

import unicodedata
from typing import Literal

Language = Literal["he", "en", "mixed"]

HEBREW_SHARE = 0.8
"""From this share of Hebrew letters (among Hebrew + Latin letters) up, the text is Hebrew."""
LATIN_SHARE = 0.2
"""Up to this share of Hebrew letters, the text is English. Between the two it is mixed."""
NO_LETTERS: Language = "en"
"""Text with no Hebrew or Latin letters (digits, punctuation, empty). It was the old default for
every chunk, and the English rules are what such text gets anyway."""

_ALEF = "\u05d0"
_TAV = "\u05ea"


def _is_hebrew_letter(char: str) -> bool:
    """A Hebrew letter. Niqqud marks (U+05B0-U+05C7) are outside the range, so they don't count."""
    return _ALEF <= char <= _TAV


def _is_latin_letter(char: str) -> bool:
    """A Latin letter, accented or not (its Unicode name starts with "LATIN")."""
    if char < "\u0080":
        return "a" <= char <= "z" or "A" <= char <= "Z"
    return char.isalpha() and unicodedata.name(char, "").startswith("LATIN")


def detect(text: str) -> Language:
    """The language of ``text``: ``"he"``, ``"en"`` or ``"mixed"`` (see the module docstring)."""
    hebrew, latin = _letters(text)
    letters = hebrew + latin
    if letters == 0:
        return NO_LETTERS
    share = hebrew / letters
    if share >= HEBREW_SHARE:
        return "he"
    if share <= LATIN_SHARE:
        return "en"
    return "mixed"


def direction(text: str) -> Literal["rtl", "ltr"]:
    """Which way ``text`` reads as a whole: right to left when at least half of its letters are
    Hebrew, else left to right (also with no letters at all).

    The page uses it for snippets and passages instead of the browser's ``dir="auto"``, which
    goes by the first letter only: a Hebrew passage that starts with "Acme" would read left to
    right, and code with a Hebrew comment on top right to left.
    """
    hebrew, latin = _letters(text)
    return "rtl" if hebrew and hebrew >= latin else "ltr"


def _letters(text: str) -> tuple[int, int]:
    """How many Hebrew letters and how many Latin letters ``text`` has."""
    hebrew = sum(1 for char in text if _is_hebrew_letter(char))
    latin = sum(1 for char in text if _is_latin_letter(char))
    return hebrew, latin
