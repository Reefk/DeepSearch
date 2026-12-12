"""Snippets: the part of a chunk that shows why it matched, with the query's words marked
(Phase 3).

The keyword index stores normalized words only (contentless FTS5), so FTS5's own ``snippet()``
can't be used; the snippet is made here from the stored chunk text. Words are compared through the
**same** normalizer as the index and the query, so whatever keyword search matched is what gets
marked: "Café" for ``cafe``, ``INV-2024-11`` for ``inv 2024``.

1. The text is put on one line (runs of spaces and line breaks become one space).
2. A word is a run of non-space characters, without the punctuation at its ends (``(INV-2024-11),``
   gives ``INV-2024-11``); it matches when one of its normalized terms is one of the query's.
3. The window of at most ``limit`` characters with the most *different* matched query words is
   chosen (the earliest such window on a tie), starting a little before its first match and cut
   at spaces. Without a match, the snippet is the start of the text.
"""

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass

from deepsearch.text.normalize import get_normalizer

SNIPPET_CHARS = 250
LEAD_CHARS = 40
"""Context kept before the first marked word, so the snippet doesn't start on it."""
ELLIPSIS = "…"
_RUN = re.compile(r"\S+")


@dataclass(frozen=True, slots=True)
class Snippet:
    text: str
    marks: tuple[tuple[int, int], ...] = ()
    """Character spans of ``text`` to highlight, in order: ``text[start:end]`` is a matched word."""


@dataclass(frozen=True, slots=True)
class _Word:
    start: int
    end: int
    hits: frozenset[str]
    """The query's terms this word matches."""


def make_snippet(
    text: str, query: str, *, lang: str | None = None, limit: int = SNIPPET_CHARS
) -> Snippet:
    """The part of ``text`` that best shows ``query``'s words: at most ``limit`` characters, plus
    a ``…`` where it was cut."""
    flat = " ".join(text.split())
    normalizer = get_normalizer(lang)
    matches = _matches(flat, normalizer.terms, set(normalizer.terms(query)))
    start = _cut_start(flat, max(0, _best_start(matches, limit) - LEAD_CHARS)) if matches else 0
    end = _cut_end(flat, start + limit)
    prefix = ELLIPSIS if start > 0 else ""
    suffix = ELLIPSIS if end < len(flat) else ""
    shift = len(prefix) - start
    marks = tuple(
        (word.start + shift, word.end + shift)
        for word in matches
        if start <= word.start and word.end <= end
    )
    return Snippet(prefix + flat[start:end] + suffix, marks)


def mark_words(text: str, query: str, *, lang: str | None = None) -> Snippet:
    """All of ``text``, as is (line breaks kept), with every word that matches ``query`` marked:
    for a preview. Words match through the same normalizer as the keyword index."""
    normalizer = get_normalizer(lang)
    matches = _matches(text, normalizer.terms, set(normalizer.terms(query)))
    return Snippet(text, tuple((word.start, word.end) for word in matches))


def _matches(flat: str, terms: Callable[[str], list[str]], wanted: set[str]) -> list[_Word]:
    """The words of ``flat`` that match one of the ``wanted`` terms, in order."""
    found: list[_Word] = []
    for run in _RUN.finditer(flat):
        start, end = run.start(), run.end()
        while start < end and _is_edge_punctuation(flat[start]):
            start += 1
        while end > start and _is_edge_punctuation(flat[end - 1]):
            end -= 1
        hits = frozenset(terms(flat[start:end])) & wanted if start < end else frozenset[str]()
        if hits:
            found.append(_Word(start, end, hits))
    return found


def _is_edge_punctuation(char: str) -> bool:
    return unicodedata.category(char)[0] in "PS"  # punctuation and symbols: ( ) , . " $ ...


def _best_start(matches: list[_Word], limit: int) -> int:
    """Where the window with the most different matched terms starts: at one of the matches."""
    best_start, best_count = matches[0].start, 0
    for first, word in enumerate(matches):
        covered: set[str] = set()
        for later in matches[first:]:
            if later.end - word.start > limit - LEAD_CHARS:
                break
            covered |= later.hits
        if len(covered) > best_count:
            best_start, best_count = word.start, len(covered)
    return best_start


def _cut_start(flat: str, position: int) -> int:
    """``position``, moved back to the start of its word (unless the word is very long)."""
    if position <= 0 or flat[position - 1] == " ":
        return max(0, position)
    space = flat.rfind(" ", 0, position)
    return space + 1 if space != -1 and position - space <= LEAD_CHARS else position


def _cut_end(flat: str, position: int) -> int:
    """``position``, moved back to the end of the last whole word (unless the word is very long)."""
    if position >= len(flat):
        return len(flat)
    if flat[position] == " ":
        return position
    space = flat.rfind(" ", 0, position)
    return space if space > 0 and position - space <= LEAD_CHARS else position
