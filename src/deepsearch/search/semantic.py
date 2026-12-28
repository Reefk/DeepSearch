"""Semantic search: the files whose meaning is closest to a query.

1. The query becomes a vector, written with the model's query prompt (``query: ...`` for e5).
2. The vector index returns the closest chunks (exact search by default, ADR-003).
3. Chunks become files with the shared rule of :mod:`deepsearch.search.results`: a file scores as
   its best chunk, copies are one result, only ``indexed`` files count, and ties are ordered so the
   same query always gives the same results.

Search never mixes models. If the index was made with another model than the configured one,
:meth:`SemanticSearch.open` refuses to run (the files must be embedded again), unless it is asked
to wait (``strict=False``, the app's service): then meaning search finds nothing until the indexer
has saved vectors of the configured model, and from then on it covers the files embedded so far,
as on a first install (ADR-023 step 9). The stored model is checked before every search, so vectors
of another model are never searched, even when another process changes the model mid-way.

The index is loaded once, with its changes file (``store/delta.py``). Before each search, a
quick look at the files tells whether the indexer saved more since: then only the new changes are
read, or, after a merge rewrote the whole index, the whole index is loaded again.
"""

import logging
import sqlite3
import threading
from collections.abc import Sequence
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
from deepsearch.store.filters import Scope, chunks_in, photo_text_chunks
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
        follow: _Files | None = None,
    ) -> None:
        """``follow``: the saved files the index was loaded from, to keep up with (``open``)."""
        self._conn = conn
        self._index = index
        self._embedder = embedder
        self._follow = follow
        self._last: tuple[str, npt.NDArray[np.float32]] | None = None
        self._lock = threading.Lock()  # searches run on several threads; catching up changes

    @classmethod
    def open(
        cls,
        conn: sqlite3.Connection,
        embedder: Embedder,
        settings: Settings,
        *,
        strict: bool = True,
    ) -> SemanticSearch:
        """Check that the index was made with ``embedder``'s model, and load it.

        ``strict=False``: an index made with another model, or a vector file that is missing or
        can't be read, isn't an error: meaning search finds nothing until the indexer has saved
        vectors of this model (:attr:`waiting_for_model`), and keyword search goes on as usual.
        """
        current = model_of(embedder, settings)
        stored = catalog.index_model(conn)
        if stored is not None and stored != current:
            if strict:
                raise SearchError(
                    f"The index was made with {_describe(stored)}, but the configured model is "
                    f"{_describe(current)}. Update the index in Settings to read the files again."
                )
            log.info("Meaning search waits for vectors of the configured model")
        files = _Files(conn, current, settings.storage.vectors_path, settings)
        try:
            index = files.load()
        except VectorIndexError as exc:
            if catalog.status_counts(conn)[FileStatus.INDEXED]:
                if strict:
                    raise SearchError(
                        f"{exc}. Update the index in Settings to build it again."
                    ) from exc
                log.warning("Searching without vectors until the indexer saves them: %s", exc)
            index = new_index(embedder.dims, settings.vector_index)  # nothing saved yet
        return cls(conn, index, embedder, follow=files)

    @property
    def waiting_for_model(self) -> bool:
        """The stored vectors were made with another model: meaning search finds nothing until
        the indexer has saved vectors of the configured one (``open(strict=False)``)."""
        return self._follow is not None and not self._follow.ready

    @property
    def vector_index_kind(self) -> str:
        """Which kind of vector index is open: ``exact`` or ``hnsw`` (reports name it)."""
        return "exact" if isinstance(self._index, ExactIndex) else "hnsw"

    def search(
        self, query: str, top: int = 10, *, scope: Scope | None = None, photo_text: bool = False
    ) -> list[FileHit]:
        """The ``top`` files closest to ``query``, best first. A blank query finds nothing. Text
        read in photos is searched on its own, with ``photo_text``
        (:mod:`deepsearch.search.photo_text`)."""
        if top < 1:
            raise ValueError(f"top must be at least 1, got {top}")
        if not query.strip() or self._size() == 0:
            return []  # without running the model
        if photo_text:
            among = photo_text_chunks(self._conn, scope)
        else:
            among = None if scope is None else chunks_in(self._conn, scope)
        if among is not None and not among:
            return []
        vector = self._vector_of(query)
        with self._lock:  # one at a time: catching up changes the index in place
            self._catch_up()
            total = len(self._index)
            if total == 0:
                return []
            if among is not None:
                total = min(total, len(among))
            return self._closest_files(self._index, vector, top, total, scope, among, photo_text)

    def _vector_of(self, query: str) -> npt.NDArray[np.float32]:
        """The query's vector, kept until another query comes: a search with filters looks for
        the same words up to three times (:mod:`deepsearch.search.filtered`)."""
        last = self._last
        if last is None or last[0] != query:
            last = (query, self._embedder.embed_queries([query])[0])
            self._last = last
        return last[1]

    def _size(self) -> int:
        """How many vectors the index holds, after catching up with the saved changes."""
        with self._lock:
            self._catch_up()
            return len(self._index)

    def _catch_up(self) -> None:
        if self._follow is not None:
            self._index = self._follow.caught_up(self._index)

    def _closest_files(
        self,
        index: VectorIndex,
        vector: npt.NDArray[np.float32],
        top: int,
        total: int,
        scope: Scope | None,
        among: Sequence[int] | None,
        photo_text: bool,
    ) -> list[FileHit]:
        wanted = min(total, top * _CHUNKS_PER_FILE)
        while True:
            neighbours = index.search(vector, wanted, among=among)
            files = best_chunk_per_file(
                self._conn,
                ((n.chunk_id, n.score) for n in neighbours),
                scope=scope,
                photo_text=photo_text,
            )
            # The closest chunks, grouped by file, already rank the files exactly: a file not among
            # them has no chunk closer than the last one fetched.
            if len(files) >= top or wanted >= total:
                log.debug("Search: %d files from the %d closest chunks", len(files), wanted)
                return files[:top]
            wanted = min(total, wanted * 4)


