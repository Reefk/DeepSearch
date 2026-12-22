"""Photo search: photos found by what they show, merged into the one result list (Phase 10).

:class:`PhotoSearch` turns the query into a vector with the image model's text half and finds the
closest photo vectors (``ingest/photos.py`` made them). A Hebrew query is translated to English
first, because the image model reads English far better (ADR-008). Only photos at least
``images.min_similarity`` close count as found: below it the model is only guessing.

:func:`blend` adds that list to another search's (usually hybrid search) by rank: reciprocal rank
fusion, ``1 / (60 + rank)`` from each list, because the image model's similarities and the other
search's scores are on different scales (ROADMAP Phase 10). A file in both lists (a photo found by
its folder name *and* by what it shows) adds both. With no photo found, the other search's order
is kept as it was.

In the one result list of all types, fewer photos join (``factory.WithPhotos``, ADR-008 amendment
of 2026-12-21): the best photo for a question about documents scores higher the more photos there
are (median 0.085 among 58 photos, 0.110 among 3,600), so only photos from
``images.list_min_similarity`` up join, and when the documents clearly match, the first
``images.keep_documents`` stay first (``keep``). A search for photos only (the Images filter)
gets every photo found.
"""

import logging
import sqlite3
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
import numpy.typing as npt

from deepsearch.core.config import Settings
from deepsearch.ingest.photos import IMAGE_MODEL_KEY, index_settings
from deepsearch.models.image_model import ImageEmbedder
from deepsearch.models.registry import ModelError
from deepsearch.search.fusion import RRF_K
from deepsearch.search.hybrid import PHOTO
from deepsearch.search.photo_folders import split
from deepsearch.search.results import FileHit, best_chunk_per_file
from deepsearch.store.db import get_meta
from deepsearch.store.filters import Scope, chunks_in
from deepsearch.store.vectors import VectorIndex, VectorIndexError, image_index_path, load_index
from deepsearch.text.lang import detect

log = logging.getLogger(__name__)

RETRY_SECONDS = 600.0
"""After the image model couldn't be loaded, a search that isn't strict skips the photos this long
before it tries again: a try may start a download and hold up the search."""

KEPT_QUERIES = 4
"""Query vectors kept: one search may ask for the whole query and for part of it, twice each."""

Translate = Callable[[str], str | None]
"""Hebrew to English; None when the translator isn't ready (the query is used as it is)."""


@dataclass(frozen=True)
class PhotoHits:
    """What :meth:`PhotoSearch.find` found."""

    hits: list[FileHit]
    """The photos, best first."""
    searched_as: str | None = None
    """The English words the image model read, when the query was translated (shown to the
    user: a wrong translation explains odd photos); None when it read the query as typed."""


