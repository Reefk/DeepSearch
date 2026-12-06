"""Chunking: cut a file's segments into pieces the embedding model can read (ADR-004).

Paragraph first:

1. A segment (a paragraph of a text file, a Word block, a PDF page) that fits in ``max_tokens`` is
   one unit. A longer one is cut at blank lines and sentence ends; a sentence that is still too long
   at line breaks, then at spaces; and a "word" that is still too long (Chinese without spaces, a
   long code string) into slices of characters. No language is assumed.
2. Units are packed, in order, into chunks of at most ``max_tokens``. A segment that fits in one
   chunk is never split over two: if it doesn't fit in what is left of the current chunk, a new
   chunk starts. A segment too long for any chunk is cut anyway, so it just continues the current
   chunk (a heading stays with the text after it).
3. A new chunk starts with the last units of the previous one, up to ``overlap_tokens``, so text
   near a cut keeps some context. Keeping a segment whole wins over overlap.

Sizes are counted with the embedding model's tokenizer, passed in as ``count_tokens``. A chunk's
size is the sum of its units' sizes; counting the joined text can differ by about a token per join,
and the model's own limit (512 tokens for e5) leaves room for that and for its "passage: " prompt.
"""

import re
import unicodedata
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from itertools import groupby

from deepsearch.ingest.extract.base import Locator, Segment

TokenCounter = Callable[[str], int]
"""How many tokens the embedding model sees in a text (special tokens not included)."""

# Where a segment that is too long may be cut, best place first.
_BREAKS = (
    re.compile(
        r"\n\s*\n"  # a blank line
        r"|(?<=[.!?…؟])\s+"  # . ! ? … or the Arabic question mark, then a space
        # the Chinese/Japanese full stop, ! and ?, which usually have no space after them
        r"|(?<=[\N{IDEOGRAPHIC FULL STOP}\N{FULLWIDTH EXCLAMATION MARK}"
        r"\N{FULLWIDTH QUESTION MARK}])\s*"
    ),
    re.compile(r"\n"),  # line breaks
    re.compile(r"\s+"),  # spaces
)
# A slice of a word with no spaces starts at this many characters per allowed token and halves until
# it fits, so a huge blob is never sent to the tokenizer in one piece.
_MAX_CHARS_PER_TOKEN = 16


@dataclass(frozen=True, slots=True)
class Chunk:
    text: str
    locator: Locator
    tokens: int


@dataclass(frozen=True, slots=True)
class _Unit:
    """A piece of one segment, ``segments[segment].text[start:end]``, that is never cut further."""

    segment: int
    start: int
    end: int
    tokens: int
    locator: Locator


def chunk_segments(
    segments: Sequence[Segment],
    count_tokens: TokenCounter,
    *,
    max_tokens: int,
    overlap_tokens: int,
) -> list[Chunk]:
    """The chunks of one file, in reading order. Blank segments are ignored."""
    if max_tokens < 1 or not 0 <= overlap_tokens * 2 <= max_tokens:
        raise ValueError(
            f"Need max_tokens >= 1 and 0 <= overlap_tokens <= max_tokens / 2, "
            f"got {max_tokens} and {overlap_tokens}"
        )
    if len({segment.locator.kind for segment in segments}) > 1:
        raise ValueError("All segments of one file must use the same kind of locator")

    chunks: list[Chunk] = []
    current: list[_Unit] = []
    size = 0  # tokens in `current`

    def start_next_chunk(room_needed: int) -> None:
        nonlocal current, size
        chunks.append(_join(current, segments))
        current = _overlap(current, min(overlap_tokens, max_tokens - room_needed))
        size = sum(unit.tokens for unit in current)

    for index, segment in enumerate(segments):
        units = _units(segment, index, count_tokens, max_tokens)
        whole = sum(unit.tokens for unit in units)
        if current and whole <= max_tokens and size + whole > max_tokens:
            start_next_chunk(room_needed=whole)  # keep the segment in one piece
        for unit in units:
            if current and size + unit.tokens > max_tokens:
                start_next_chunk(room_needed=unit.tokens)
            current.append(unit)
            size += unit.tokens
    if current:
        chunks.append(_join(current, segments))
    return chunks


