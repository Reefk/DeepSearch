"""Semantic search: the files whose meaning is closest to a query.

1. The query becomes a vector, written with the model's query prompt (``query: ...`` for e5).
2. The vector index returns the closest chunks (exact search by default, ADR-003).
3. Chunks become files with the shared rule of :mod:`deepsearch.search.results`: a file scores as
   its best chunk, copies are one result, only ``indexed`` files count, and ties are ordered so the
   same query always gives the same results.

Search never mixes models: if the index was made with another model than the configured one, it
refuses to run (the files must be embedded again).
"""

import logging
import sqlite3

from deepsearch.core.config import Settings
from deepsearch.models.embedder import Embedder
from deepsearch.search.results import FileHit, best_chunk_per_file
from deepsearch.store import catalog
from deepsearch.store.catalog import FileStatus, IndexModel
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

    def __init__(self, conn: sqlite3.Connection, index: VectorIndex, embedder: Embedder) -> None:
        self._conn = conn
        self._index = index
        self._embedder = embedder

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
        path = settings.storage.vectors_path
        try:
            index = load_index(path, dims=embedder.dims, settings=settings.vector_index)
        except VectorIndexError as exc:
            if catalog.status_counts(conn)[FileStatus.INDEXED]:
                raise SearchError(f"{exc}. Run `deepsearch index` to build it again.") from exc
            index = new_index(embedder.dims, settings.vector_index)  # nothing indexed yet
        return cls(conn, index, embedder)

    @property
    def vector_index_kind(self) -> str:
        """Which kind of vector index is open: ``exact`` or ``hnsw`` (reports name it)."""
        return "exact" if isinstance(self._index, ExactIndex) else "hnsw"

    def search(self, query: str, top: int = 10) -> list[FileHit]:
        """The ``top`` files closest to ``query``, best first. A blank query finds nothing."""
        if top < 1:
            raise ValueError(f"top must be at least 1, got {top}")
        total = len(self._index)
        if not query.strip() or total == 0:
            return []
        vector = self._embedder.embed_queries([query])[0]
        wanted = min(total, top * _CHUNKS_PER_FILE)
        while True:
            neighbours = self._index.search(vector, wanted)
            files = best_chunk_per_file(self._conn, ((n.chunk_id, n.score) for n in neighbours))
            # The closest chunks, grouped by file, already rank the files exactly: a file not among
            # them has no chunk closer than the last one fetched.
            if len(files) >= top or wanted >= total:
                log.debug("Search: %d files from the %d closest chunks", len(files), wanted)
                return files[:top]
            wanted = min(total, wanted * 4)


def _describe(model: IndexModel) -> str:
    return (
        f"{model.name} (version {model.revision[:7]}, vectors of size {model.dims}, "
        f"run by {model.engine})"
    )
