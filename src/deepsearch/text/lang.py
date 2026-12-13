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
    hebrew = sum(1 for char in text if _is_hebrew_letter(char))
    latin = sum(1 for char in text if _is_latin_letter(char))
    letters = hebrew + latin
    if letters == 0:
        return NO_LETTERS
    share = hebrew / letters
    if share >= HEBREW_SHARE:
        return "he"
    if share <= LATIN_SHARE:
        return "en"
    return "mixed"