def _overlap(units: list[_Unit], budget: int) -> list[_Unit]:
    """The last units of a finished chunk, at most ``budget`` tokens, to start the next one with.

    It can never be the whole chunk: a chunk is only finished when the next piece doesn't fit next
    to it, and the budget leaves room for that piece.
    """
    kept: list[_Unit] = []
    total = 0
    for unit in reversed(units):
        if total + unit.tokens > budget:
            break
        kept.append(unit)
        total += unit.tokens
    kept.reverse()
    return kept


def _join(units: list[_Unit], segments: Sequence[Segment]) -> Chunk:
    """Pieces of one segment keep the text between them (spaces, line breaks); different segments
    are separated by a blank line."""
    parts: list[str] = []
    for index, group in groupby(units, key=lambda unit: unit.segment):
        pieces = list(group)
        parts.append(segments[index].text[pieces[0].start : pieces[-1].end])
    first, last = units[0].locator, units[-1].locator
    return Chunk(
        text="\n\n".join(parts),
        locator=Locator(first.kind, first.start, last.end),
        tokens=sum(unit.tokens for unit in units),
    )


def _units(
    segment: Segment, index: int, count_tokens: TokenCounter, max_tokens: int
) -> list[_Unit]:
    """Cut one segment into as few pieces as possible, each at most ``max_tokens``."""
    spans = list(_fit(segment.text, 0, len(segment.text), count_tokens, max_tokens, level=0))
    locator = segment.locator
    if locator.kind != "line":
        # A page or a Word block is the smallest place we can point to.
        return [_Unit(index, start, end, tokens, locator) for start, end, tokens in spans]

    # Text files: narrow the line numbers to the piece. Pieces come in order, so the line breaks
    # are counted once, moving forward (a huge one-paragraph log file stays fast).
    units: list[_Unit] = []
    line, position = locator.start, 0
    for start, end, tokens in spans:
        line += segment.text.count("\n", position, start)
        position = start
        last_line = line + segment.text.count("\n", start, end)
        units.append(_Unit(index, start, end, tokens, Locator("line", line, last_line)))
    return units


def _fit(
    text: str, start: int, end: int, count_tokens: TokenCounter, max_tokens: int, level: int
) -> Iterator[tuple[int, int, int]]:
    """``(start, end, tokens)`` pieces of ``text[start:end]``, each at most ``max_tokens``."""
    start, end = _trim(text, start, end)
    if start == end:
        return
    tokens = count_tokens(text[start:end])
    if tokens <= max_tokens:
        yield start, end, tokens
    elif level < len(_BREAKS):
        position = start
        for match in _BREAKS[level].finditer(text, start, end):
            yield from _fit(text, position, match.start(), count_tokens, max_tokens, level + 1)
            position = match.end()
        yield from _fit(text, position, end, count_tokens, max_tokens, level + 1)
    else:
        yield from _slices(text, start, end, count_tokens, max_tokens)


def _slices(
    text: str, start: int, end: int, count_tokens: TokenCounter, max_tokens: int
) -> Iterator[tuple[int, int, int]]:
    """Cut a run of text with no spaces into slices of at most ``max_tokens``."""
    while start < end:
        stop = min(end, start + max_tokens * _MAX_CHARS_PER_TOKEN)
        tokens = count_tokens(text[start:stop])
        while tokens > max_tokens and stop - start > 1:
            stop = start + (stop - start) // 2
            tokens = count_tokens(text[start:stop])
        # Never cut between a letter and its combining marks (Hebrew niqqud, accents).
        while start + 1 < stop < end and unicodedata.combining(text[stop]):
            stop -= 1
            tokens = count_tokens(text[start:stop])
        yield start, stop, tokens
        start = stop


def _trim(text: str, start: int, end: int) -> tuple[int, int]:
    """Drop whitespace at the end and blank lines at the start of ``text[start:end]``, but keep the
    indentation of its first line (code, nested lists)."""
    while end > start and text[end - 1].isspace():
        end -= 1
    first_visible = start
    while first_visible < end and text[first_visible].isspace():
        first_visible += 1
    if first_visible == end:
        return end, end
    line_break = text.rfind("\n", start, first_visible)
    return (line_break + 1 if line_break >= 0 else start), end
