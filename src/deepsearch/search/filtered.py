"""Search with the filters a query asks for: "PDFs from last week about taxes" (Phase 11).

The query parser (:mod:`deepsearch.search.query_parser`) says what was asked; this module answers
in up to three parts, so that a filter never hides a file silently (owner, 2026-12-22):

1. **The files asked for**: only PDFs from last week are ranked (``scope``).
2. **Related types** (Word files from last week), after them: up to :data:`EXTRA_SHOWN` good
   matches keep a place even when the list is full, and more of them fill a short list. PDFs that
   aren't good matches themselves come after those: "pdf of the thesis proposal" shows the Word
   file with the proposal before PDFs about something else.
3. **Outside the filter**: up to :data:`EXTRA_SHOWN` good matches of any type and date, shown
   apart.

A match is *good* when meaning search is sure of it (its score is at least ``sure``, measured per
model) or every word of the query is in its name. A query that is only filters ("PDFs from last
week") has nothing to rank: its files come newest first.
"""

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from pathlib import PurePath

from deepsearch.search import factory
from deepsearch.search.hybrid import MEANING, NAME, PHOTO_TEXT, Ranked, Searcher
from deepsearch.search.query_parser import ParsedQuery
from deepsearch.search.query_words import CATEGORY_EXTENSIONS
from deepsearch.search.results import NAME_LOCATOR, FileHit
from deepsearch.search.sorting import SortOrder, in_order
from deepsearch.search.trust import ALL_WORDS
from deepsearch.store import catalog
from deepsearch.store.filters import Scope, id_list, scope_of

EXTRA_SHOWN = 3
"""How many related and how many outside matches are shown at least and at most (see above)."""

PHRASE_WORDS = 3
"""How many words a query needs before finding all of it, word for word, counts as a phrase."""


@dataclass(frozen=True)
class Filtered:
    """The answer to a query with filters."""

    found: Ranked
    """The files asked for, then the related ones."""
    outside: list[FileHit] = field(default_factory=list[FileHit])
    """Good matches the filters leave out."""
    everything: Ranked | None = None
    """The same search without filters: "nothing answers this" is judged on all files. None for
    a query without words to search for."""


def search_filtered(
    conn: sqlite3.Connection,
    searcher: Searcher,
    parsed: ParsedQuery,
    top: int = 10,
    *,
    ext: Sequence[str] = (),
    sure: float | None = None,
    photos_wanted: bool = False,
    order: SortOrder = "best",
) -> Filtered:
    """The answer to ``parsed``, whose filter must not be empty. ``ext`` (the type menu) replaces
    the types the query names. ``sure``: the meaning score of a good match
    (:func:`deepsearch.search.trust.sure_for`); None: every match counts as good. ``order``
    is for a query that is only filters; other results are sorted by the caller."""
    asked = _scope(conn, parsed, tuple(ext) or parsed.ext)
    related_ext = () if ext else parsed.related_ext()
    related = _scope(conn, parsed, related_ext) if related_ext else Scope(frozenset(), frozenset())
    if not parsed.text:
        newest = _with_related(
            listed_files(conn, asked, top, order), listed_files(conn, related, top, order), top
        )
        return Filtered(Ranked(hits=newest, lists={}))

    def ranked(scope: Scope | None) -> Ranked:
        return factory.ranked(searcher, parsed.text, top, photos_wanted=photos_wanted, scope=scope)

    found = ranked(asked)
    close = ranked(related) if related.files else Ranked(hits=[], lists={})
    close_hits = _good(close, sure) if found.hits else close.hits
    everything = ranked(None)
    inside = asked.files | related.files
    ids = catalog.file_ids(conn, [path for hit in everything.hits for path in hit.paths])
    outside = [
        hit
        for hit in _good(everything, sure)
        if not any(ids.get(path) in inside for path in hit.paths)
    ]
    return Filtered(
        found=Ranked(
            hits=_with_related(found.hits, close_hits, top, good=_good(found, sure)),
            lists=found.lists,
            coverage=found.coverage,
            route=found.route,
            photo_query=found.photo_query,
        ),
        outside=outside[:EXTRA_SHOWN],
        everything=everything,
    )


