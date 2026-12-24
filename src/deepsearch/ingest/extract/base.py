"""What every extractor returns, and the text clean-up they all share."""

import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

LocatorKind = Literal["page", "paragraph", "line", "sheet", "slide", "image", "photo_text"]


@dataclass(frozen=True, slots=True)
class Locator:
    """Where a piece of text is in its file, so a search result can point the user to it.

    ``start`` and ``end`` are 1-based and inclusive: pages in a PDF, paragraphs (a table counts as
    one) in a Word file, lines in a text or CSV file, sheets in an Excel file, slides in a
    presentation. A photo is one unit: ``image`` 1-1, and ``photo_text`` 1-1 for the text read in
    it.
    """

    kind: LocatorKind
    start: int
    end: int


@dataclass(frozen=True, slots=True)
class Segment:
    """A piece of a file's text — a paragraph, a table or a page — with its location."""

    text: str
    locator: Locator


Extractor = Callable[[Path], list[Segment]]
"""Reads one file and returns its text as segments, in reading order."""


class ExtractionError(Exception):
    """A file couldn't be read: damaged, encrypted, or not what its extension says."""


_LINE_BREAKS = re.compile(r"\r\n?|[\x0b\x0c\x85\N{LINE SEPARATOR}\N{PARAGRAPH SEPARATOR}]")
# Control characters (Unicode category Cc), except tab and newline.
_CONTROL = re.compile(r"[\x00-\x08\x0e-\x1f\x7f-\x9f]")


def clean_text(text: str) -> str:
    """One kind of line ending (``\\n``) and no control characters, whatever the source format.

    Nothing else changes: no lower-casing, no accent removal, and every script (Hebrew, Arabic,
    CJK…) is kept as is. Normalization for search is a separate, per-language step (Phase 3).
    """
    return _CONTROL.sub("", _LINE_BREAKS.sub("\n", text))
