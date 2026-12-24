"""Search results: files ranked by their best chunk, the same way for every kind of search.

Meaning search (``semantic.py``) and keyword search (``lexical.py``) both start from scored chunks
and end with files. The rule is shared, so the two lists can be compared and combined (Phase 3
fusion):

* A file scores as its **best** chunk, and the result points at that chunk: its page, paragraph or
  lines. Summing would favour long files; averaging would punish a long file whose answer is on
  one page.
* Copies of a file (the same bytes) share their chunks (ADR-016), so they are one result: the
  first path, with the others in ``also_at``.
* Only chunks of ``indexed`` files count: chunks of a file whose vectors aren't saved yet, or left
  over from a crash, are skipped.
* Equal scores are ordered by chunk id within a file and by path between files, so the same query
  gives the same results every run (evaluation numbers depend on it, Phase 2).
"""

import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass

from deepsearch.store import catalog
from deepsearch.store.filters import Scope

NAME_LOCATOR = "name"
"""``FileHit.locator_kind`` of a file found by its name that has no chunk (no text to show)."""

TEXT_IN_PHOTO = "text in photo"
"""The place of a photo found by the text in it (Phase 12): its card shows that text."""

_PLURALS = {
    "page": "pages",
    "line": "lines",
    "paragraph": "paragraphs",
    "sheet": "sheets",
    "slide": "slides",
}


def place(kind: str, start: int, end: int) -> str:
    """Where a chunk is: "page 3", "pages 3-4", "lines 10-24"; "photo" for a photo's one chunk;
    "name only" for a file found by its name that has no text to show."""
    if kind == NAME_LOCATOR:
        return "name only"
    if kind == "image":  # a photo is one unit: no page or line to point to
        return "photo"
    if kind == "photo_text":  # read by the page reader: may have mistakes
        return TEXT_IN_PHOTO
    if start == end:
        return f"{kind} {start}"
    return f"{_PLURALS.get(kind, kind)} {start}-{end}"


@dataclass(frozen=True, slots=True)
class FileHit:
    """One file in the results, with its best chunk."""

    path: str
    score: float
    """The best chunk's score (higher is better). Its scale depends on the search: cosine
    similarity for meaning search, BM25 for keyword search."""
    chunk_id: int
    locator_kind: str
    """What the locator counts: "page", "paragraph", "line", "sheet" or "slide"; "image" for a
    photo (one unit)
    and "photo_text" for the text read in it;
    :data:`NAME_LOCATOR` for a file found by name that has no chunk."""
    locator_start: int
    locator_end: int
    text: str
    """The best chunk's text, for a snippet."""
    also_at: tuple[str, ...] = ()
    """Other files with the same content (copies, ADR-016), by path."""
    matched_by: tuple[str, ...] = ()
    """Which searches found it, after fusion: ``("meaning",)``, ``("words",)`` or both. Empty for
    a single search."""

    @property
    def has_text(self) -> bool:
        """Whether the file has indexed text: false for a file found only by its name (kept by
        name only, no text, or failed). Meaning and keyword search can never return it."""
        return self.locator_kind != NAME_LOCATOR

    @property
    def paths(self) -> tuple[str, ...]:
        """Every location of the result: ``path`` first, then the copies."""
        return (self.path, *self.also_at)


def best_chunk_per_file(
    conn: sqlite3.Connection,
    scored_chunks: Iterable[tuple[int, float]],
    *,
    scope: Scope | None = None,
    photo_text: bool | None = None,
) -> list[FileHit]:
    """Files ranked by their best chunk, from ``(chunk_id, score)`` pairs in any order. With
    ``scope``, only its files (a copy outside it isn't named either). ``photo_text``: only text read
    in photos (True), or everything but that (False)."""
    # Between equal scores, the first chunk of a file stands for it: the earliest passage.
    ranked = sorted(scored_chunks, key=lambda pair: (-pair[1], pair[0]))
    rows = catalog.searchable_chunk_rows(
        conn, [chunk_id for chunk_id, _ in ranked], files=None if scope is None else scope.files
    )
    best: dict[int, FileHit] = {}  # by content id, in the order first seen: best first
    for chunk_id, score in ranked:
        row = rows.get(chunk_id)
        if row is None or row.content_id in best:
            continue
        if photo_text is not None and (row.locator_kind == "photo_text") != photo_text:
            continue
        best[row.content_id] = FileHit(
            path=row.paths[0],
            score=score,
            chunk_id=row.id,
            locator_kind=row.locator_kind,
            locator_start=row.locator_start,
            locator_end=row.locator_end,
            text=row.text,
            also_at=row.paths[1:],
        )
    return sorted(best.values(), key=lambda hit: (-hit.score, hit.path))
