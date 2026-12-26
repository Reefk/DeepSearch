"""Which files a query's filters keep: file type and last-change date (ROADMAP Phase 11).

In simple words: the query parser (:mod:`deepsearch.search.query_parser`) turns "PDFs from last
summer" into filters: extension ``pdf``, dates April 1 to September 30. This module asks the
database which files pass them, using what the index already keeps for every file: its extension
and its last-change time. Search then ranks only those files ("filters before ranking").

There are two answers, because a file's chunks belong to its *content*, which identical files share
(ADR-016):

* :func:`matching_files`: the ids of the files that pass, to drop the others from the results;
* :func:`matching_contents`: the contents that at least one passing file holds, to narrow the
  chunks that meaning and keyword search look at.

No filter means no work: both return ``None`` for an empty filter, meaning "every file".
:func:`scope_of` asks both at once: the :class:`Scope` every search takes (``scope=``).

Dates are calendar days in the user's local time, both ends included: "until September 30" keeps
a file changed at 23:59 that evening, as Windows Explorer would show it.
"""

import json
import os
import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, tzinfo

NS_PER_SECOND = 1_000_000_000


@dataclass(frozen=True)
class FileFilter:
    """What a query keeps: these extensions (lower case, no dot; empty: any) and last changed
    between these days (``None``: no limit on that side)."""

    ext: tuple[str, ...] = ()
    date_from: date | None = None
    date_to: date | None = None
    folder: str | None = None
    """Only files inside this folder, at any depth."""
    within: tuple[str, ...] | None = None
    """Only files inside one of these folders: a limit, on top of the other filters. Empty: no file
    at all; ``None``: no limit."""

    @property
    def is_empty(self) -> bool:
        dated = self.date_from is not None or self.date_to is not None
        return not self.ext and not dated and self.folder is None and self.within is None


def inside(folder: str) -> tuple[str, str]:
    """The paths inside ``folder``: from the first text (included) to the second (not included).
    A range, not ``LIKE``: it uses the index on paths, and a ``%`` or ``_`` in a name is only a
    letter."""
    start = folder.rstrip(os.sep) + os.sep
    return start, start[:-1] + chr(ord(os.sep) + 1)


def matching_files(
    conn: sqlite3.Connection, file_filter: FileFilter, *, tz: tzinfo | None = None
) -> frozenset[int] | None:
    """The ids of the files that pass ``file_filter``, whatever their state; ``None`` when the
    filter is empty. ``tz``: the time zone of the days (default: the computer's own)."""
    where = _where(file_filter, tz)
    if where is None:
        return None
    sql, params = where
    rows = conn.execute(f"SELECT id FROM files WHERE {sql}", params)
    return frozenset(int(row[0]) for row in rows)


def matching_contents(
    conn: sqlite3.Connection, file_filter: FileFilter, *, tz: tzinfo | None = None
) -> frozenset[int] | None:
    """The contents held by at least one file that passes ``file_filter``; ``None`` when the
    filter is empty. A content shared by a passing and a failing file is kept: the results then
    show only the passing file (:func:`matching_files`)."""
    where = _where(file_filter, tz)
    if where is None:
        return None
    sql, params = where
    rows = conn.execute(
        f"SELECT DISTINCT content_id FROM files WHERE content_id IS NOT NULL AND {sql}", params
    )
    return frozenset(int(row[0]) for row in rows)


@dataclass(frozen=True)
class Scope:
    """The files one search may return: everything else is left out *before* ranking."""

    files: frozenset[int]
    contents: frozenset[int]


def scope_of(
    conn: sqlite3.Connection, file_filter: FileFilter, *, tz: tzinfo | None = None
) -> Scope | None:
    """What ``file_filter`` lets a search see; ``None`` (every file) when it is empty."""
    where = _where(file_filter, tz)
    if where is None:
        return None
    sql, params = where
    rows = conn.execute(f"SELECT id, content_id FROM files WHERE {sql}", params).fetchall()
    return Scope(
        files=frozenset(int(row[0]) for row in rows),
        contents=frozenset(int(row[1]) for row in rows if row[1] is not None),
    )


