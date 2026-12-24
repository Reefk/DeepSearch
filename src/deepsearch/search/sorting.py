"""Results in another order than best match: newest, largest or by name.

Every search gives every file *some* score, so sorting all of them by date would put a new file
about something else above everything. So sorting happens in two steps:

1. **Which files:** of the :data:`SORT_POOL` best matches, those that are *good* matches
   (:func:`good_matches`): meaning search is sure of them, every word of the query is in their
   name or in one passage, or they are photos that show it or hold its words. When none is good,
   the few best matches, as without sorting.
2. **The order:** by what the index knows of each file, its last change, its size or its name.

This runs before the list is cut to what the page shows, so the newest good match is there even when
it isn't among the best ten.
"""

import sqlite3
from collections.abc import Collection, Sequence
from pathlib import PurePath
from typing import Literal

from deepsearch.search.hybrid import MEANING, NAME, PHOTO, PHOTO_TEXT, WORDS, Ranked
from deepsearch.search.results import FileHit
from deepsearch.search.trust import ALL_WORDS
from deepsearch.store import catalog, keywords
from deepsearch.store.filters import Scope

SortOrder = Literal["best", "newest", "largest", "name"]

SORT_POOL = 50
"""How many of the best matches are looked at."""
WORD_PASSAGES = 1000
"""How many passages with every word of the query are looked at: a file can hold several."""


def good_matches(
    conn: sqlite3.Connection,
    found: Ranked,
    query: str,
    sure: float | None,
    scope: Scope | None = None,
) -> list[FileHit]:
    """The hits of ``found`` that are about ``query`` (see the module docstring), best first.
    ``sure``: the meaning score of a good match; None when it was never measured for the model, and
    then meaning alone doesn't make a match good."""
    good = {hit.path for hit in found.lists.get(NAME, ()) if hit.score >= ALL_WORDS}
    if sure is not None:
        good |= {hit.path for hit in found.lists.get(MEANING, ()) if hit.score >= sure}
    for source in (PHOTO, PHOTO_TEXT):
        good |= {hit.path for hit in found.lists.get(source, ())}
    if WORDS in found.lists:
        passages = keywords.match(conn, query, limit=WORD_PASSAGES, scope=scope, every_word=True)
        good |= catalog.paths_with_chunks(conn, [passage.chunk_id for passage in passages])
    return [hit for hit in found.hits if not good.isdisjoint(hit.paths)]


def in_order(
    conn: sqlite3.Connection,
    hits: Sequence[FileHit],
    order: SortOrder,
    *,
    first: Collection[str] = (),
) -> list[FileHit]:
    """``hits`` sorted by ``order``; the same files always come in the same order. Files with an
    extension in ``first`` (the type the query asked for) stay before the others."""
    if order == "best":
        return list(hits)
    facts = catalog.sizes_and_dates(conn, [hit.path for hit in hits])

    def key(hit: FileHit) -> tuple[bool, int, str, str]:
        name = PurePath(hit.path).name.casefold()
        fact = facts.get(hit.path)
        number = 0
        if fact is not None and order != "name":
            number = -(fact.modified_ns if order == "newest" else fact.size)
        other_type = bool(first) and PurePath(hit.path).suffix.lower().lstrip(".") not in first
        return other_type, number, name, hit.path

    return sorted(hits, key=key)
