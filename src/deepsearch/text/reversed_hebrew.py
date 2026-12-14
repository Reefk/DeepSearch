"""Find and repair Hebrew that a PDF gives back reversed.

Some PDF makers store right-to-left text the way it looks on the page ("visual order"): the
letters of each line from left to right. Reading such a PDF gives "םולש" instead of "שלום", and a
search for the real word can't find it.

**The sign.** Five Hebrew letters have a final form (ם ן ץ ף ך). In normal text the final form
ends a word, and the plain form (מ נ צ פ כ) starts many words but almost never ends one. Reversed
text shows the opposite: a final form at the start of a word, a plain form at its end. Words that
touch a geresh or gershayim are skipped, because acronyms and abbreviations (מנכ"ל, פרופ')
really do end in a plain form.

**The decision** is made per line when the line's own signs are clear, else the whole page's
signs decide. Pages can mix both: a PDF may draw its body in reading order and a table or header
reversed.

**The repair** reverses the line, then turns its left-to-right runs (English words, numbers)
back, since a PDF in visual order already has those the right way round.
"""

import logging
import re
from dataclasses import dataclass

logger = logging.getLogger(__name__)

PAGE_MIN_SIGNS = 3
"""A page counts as reversed only with at least this many reversed signs, and more of them than
normal ones. A page with fewer is too short to judge as a whole."""

LINE_MARGIN = 2
"""A line decides for itself when one kind of sign outnumbers the other by this much; otherwise it
follows its page. A single odd word can't flip a line."""

FINAL_FORMS = frozenset("םןץףך")
PLAIN_FORMS = frozenset("מנצפכ")

_HEBREW = "\u0590-\u05ff\ufb1d-\ufb4f"  # the Hebrew block and its presentation forms
_LETTERS = "\u05d0-\u05ea"
_MARKS = "\u0591-\u05bd\u05bf\u05c1\u05c2\u05c4\u05c5\u05c7"  # niqqud and cantillation marks
_QUOTES = "'\"\u05f3\u05f4\u2019"  # geresh and gershayim: ASCII, Hebrew, typographic

_WORD = re.compile(
    f"(?<![{_QUOTES}{_LETTERS}{_MARKS}])[{_LETTERS}][{_LETTERS}{_MARKS}]*"
    f"(?![{_QUOTES}{_LETTERS}{_MARKS}])"
)
_NOT_A_LETTER = re.compile(f"[^{_LETTERS}]")
_HEBREW_LETTER = re.compile(f"[{_LETTERS}]")
_LTR_LETTER = re.compile(f"[^\\W\\d_{_HEBREW}]")  # a letter of any other script: Latin, Cyrillic…
_LTR_CHAR = f"[^\\W_{_HEBREW}]"  # such a letter, or a digit
_LTR_SPAN = re.compile(f"{_LTR_CHAR}(?:[^{_HEBREW}]*{_LTR_CHAR})?")
_HEBREW_SPAN = re.compile(f"[{_HEBREW}](?:(?:(?!{_LTR_CHAR}).)*[{_HEBREW}])?")
_LETTER_WITH_MARKS = re.compile(f"(?s).[{_MARKS}]*")  # a character and the marks that follow it
_MIRROR = str.maketrans("()[]{}<>", ")(][}{><")


@dataclass(frozen=True, slots=True)
class Signs:
    """How many signs in a text say normal Hebrew, and how many say reversed."""

    normal: int = 0
    reversed: int = 0

    def __add__(self, other: "Signs") -> "Signs":
        return Signs(self.normal + other.normal, self.reversed + other.reversed)


def signs(text: str) -> Signs:
    """Count the final-letter signs in ``text`` (see the module docstring)."""
    normal = reversed_ = 0
    for match in _WORD.finditer(text):
        word = _NOT_A_LETTER.sub("", match.group())
        if len(word) < 2:
            continue
        first, last = word[0], word[-1]
        normal += (last in FINAL_FORMS) + (first in PLAIN_FORMS)
        reversed_ += (first in FINAL_FORMS) + (last in PLAIN_FORMS)
    return Signs(normal, reversed_)


def fix_reversed_hebrew(text: str) -> str:
    """``text`` (one PDF page, lines split by ``\\n``) with its reversed Hebrew lines repaired.

    Text without reversed Hebrew comes back unchanged.
    """
    lines = text.split("\n")
    line_signs = [signs(line) for line in lines]
    page = sum(line_signs, Signs())
    if page.reversed == 0:
        return text
    page_reversed = page.reversed >= PAGE_MIN_SIGNS and page.reversed > page.normal
    fixed = 0
    for index, (line, own) in enumerate(zip(lines, line_signs, strict=True)):
        if own.reversed - own.normal >= LINE_MARGIN:
            line_reversed = True
        elif own.normal - own.reversed >= LINE_MARGIN:
            line_reversed = False
        else:
            line_reversed = page_reversed
        if line_reversed and _HEBREW_LETTER.search(line):
            lines[index] = to_reading_order(line)
            fixed += 1
    if fixed:
        logger.debug("Repaired %d reversed Hebrew line(s) of %d", fixed, len(lines))
    return "\n".join(lines)


def to_reading_order(line: str) -> str:
    """One line from visual order (left to right on the page) to reading order.

    A line that is mostly Hebrew reads right to left: reverse all of it, then turn the English
    words and numbers back. A mostly-English line keeps its order; only its Hebrew runs turn.
    Doing this twice gives the line back, so the same function also turns a line into visual
    order (the tests use that).
    """
    if len(_HEBREW_LETTER.findall(line)) >= len(_LTR_LETTER.findall(line)):
        return _LTR_SPAN.sub(lambda match: _reverse(match.group()), _reverse(line))
    return _HEBREW_SPAN.sub(lambda match: _reverse(match.group()), line)


def _reverse(text: str) -> str:
    """Reverse letter by letter, keeping each niqqud mark after its letter, mirroring brackets."""
    return "".join(reversed(_LETTER_WITH_MARKS.findall(text))).translate(_MIRROR)