def chunks_in(conn: sqlite3.Connection, scope: Scope) -> list[int]:
    """The ids of the chunks a search within ``scope`` may match."""
    rows = conn.execute(
        "SELECT id FROM chunks WHERE content_id IN (SELECT value FROM json_each(?))",
        (id_list(scope.contents),),
    )
    return [int(row[0]) for row in rows]


PHOTO_TEXT_CHUNKS = (
    "SELECT chunks.id FROM scanned_pages"
    " JOIN chunks ON chunks.content_id = scanned_pages.content_id"
    " WHERE chunks.locator_kind = 'photo_text'"
)
"""The chunks that hold text read in photos. By way of the pages read, a short list: ``chunks``
alone would be read from end to end."""


def has_photo_text(conn: sqlite3.Connection) -> bool:
    return conn.execute(f"{PHOTO_TEXT_CHUNKS} LIMIT 1").fetchone() is not None


def photo_text_chunks(conn: sqlite3.Connection, scope: Scope | None = None) -> list[int]:
    """The ids of the chunks that hold text read in photos (within ``scope``)."""
    if scope is None:
        return [int(row[0]) for row in conn.execute(PHOTO_TEXT_CHUNKS)]
    rows = conn.execute(
        f"{PHOTO_TEXT_CHUNKS} AND chunks.content_id IN (SELECT value FROM json_each(?))",
        (id_list(scope.contents),),
    )
    return [int(row[0]) for row in rows]


def id_list(ids: Iterable[int]) -> str:
    """``ids`` as one SQL parameter, read back with ``json_each(?)``: SQLite limits how many
    parameters a statement has, and a filter can keep any number of files."""
    return json.dumps(sorted(ids))


def _where(file_filter: FileFilter, tz: tzinfo | None) -> tuple[str, list[object]] | None:
    """The SQL condition for the filter, with its parameters; ``None`` for an empty filter."""
    if file_filter.is_empty:
        return None
    clauses: list[str] = []
    params: list[object] = []
    if file_filter.ext:
        exts = sorted({ext.lower().removeprefix(".") for ext in file_filter.ext})
        clauses.append(f"ext IN ({', '.join('?' * len(exts))})")
        params.extend(exts)
    if file_filter.date_from is not None:
        clauses.append("mtime_ns >= ?")
        params.append(_day_start_ns(file_filter.date_from, tz))
    if file_filter.date_to is not None and file_filter.date_to < date.max:
        clauses.append("mtime_ns < ?")  # before the next day starts: the whole last day counts
        params.append(_day_start_ns(file_filter.date_to + timedelta(days=1), tz))
    if file_filter.folder is not None:
        clauses.append("path >= ? AND path < ?")
        params.extend(inside(file_filter.folder))
    if file_filter.within is not None:
        ranges = " OR ".join(["(path >= ? AND path < ?)"] * len(file_filter.within))
        clauses.append(f"({ranges or 'FALSE'})")
        for folder in file_filter.within:
            params.extend(inside(folder))
    return " AND ".join(clauses), params


def _day_start_ns(day: date, tz: tzinfo | None) -> int:
    """Midnight at the start of ``day`` in ``tz`` (local time when ``None``), in nanoseconds since
    1970 (the unit of ``files.mtime_ns``)."""
    start = datetime.combine(day, time.min, tzinfo=tz)
    try:
        seconds = start.timestamp()  # a naive time is read as local time, summer time included
    except OSError, OverflowError, ValueError:
        # Windows can't place local times before 1970; a few hours off there changes nothing.
        seconds = start.replace(tzinfo=UTC).timestamp()
    return int(seconds) * NS_PER_SECOND
