"""Semantic search: the files whose meaning is closest to a query.

1. The query becomes a vector, written with the model's query prompt (``query: ...`` for e5).
2. The vector index returns the closest chunks (HNSW, ADR-003).
3. Chunks are grouped by file. A file scores as its **best** chunk, and the result points at that
   chunk: its page, paragraph or lines. Copies of a file (the same bytes) share their chunks
   (ADR-016), so they are one result: the first path, with the others in ``also_at``.
4. Equal scores are ordered by path (files) and by chunk id (chunks of one file), so the same
   query gives the same results every run, whatever order the index returns ties in. Evaluation
   numbers depend on it (Phase 2).

Why the best chunk and not the sum or the average: summing favours long files (more chunks, more
points), and averaging punishes a long file whose answer is on one page. The best passage decides.

Only files marked ``indexed`` are returned. Chunks of a file whose vectors aren't saved yet, or left
over from a crash, are skipped. Search never mixes models: if the index was made with another model
than the configured one, it refuses to run (the files must be embedded again).
"""

import logging
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass

from deepsearch.core.config import Settings
from deepsearch.models.embedder import Embedder
from deepsearch.store import catalog
from deepsearch.store.catalog import FileStatus, IndexModel
from deepsearch.store.exact import ExactIndex
from deepsearch.store.vectors import (
    Neighbour,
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


@dataclass(frozen=True, slots=True)
class FileHit:
    """One file in the results, with its best chunk."""

    path: str
    score: float
    """Cosine similarity between the query and the best chunk (higher is closer)."""
    chunk_id: int
    locator_kind: str
    """What the locator counts: "page", "paragraph" or "line"."""
    locator_start: int
    locator_end: int
    text: str
    """The best chunk's text, for a snippet."""
    also_at: tuple[str, ...] = ()
    """Other files with the same content (copies, ADR-016), by path."""

    @property
    def paths(self) -> tuple[str, ...]:
        """Every location of the result: ``path`` first, then the copies."""
        return (self.path, *self.also_at)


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
            files = self._best_chunk_per_file(self._index.search(vector, wanted))
            # The closest chunks, grouped by file, already rank the files exactly: a file not among
            # them has no chunk closer than the last one fetched.
            if len(files) >= top or wanted >= total:
                log.debug("Search: %d files from the %d closest chunks", len(files), wanted)
                return files[:top]
            wanted = min(total, wanted * 4)

    def _best_chunk_per_file(self, neighbours: Sequence[Neighbour]) -> list[FileHit]:
        # Between equal scores, the first chunk of a file stands for it: the earliest passage.
        ranked = sorted(neighbours, key=lambda neighbour: (-neighbour.score, neighbour.chunk_id))
        rows = catalog.indexed_chunk_rows(self._conn, [n.chunk_id for n in ranked])
        best: dict[int, FileHit] = {}  # by content id, in the order first seen: best first
        for neighbour in ranked:
            row = rows.get(neighbour.chunk_id)
            if row is None or row.content_id in best:
                continue
            best[row.content_id] = FileHit(
                path=row.paths[0],
                score=neighbour.score,
                chunk_id=row.id,
                locator_kind=row.locator_kind,
                locator_start=row.locator_start,
                locator_end=row.locator_end,
                text=row.text,
                also_at=row.paths[1:],
            )
        return sorted(best.values(), key=lambda hit: (-hit.score, hit.path))


def _describe(model: IndexModel) -> str:
    return (
        f"{model.name} (version {model.revision[:7]}, vectors of size {model.dims}, "
        f"run by {model.engine})"
    )
