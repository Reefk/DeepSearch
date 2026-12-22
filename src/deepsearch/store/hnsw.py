"""The HNSW vector index, built with usearch (ADR-003).

Comparing a query with every chunk is exact but grows with the disk: hundreds of thousands of
chunks per gigabyte of text. An **HNSW** graph (Hierarchical Navigable Small World) links every
vector to a few close neighbours, so a search walks the graph towards the query and looks at a few
thousand vectors instead of all of them. It is approximate: a unit test checks that it finds at
least 99% of what the exact search finds.

The rules all indexes share are in ``store/vectors.py``. Specific to this one:

* **Always float16**, whatever ``vector_index.precision`` says. usearch's int8 rounds every
  vector with one fixed scale (not one per vector, as the exact index does); on real arctic vectors
  at 512 numbers that alone kept only 96.4% of the true top 10 chunks, below the >= 0.99 recall
  rule for HNSW (ADR-011 amendment), before the graph's own approximation (2026-12-10).
* **Vectors are added on one thread**: parallel adds can leave a vector that no search finds
  (``_ADD_THREADS``).
* **The file is written by Python**: usearch's own file functions can't open a path with
  non-English letters on Windows, so the index is turned into bytes in memory. The cost: while
  saving or loading, memory holds a second copy as big as the file.

Importing this module imports usearch, so only ``store/vectors.py`` imports it, and only when
usearch can be loaded (``usearch_problem``).
"""

import logging
from collections.abc import Sequence
from pathlib import Path

import numpy as np
import numpy.typing as npt
from usearch.compiled import MetricKind, ScalarKind
from usearch.index import Index

from deepsearch.core.config import VectorIndexSettings
from deepsearch.models.embedder import Vectors
from deepsearch.store.vectors import (
    Neighbour,
    Precision,
    VectorIndexError,
    best_of,
    checked_query,
    checked_rows,
    keys_of,
    write_atomically,
)

log = logging.getLogger(__name__)

_BATCH = 10_000
"""Vectors copied at a time by ``rebuilt()``, so memory stays small on a big index."""
_ADD_THREADS = 1
"""usearch adds vectors on all CPU cores by default, but parallel adds can leave a vector that no
search ever reaches (usearch issue #735; the fix, pull request #772, isn't released as of 2.26.6).
Measured on 20,000 text-like vectors: 81 lost added at once, 4 lost added per file, 0 on one
thread. One thread takes ~2 ms per vector, about 2% of the time it takes to embed a chunk."""


