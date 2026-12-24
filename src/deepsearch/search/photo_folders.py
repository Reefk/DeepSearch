"""Which words of a photo search name a folder (v0.11.2).

"שוויץ שלג" (Switzerland, snow) typed over a folder "שוויץ" means: in that folder, the photos that
show snow. Neither part can answer alone. By name, every photo of the folder matches the same, so
their order says nothing; and the image model, given both words, finds "Switzerland" in all of
them (measured on a folder of 161 photos: one with snow came 123rd for both words, and 29th for
"snow" alone, after others that nearly all show snow).

:func:`split` separates the two: the photos of the folder, and the words left, which
:meth:`deepsearch.search.photos.PhotoSearch.find_in_folder` compares with what those photos show.
"""

import os
import sqlite3
from collections import Counter
from dataclasses import dataclass
from pathlib import PurePath

from deepsearch.store.filters import Scope
from deepsearch.store.name_index import NAME_PREFIXES
from deepsearch.text.names import NAME_INDEX_FOLDERS, clean_name
from deepsearch.text.normalize import get_normalizer

GLUE = frozenset(
    [
        "a",
        "an",
        "and",
        "at",
        "by",
        "from",
        "in",
        "near",
        "of",
        "on",
        "the",
        "to",
        "with",
        "את",
        "עם",
        "של",
        "על",
        "ליד",
    ]
)
"""Words that only joined the two parts ("snow in Switzerland"): dropped from the ends."""


@dataclass(frozen=True)
class FolderQuery:
    """A query of two parts."""

    rest: str
    """The words that don't name the folder: what the photos should show."""
    photos: Scope
    """The photos in the folder, or in several folders that match as well."""
    paths: frozenset[str]
    """Where those photos are."""


def split(conn: sqlite3.Connection, query: str, scope: Scope | None = None) -> FolderQuery | None:
    """The folder and the rest of ``query``; None when no word names a folder with photos (one of
    the closest :data:`NAME_INDEX_FOLDERS`), or every word does. Whole words only, without typos: a
    wrong folder would hide the photos of all others. A Hebrew word also matches without its
    prefix ("בשוויץ"). When folders match different words, the most words win, then the most
    photos."""
    words = query.split()
    if len(words) < 2:
        return None
    normalizer = get_normalizer(None, NAME_PREFIXES)
    forms = [{form for group in normalizer.term_groups(word) for form in group} for word in words]
    matched: dict[str, frozenset[int]] = {}
    """By folder, as text: a path object for each of 18,000 photos took most of a photo search."""
    photos: dict[frozenset[int], list[tuple[int, int, str]]] = {}
    count: Counter[frozenset[int]] = Counter()
    rows = conn.execute(
        "SELECT id, path, content_id FROM files WHERE category = 'image' AND content_id IS NOT NULL"
    )
    for file_id, path, content_id in rows:
        if scope is not None and file_id not in scope.files:
            continue
        key = path.rpartition(os.sep)[0]
        named = matched.get(key)
        if named is None:
            folder = PurePath(path).parent
            inside = folder.parts[1:] if folder.anchor else folder.parts
            text = " ".join(clean_name(part) for part in inside[-NAME_INDEX_FOLDERS:])
            terms = set(normalizer.terms(text))
            named = frozenset(i for i, word in enumerate(forms) if not terms.isdisjoint(word))
            matched[key] = named
        if named:
            photos.setdefault(named, []).append((int(file_id), int(content_id), str(path)))
            count[named] += 1
    if not photos:
        return None
    best = max(photos, key=lambda named: (len(named), count[named], sorted(named)))
    rest = [word for i, word in enumerate(words) if i not in best]
    while rest and rest[0].lower() in GLUE:
        rest.pop(0)
    while rest and rest[-1].lower() in GLUE:
        rest.pop()
    if not any(char.isalpha() for word in rest for char in word):  # nothing a photo can show
        return None
    return FolderQuery(
        " ".join(rest),
        Scope(
            files=frozenset(file_id for file_id, _, _ in photos[best]),
            contents=frozenset(content_id for _, content_id, _ in photos[best]),
        ),
        frozenset(path for _, _, path in photos[best]),
    )
