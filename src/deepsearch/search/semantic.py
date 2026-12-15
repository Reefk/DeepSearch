"""Semantic search: the files whose meaning is closest to a query.

1. The query becomes a vector, written with the model's query prompt (``query: ...`` for e5).
2. The vector index returns the closest chunks (exact search by default, ADR-003).
3. Chunks become files with the shared rule of :mod:`deepsearch.search.results`: a file scores as
   its best chunk, copies are one result, only ``indexed`` files count, and ties are ordered so the
   same query always gives the same results.

Search never mixes models: if the index was made with another model than the configured one, it
refuses to run (the files must be embedded again).

The index is loaded once, with its changes file (``store/delta.py``). Before each search, a
quick look at the files tells whether the indexer saved more since: then only the new changes are
read, or, after a merge rewrote the whole index, the whole index is loaded again.
"""

import logging
import sqlite3
import threading
from pathlib import Path

import numpy as np
import numpy.typing as npt

from deepsearch.core.config import Settings
from deepsearch.models.embedder import Embedder
from deepsearch.search.results import FileHit, best_chunk_per_file
from deepsearch.store import catalog, delta
from deepsearch.store.catalog import FileStatus, IndexModel
from deepsearch.store.delta import Replayed
from deepsearch.store.exact import ExactIndex
from deepsearch.store.vectors import (
    VectorIndex,
    VectorIndexError,
    load_index,
    new_index,
)

log = logging.getLogger(__name__)

_CHUNKS_PER_FILE = 5
"""A first guess at how many of the closest chunks come from the same file: ``top`` files start
with ``top`` x 5 chunks, and more are fetched only if they came from fewer files. The results don't
depend on it, only the speed."""


class SearchError(Exception):
    """Search can't run: the index was made with another model, or its file is missing."""


class SemanticSearch:
    """Open once with :meth:`open`, then search many times."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        index: VectorIndex,
        embedder: Embedder,
        *,
        follow: "_Files | None" = None,
    ) -> None:
        """``follow``: the saved files the index was loaded from, to keep up with (``open``)."""
        self._conn = conn
        self._index = index
        self._embedder = embedder
        self._follow = follow
        self._lock = threading.Lock()  # searches run on several threads; catching up changes

    @classmethod
    def open(
        cls, conn: sqlite3.Connection, embedder: Embedder, settings: Settings
    ) -> "SemanticSearch":
        """Check that the index was made with ``embedder``'s model, and load it."""
        current = IndexModel(
            embedder.spec.name, embedder.spec.revision, embedder.dims, settings.models.engine
        )
        stored = catalog.index_model(conn)
        if stored is not None and stored != current:
            raise SearchError(
                f"The index was made with {_describe(stored)}, but the configured model is "
                f"{_describe(current)}. Run `deepsearch index` to embed the files again."
            )
        files = _Files(settings.storage.vectors_path, embedder.dims, settings)
        try:
            index = files.load()
        except VectorIndexError as exc:
            if catalog.status_counts(conn)[FileStatus.INDEXED]:
                raise SearchError(f"{exc}. Run `deepsearch index` to build it again.") from exc
            index = new_index(embedder.dims, settings.vector_index)  # nothing indexed yet
        return cls(conn, index, embedder, follow=files)

    @property
    def vector_index_kind(self) -> str:
        """Which kind of vector index is open: ``exact`` or ``hnsw`` (reports name it)."""
        return "exact" if isinstance(self._index, ExactIndex) else "hnsw"

    def search(self, query: str, top: int = 10) -> list[FileHit]:
        """The ``top`` files closest to ``query``, best first. A blank query finds nothing."""
        if top < 1:
            raise ValueError(f"top must be at least 1, got {top}")
        if not query.strip() or self._size() == 0:
            return []  # without running the model
        vector = self._embedder.embed_queries([query])[0]
        with self._lock:  # one at a time: catching up changes the index in place
            self._catch_up()
            total = len(self._index)
            if total == 0:
                return []
            return self._closest_files(self._index, vector, top, total)

    def _size(self) -> int:
        """How many vectors the index holds, after catching up with the saved changes."""
        with self._lock:
            self._catch_up()
            return len(self._index)

    def _catch_up(self) -> None:
        if self._follow is not None:
            self._index = self._follow.caught_up(self._index)

    def _closest_files(
        self, index: VectorIndex, vector: npt.NDArray[np.float32], top: int, total: int
    ) -> list[FileHit]:
        wanted = min(total, top * _CHUNKS_PER_FILE)
        while True:
            neighbours = index.search(vector, wanted)
            files = best_chunk_per_file(self._conn, ((n.chunk_id, n.score) for n in neighbours))
            # The closest chunks, grouped by file, already rank the files exactly: a file not among
            # them has no chunk closer than the last one fetched.
            if len(files) >= top or wanted >= total:
                log.debug("Search: %d files from the %d closest chunks", len(files), wanted)
                return files[:top]
            wanted = min(total, wanted * 4)


class _Files:
    """The saved index and its changes file, and how much of them the index in memory holds."""

    def __init__(self, path: Path, dims: int, settings: Settings) -> None:
        self._path = path
        self._dims = dims
        self._settings = settings.vector_index
        self._stamp: float | None = None
        self._seen = Replayed(0, 0)

    def load(self) -> VectorIndex:
        """The whole index, with its changes. A changes file that can't be read is left out
        (the next indexing run drops it and embeds its files again)."""
        stamp = _modified(self._path)
        index = load_index(self._path, dims=self._dims, settings=self._settings)
        self._stamp = stamp
        try:
            self._seen = delta.replay(delta.delta_path(self._path), index)
        except VectorIndexError as exc:
            log.warning("Searching without the vector changes file: %s", exc)
            self._seen = Replayed(0, 0)
        return index

    def caught_up(self, index: VectorIndex) -> VectorIndex:
        """``index`` with the changes saved since it was loaded: only the new ones, when the
        changes file grew; the whole index again after a merge rewrote it."""
        modified = _modified(self._path)
        if modified is None:
            return index  # nothing saved yet (or the index was deleted: the service reopens)
        changes = delta.delta_path(self._path)
        size = _size(changes)
        if modified == self._stamp:
            if size == self._seen.size:
                return index  # nothing new: the usual case, two quick looks at the disk
            started = delta.created_at(changes)
            if started is None or self._seen.created in (None, started):
                try:
                    start = self._seen.end if self._seen.created is not None else 0
                    self._seen = delta.replay(changes, index, start)
                    return index
                except VectorIndexError as exc:
                    log.warning("Can't read the vector changes file: %s", exc)
                    self._seen = Replayed(0, size)  # tried again only if it changes
                    return index
        try:
            return self.load()
        except VectorIndexError as exc:
            log.warning("Can't load the vector index again, searching the one loaded: %s", exc)
            return index


def _modified(path: Path) -> float | None:
    try:
        return path.stat().st_mtime_ns / 1e9
    except FileNotFoundError:
        return None


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except FileNotFoundError:
        return 0


def _describe(model: IndexModel) -> str:
    return (
        f"{model.name} (version {model.revision[:7]}, vectors of size {model.dims}, "
        f"run by {model.engine})"
    )