class PhotoSearch:
    """Searches the photo vector file. Cheap to make: the file loads at the first search, and
    again whenever the indexer saves a new one; the model loads at the first search of a
    non-empty file."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        settings: Settings,
        model: ImageEmbedder,
        translate: Translate | None = None,
        *,
        strict: bool = True,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """``strict=False`` (the app): when the image model can't be loaded or downloaded, no photo
        is found by what it shows, and the rest of the search goes on. Strict: ``ModelError``."""
        self._strict = strict
        self._clock = clock
        self._failed_at: float | None = None
        self._conn = conn
        self._model = model
        self._translate = translate if settings.images.translate_hebrew else None
        self._min = settings.images.min_similarity
        self._path = image_index_path(settings.storage.vectors_path)
        self._settings = index_settings(settings)
        self._index: VectorIndex | None = None
        self._stamp: tuple[int, int] | None = None
        self._read_before: dict[str, tuple[str, npt.NDArray[np.float32]]] = {}
        self._lock = threading.Lock()

    def search(self, query: str, top: int = 10, *, scope: Scope | None = None) -> list[FileHit]:
        """The photos closest to ``query``, best first, each at least ``min_similarity``."""
        return self.find(query, top, scope=scope).hits

    def find(self, query: str, top: int = 10, *, scope: Scope | None = None) -> PhotoHits:
        """:meth:`search`, and what the image model read when the query was translated."""
        if top < 1:
            raise ValueError(f"top must be at least 1, got {top}")
        if not query.strip():
            return PhotoHits([])
        index = self._current()
        if index is None or len(index) == 0:
            return PhotoHits([])  # without running the model (or the translator)
        among = None if scope is None else chunks_in(self._conn, scope)
        if among is not None and not among:
            return PhotoHits([])
        if self._failed_at is not None and self._clock() - self._failed_at < RETRY_SECONDS:
            return PhotoHits([])
        try:
            english, vector = self._read(query)
        except (ModelError, OSError) as exc:
            if self._strict:
                raise
            log.warning("Searching without photos, the image model isn't available: %s", exc)
            self._failed_at = self._clock()
            return PhotoHits([])
        self._failed_at = None
        neighbours = index.search(vector, min(len(index), top * 2), among=among)
        close = [(n.chunk_id, n.score) for n in neighbours if n.score >= self._min]
        found = best_chunk_per_file(self._conn, close, scope=scope)[:top]
        hits = [replace(hit, matched_by=(PHOTO,)) for hit in found]
        return PhotoHits(hits, english if english != query else None)

    def find_in_folder(
        self, query: str, top: int = 10, *, scope: Scope | None = None
    ) -> tuple[PhotoHits, frozenset[str]] | None:
        """For a query that names a photo folder and something to see ("שוויץ שלג"): that folder's
        photos by how well they show it, and the paths of all the folder's photos. None for any
        other query (:mod:`deepsearch.search.photo_folders`)."""
        index = self._current()
        if index is None or len(index) == 0:
            return None
        parts = split(self._conn, query, scope)
        if parts is None:
            return None
        return self.find(parts.rest, top, scope=parts.photos), parts.paths

    def _read(self, query: str) -> tuple[str, npt.NDArray[np.float32]]:
        """What the image model reads and its vector, kept for the last few queries (a search
        with filters asks up to three times). Not kept when a translation wasn't ready: the next
        search tries again."""
        known = self._read_before.get(query)
        if known is not None:
            return known
        english = self.english(query)
        vector = self._model.embed_texts([english])[0]
        waiting = self._translate is not None and english == query and detect(query) != "en"
        if not waiting:
            while len(self._read_before) >= KEPT_QUERIES:
                self._read_before.pop(next(iter(self._read_before)))  # the oldest
            self._read_before[query] = (english, vector)
        return english, vector

    def english(self, query: str) -> str:
        """What the image model reads: the query, translated when it isn't English."""
        if self._translate is None or detect(query) == "en":
            return query
        translated = self._translate(query)
        return translated or query

    def _current(self) -> VectorIndex | None:
        """The saved photo vectors, loaded again when the file changed; None when there are none
        of this model (nothing indexed yet, or another image model's)."""
        with self._lock:
            stamp = _stamp(self._path)
            if stamp is None or get_meta(self._conn, IMAGE_MODEL_KEY) != self._model.key:
                self._index, self._stamp = None, None
                return None
            if stamp != self._stamp:
                try:
                    self._index = load_index(
                        self._path, dims=self._model.dims, settings=self._settings
                    )
                    self._stamp = stamp
                except VectorIndexError as exc:
                    log.warning("Can't load the photo vectors: %s", exc)
            return self._index


def _stamp(path: Path) -> tuple[int, int] | None:
    try:
        stat = path.stat()
    except FileNotFoundError:
        return None
    return stat.st_mtime_ns, stat.st_size


def blend(
    base: Sequence[FileHit], photos: Sequence[FileHit], top: int, *, keep: int = 0
) -> list[FileHit]:
    """One list from the other search's and the photo search's, by reciprocal rank fusion.

    The other search's first ``keep`` files stay first, in its order. The rest follow by fused
    score, with the photos' ranks counted from ``keep + 1``, so the scores still go down the
    list (a kept file gets at least the score of the file after it)."""
    if not photos:
        return list(base[:top])
    scores: dict[str, float] = {}
    hits: dict[str, FileHit] = {}
    for rank, hit in enumerate(base, start=1):
        scores[hit.path] = 1 / (RRF_K + rank)
        hits[hit.path] = hit
    for rank, hit in enumerate(photos, start=1):
        scores[hit.path] = scores.get(hit.path, 0.0) + 1 / (RRF_K + keep + rank)
        known = hits.get(hit.path)
        if known is None:
            hits[hit.path] = hit
        elif PHOTO not in known.matched_by:
            hits[hit.path] = replace(known, matched_by=(*known.matched_by, PHOTO))
    kept = [hit.path for hit in base[:keep]]
    rest = sorted(set(scores) - set(kept), key=lambda path: (-scores[path], path))
    merged = [replace(hits[path], score=scores[path]) for path in (kept + rest)[:top]]
    for i in range(len(kept) - 1, -1, -1):  # the kept files, from the last one up
        if i + 1 < len(merged) and merged[i].score < merged[i + 1].score:
            merged[i] = replace(merged[i], score=merged[i + 1].score)
    return merged