def listed_files(
    conn: sqlite3.Connection, scope: Scope, top: int, order: SortOrder = "best"
) -> list[FileHit]:
    """The files of ``scope``, each with its first passage: last changed first, unless ``order``
    asks for the largest or for names."""
    if order == "name":  # in Python, so that every language's capital letters count as small ones
        by_name = catalog.paths_of(conn, scope.files)
        by_name.sort(key=lambda path: (PurePath(path).name.casefold(), path))
        ids = catalog.file_ids(conn, by_name[:top])
        scope = Scope(frozenset(ids.values()), scope.contents)
    column = "size" if order == "largest" else "mtime_ns"
    rows = conn.execute(
        "SELECT files.path, (SELECT id FROM chunks WHERE chunks.content_id = files.content_id"
        " ORDER BY ordinal LIMIT 1) FROM files WHERE files.id IN (SELECT value FROM json_each(?))"
        f" ORDER BY files.{column} DESC, files.path LIMIT ?",
        (id_list(scope.files), top),
    ).fetchall()
    first = [int(row[1]) for row in rows if row[1] is not None]
    chunks = catalog.searchable_chunk_rows(conn, first)
    hits: list[FileHit] = []
    for path, chunk_id in rows:
        chunk = None if chunk_id is None else chunks.get(int(chunk_id))
        if chunk is None:
            hits.append(FileHit(str(path), 0.0, 0, NAME_LOCATOR, 0, 0, ""))
        else:
            place = (chunk.locator_kind, chunk.locator_start, chunk.locator_end)
            hits.append(FileHit(str(path), 0.0, chunk.id, *place, chunk.text))
    return in_order(conn, hits, order) if order == "name" else hits


def _scope(conn: sqlite3.Connection, parsed: ParsedQuery, ext: Sequence[str]) -> Scope:
    wanted = replace(parsed.file_filter(), ext=tuple(ext))
    scope = scope_of(conn, wanted)
    if scope is None:
        raise ValueError("this query has no filter: search it as usual")
    return scope


def _with_related(
    asked: list[FileHit],
    related: list[FileHit],
    top: int,
    good: Sequence[FileHit] | None = None,
) -> list[FileHit]:
    """``asked`` first; ``related`` after it, in the room left or in at least
    :data:`EXTRA_SHOWN` places (never more than half of the list). With ``good`` (the good
    matches in ``asked``), ``related`` comes right after the last of those instead of at the end;
    the order within ``asked`` never changes."""
    places = max(top - len(asked), min(EXTRA_SHOWN, top // 2))
    extra = related[:places]
    kept = asked[: top - len(extra)]
    after = len(kept)
    if good is not None:
        paths = {hit.path for hit in good}
        after = max((place for place, hit in enumerate(kept, 1) if hit.path in paths), default=0)
    return kept[:after] + extra + kept[after:]


def _good(found: Ranked, sure: float | None) -> list[FileHit]:
    """The hits worth showing beside the files asked for (see the module docstring)."""
    if sure is None or MEANING not in found.lists:
        return found.hits
    good = {hit.path for hit in found.lists[MEANING] if hit.score >= sure}
    good |= {hit.path for hit in found.lists.get(NAME, ()) if hit.score >= ALL_WORDS}
    good |= {hit.path for hit in found.lists.get(PHOTO_TEXT, ())}
    return [hit for hit in found.hits if hit.path in good]


def is_phrase(query: str) -> bool:
    """Whether ``query`` is long enough to be looked for word for word."""
    return len(_plain(query).split()) >= PHRASE_WORDS


def holds_phrase(text: str, query: str) -> bool:
    """Whether ``text`` has the whole query word for word (case, quotes and spacing aside)."""
    return is_phrase(query) and _plain(query) in _plain(text)


def _plain(text: str) -> str:
    return " ".join(text.casefold().replace('"', " ").split())


def type_label(ext: Sequence[str]) -> str:
    """The file types of a filter, as shown to the user: "Image" for every image type, else the
    extensions ("PDF", "DOCX, DOC"). Empty without a type filter."""
    for category, every in CATEGORY_EXTENSIONS.items():
        if set(ext) == set(every):
            return category.capitalize()
    return ", ".join(e.upper() for e in ext)


def date_label(start: date | None, end: date | None) -> str:
    """The dates of a filter, as short as they can be said: "2025", "November 2026",
    "21 December 2026" or "1 April 2026 - 30 September 2026". Empty without a date filter."""
    if start is None or end is None:
        return ""
    if start == end:
        return _day(start)
    if start.day == 1 and (end + timedelta(days=1)).day == 1:
        if (start.year, start.month) == (end.year, end.month):
            return f"{start:%B} {start.year}"
        if start.year == end.year and (start.month, end.month) == (1, 12):
            return str(start.year)
    return f"{_day(start)} - {_day(end)}"


def _day(day: date) -> str:
    return f"{day.day} {day:%B} {day.year}"