class HnswIndex:
    """A ``VectorIndex`` backed by a usearch HNSW graph. Open a saved one with ``load()``."""

    def __init__(self, dims: int, settings: VectorIndexSettings | None = None) -> None:
        if dims < 1:
            raise ValueError(f"dims must be at least 1, got {dims}")
        self._dims = dims
        self._settings = VectorIndexSettings() if settings is None else settings
        self._index = Index(
            ndim=dims,
            metric=MetricKind.IP,  # inner product: cosine similarity for vectors of length 1
            dtype=ScalarKind.F16,
            connectivity=self._settings.connectivity,
            expansion_add=self._settings.expansion_add,
            expansion_search=self._settings.expansion_search,
        )

    @classmethod
    def load(
        cls, path: Path, *, dims: int, settings: VectorIndexSettings | None = None
    ) -> "HnswIndex":
        """Open an index saved by ``save()``. ``dims`` is the size the current model makes."""
        try:
            data = path.read_bytes()
        except FileNotFoundError as exc:
            raise VectorIndexError(f"There is no vector index at {path}") from exc
        try:
            # usearch's hints leave os.PathLike's parameter open, so strict mode calls them unknown.
            index = Index.restore(data)  # pyright: ignore[reportUnknownMemberType]
        except (RuntimeError, ValueError) as exc:  # what usearch raises for a broken file
            raise VectorIndexError(f"The vector index at {path} is damaged: {exc}") from exc
        if index is None:  # pragma: no cover - only when there's no file, read above already
            raise VectorIndexError(f"The vector index at {path} is damaged: no index header")
        if index.metric_kind != MetricKind.IP or index.dtype != ScalarKind.F16:
            raise VectorIndexError(f"The vector index at {path} was not made by DeepSearch")
        if index.ndim != dims:
            raise VectorIndexError(
                f"The vector index at {path} holds vectors of size {index.ndim}, "
                f"but the model makes {dims}: the files must be embedded again"
            )
        loaded = cls(dims, settings)
        # The search setting is not saved in the file; the build settings of the file are kept.
        index.expansion_search = loaded._settings.expansion_search
        index.expansion_add = loaded._settings.expansion_add
        loaded._index = index
        return loaded

    @property
    def dims(self) -> int:
        return self._dims

    @property
    def precision(self) -> Precision:
        return "float16"  # see the module docstring

    def __len__(self) -> int:
        return len(self._index)

    def __contains__(self, chunk_id: object) -> bool:
        if not isinstance(chunk_id, int) or chunk_id < 0:
            return False
        return bool(self._index.contains(chunk_id))

    @property
    def unused_slots(self) -> int:
        return self._index.stats.nodes - len(self._index)

    def chunk_ids(self) -> list[int]:
        return np.asarray(self._index.keys, dtype=np.int64).tolist()

    def add(self, chunk_ids: Sequence[int], vectors: Vectors) -> None:
        keys = keys_of(chunk_ids)
        self._put(keys, checked_rows(keys, vectors, self._dims))

    def restore(self, chunk_ids: Sequence[int], vectors: Vectors) -> None:
        keys = keys_of(chunk_ids)
        self._put(keys, checked_rows(keys, vectors, self._dims, normalized=False))

    def _put(self, keys: npt.NDArray[np.uint64], rows: Vectors) -> None:
        if len(keys) == 0:
            return
        # After a crash, a file is embedded again while the saved index may hold its vectors.
        self._remove(keys)
        self._index.add(keys, rows, threads=_ADD_THREADS)

    def remove(self, chunk_ids: Sequence[int]) -> int:
        return self._remove(keys_of(chunk_ids))

    def vectors(self, chunk_ids: Sequence[int]) -> Vectors:
        return self._read(keys_of(chunk_ids))

    def search(
        self, query: npt.NDArray[np.float32], k: int, *, among: Sequence[int] | None = None
    ) -> list[Neighbour]:
        vector = checked_query(query, k, self._dims)
        if len(self._index) == 0:
            return []
        if among is not None:
            # The graph can't skip chunks from Python, and asking it for more until enough pass
            # can miss some: compare the query with each of them instead.
            keys = keys_of(among)
            if len(keys):
                keys = keys[np.asarray(self._index.contains(keys), dtype=bool)]
            return best_of(keys.astype(np.int64), self._read(keys) @ vector, k)
        matches = self._index.search(vector, k)
        # usearch reports a distance, 1 - inner product, smallest first.
        return [
            Neighbour(int(key), 1.0 - float(distance))
            for key, distance in zip(matches.keys, matches.distances, strict=True)
        ]

    def rebuilt(self) -> "HnswIndex":
        """A fresh graph over the same vectors, read back from this index: the unused slots are
        dropped, so the file shrinks, and searches are as accurate as on a new index."""
        fresh = HnswIndex(self._dims, self._settings)
        keys = np.asarray(self._index.keys, dtype=np.uint64)
        for start in range(0, len(keys), _BATCH):
            batch = keys[start : start + _BATCH]
            # Already checked when first added.
            fresh._index.add(batch, self._read(batch), threads=_ADD_THREADS)
        return fresh

    def save(self, path: Path) -> None:
        data = self._index.save()  # pyright: ignore[reportUnknownMemberType] (see load())
        if data is None:  # pragma: no cover - bytes in memory (module docstring), never None
            raise VectorIndexError("usearch returned nothing to save")
        write_atomically(path, [data])
        log.info("Saved the vector index: %d vectors, %.1f MB", len(self), len(data) / 1e6)

    def _remove(self, keys: npt.NDArray[np.uint64]) -> int:
        present = keys[np.asarray(self._index.contains(keys), dtype=bool)] if len(keys) else keys
        if len(present):
            self._index.remove(present)
        return len(present)

    def _read(self, keys: npt.NDArray[np.uint64]) -> Vectors:
        if len(keys) == 0:
            return np.zeros((0, self._dims), dtype=np.float32)
        rows = self._index.get(keys, dtype=ScalarKind.F32)
        if not isinstance(rows, tuple):  # pragma: no cover - usearch returns a tuple for arrays
            rows = (rows,)
        missing = [int(key) for key, row in zip(keys, rows, strict=True) if row is None]
        if missing:
            raise VectorIndexError(f"Not in the vector index: chunk ids {missing[:5]}")
        return np.stack([row for row in rows if row is not None]).astype(np.float32)
