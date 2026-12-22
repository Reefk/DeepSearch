"""Marks of files being read, to notice a file that kills the indexer.

A run marks a file before it reads it and removes the mark after. A process that dies in between (a
crash inside a library, out of memory) leaves the mark behind, so the next run knows which file it
was. Kept in ``meta``: the key is the file's path, the value how many runs started reading it and
the version of the file (its size and time), so a changed file starts from zero.
"""

import sqlite3

from deepsearch.store.db import delete_meta, get_meta, set_meta

PREFIX = "reading:"


def deaths(conn: sqlite3.Connection, path: str, version: str) -> int:
    """How many runs died while reading this version of the file."""
    mark = get_meta(conn, PREFIX + path)
    if mark is None:
        return 0
    started, _, marked = mark.partition(" ")
    return int(started) if marked == version else 0


def start(conn: sqlite3.Connection, path: str, version: str) -> None:
    set_meta(conn, PREFIX + path, f"{deaths(conn, path, version) + 1} {version}")


def finish(conn: sqlite3.Connection, path: str) -> None:
    delete_meta(conn, PREFIX + path)


def forget_all(conn: sqlite3.Connection) -> None:
    """The app ended the worker itself: that says nothing about the file it was reading."""
    conn.execute("DELETE FROM meta WHERE substr(key, 1, ?) = ?", (len(PREFIX), PREFIX))