class _Files:
    """The saved index and its changes file, and how much of them the index in memory holds.

    Before anything is read, the model stored in the database must be ``model``: the indexer
    deletes the old vector files before it records a new model, so once the stored model matches,
    every vector on disk is of that model (``ingest/pipeline.py``).
    """

    def __init__(
        self, conn: sqlite3.Connection, model: IndexModel, path: Path, settings: Settings
    ) -> None:
        self._conn = conn
        self._model = model
        self._path = path
        self._dims = model.dims
        self._settings = settings.vector_index
        self._stamp: float | None = None
        self._seen = Replayed(0, 0)
        self.ready = True
        """The stored model is ``model`` (or nothing is indexed yet): the files can be read."""

    def _model_matches(self) -> bool:
        stored = catalog.index_model(self._conn)
        return stored is None or stored == self._model

    def load(self) -> VectorIndex:
        """The whole index, with its changes; an empty index while the stored vectors are of
        another model. A changes file that can't be read is left out (the next indexing run
        drops it and embeds its files again)."""
        self._stamp = None
        self._seen = Replayed(0, 0)
        self.ready = self._model_matches()
        if not self.ready:
            return new_index(self._dims, self._settings)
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
        changes file grew; the whole index again after a merge rewrote it. An empty index when
        the stored model changed (another process indexes with another model)."""
        if not self._model_matches():
            if self.ready:
                log.warning("The index's model changed: meaning search waits for its vectors")
                return self.load()  # an empty index
            return index  # still waiting: the empty index
        if not self.ready:
            # The new model's vectors: whatever the files hold now (nothing, until the first save).
            self.ready = True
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


def model_of(embedder: Embedder, settings: Settings) -> IndexModel:
    """The model the stored vectors must be made with, for ``embedder`` and the configured
    engine."""
    return IndexModel(
        embedder.spec.name, embedder.spec.revision, embedder.dims, settings.models.engine
    )


def _describe(model: IndexModel) -> str:
    return (
        f"{model.name} (version {model.revision[:7]}, vectors of size {model.dims}, "
        f"run by {model.engine})"
    )
