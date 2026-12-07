"""The vector index: finds the chunks whose vectors are closest to a query's vector.

Comparing a query with every chunk is exact but grows with the disk: hundreds of thousands of
chunks per gigabyte of text. An **HNSW** graph (Hierarchical Navigable Small World) links every
vector to a few close neighbours, so a search walks the graph towards the query and looks at a few
thousand vectors instead of all of them. It is approximate: a unit test checks that it finds at
least 99% of what the exact search finds (ADR-003).

The library is usearch. The rules (ADR-003):

* **Keys are chunk ids** (``chunks.id`` in SQLite). Ids are never reused, so a vector left behind
  by a crash can never point at another chunk; the pipeline drops ids the database doesn't know.
* **float16 storage**: half the size of float32; scores change by less than 0.001.
* **Vectors are added on one thread**: parallel adds can leave a vector that no search finds
  (``_ADD_THREADS``).
* **The vectors live only here** (owner's decision D1, to keep the index small): there is no
  second copy in SQLite. ``vectors()`` reads them back, which is how ``rebuilt()`` makes a fresh,
  compact graph without the embedding model.
* **Saving is atomic**: the index goes to a temporary file that then replaces the old one, so a
  crash leaves the old file or the new one, never half of one. On Windows the rename waits while
  a search is reading the old file (``_replace``).
* **Python reads and writes the file**: usearch's own file functions can't open a path with
  non-English letters on Windows (the project folder has Hebrew letters; "café" fails too), so the
  index is turned into bytes in memory. The cost: while saving or loading, memory holds a second
  copy as big as the file.
"""

import logging
import os
import time
from collections.abc import Sequence
from pathlib import Path
from typing import NamedTuple, Protocol

import numpy as np
import numpy.typing as npt
from usearch.compiled import MetricKind, ScalarKind
from usearch.index import Index

from deepsearch.core.config import VectorIndexSettings
from deepsearch.models.embedder import Vectors

log = logging.getLogger(__name__)

_BATCH = 10_000
"""Vectors copied at a time by ``rebuilt()``, so memory stays small on a big index."""
_ADD_THREADS = 1
"""usearch adds vectors on all CPU cores by default, but parallel adds can leave a vector that no
search ever reaches (usearch issue #735; the fix, pull request #772, isn't released as of 2.26.6).
Measured on 20,000 text-like vectors: 81 lost added at once, 4 lost added per file, 0 on one
thread. One thread takes ~2 ms per vector, about 2% of the time it takes to embed a chunk."""
_REPLACE_TRIES = 60
_REPLACE_WAIT = 0.5
"""Seconds between tries to replace the index file while it's in use (30 s in all, see _replace)."""


class VectorIndexError(Exception):
    """The vector index file is missing, damaged, or was made for other vectors."""


class Neighbour(NamedTuple):
    chunk_id: int
    score: float
    """Inner product of the two vectors: their cosine similarity, since both have length 1."""


class VectorIndex(Protocol):
    """What the pipeline and search need from a vector index."""

    @property
    def dims(self) -> int: ...

    def __len__(self) -> int: ...

    def __contains__(self, chunk_id: object) -> bool: ...

    @property
    def unused_slots(self) -> int:
        """Space left by removed vectors: it is reused by later adds, and ``rebuilt()`` drops it."""
        ...

    def chunk_ids(self) -> list[int]: ...

    def add(self, chunk_ids: Sequence[int], vectors: Vectors) -> None:
        """Store one vector (length 1) per chunk id. A chunk that has a vector gets the new one."""
        ...

    def remove(self, chunk_ids: Sequence[int]) -> int:
        """Remove these chunks' vectors; ids that aren't here are ignored. Returns how many."""
        ...

    def vectors(self, chunk_ids: Sequence[int]) -> Vectors:
        """The stored vectors of these chunks, as float32 (stored as float16)."""
        ...

    def search(self, query: npt.NDArray[np.float32], k: int) -> list[Neighbour]:
        """The ``k`` chunks closest to ``query``, best first."""
        ...

    def rebuilt(self) -> "VectorIndex":
        """A new index with the same vectors and a freshly built graph."""
        ...

    def save(self, path: Path) -> None:
        """Write the index to ``path`` atomically."""
        ...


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
        keys = _keys(chunk_ids)
        rows = np.asarray(vectors, dtype=np.float32)
        if rows.ndim != 2 or rows.shape[1] != self._dims:
            raise ValueError(f"vectors must have shape (n, {self._dims}), got {rows.shape}")
        if len(rows) != len(keys):
            raise ValueError(f"{len(keys)} chunk ids for {len(rows)} vectors")
        if len(np.unique(keys)) != len(keys):
            raise ValueError("the same chunk id appears twice")
        if not np.isfinite(rows).all():
            raise ValueError("vectors contain NaN or infinity")
        if not np.allclose(np.linalg.norm(rows, axis=1), 1, atol=1e-3):
            # Inner product ranks long vectors first: only length-1 vectors give cosine order.
            raise ValueError("vectors must have length 1 (normalized)")
        if len(keys) == 0:
            return
        # After a crash, a file is embedded again while the saved index may hold its vectors.
        self._remove(keys)
        self._index.add(keys, rows, threads=_ADD_THREADS)

    def remove(self, chunk_ids: Sequence[int]) -> int:
        return self._remove(_keys(chunk_ids))

    def vectors(self, chunk_ids: Sequence[int]) -> Vectors:
        return self._read(_keys(chunk_ids))

    def search(self, query: npt.NDArray[np.float32], k: int) -> list[Neighbour]:
        vector = np.asarray(query, dtype=np.float32)
        if vector.shape != (self._dims,):
            raise ValueError(f"the query must have shape ({self._dims},), got {vector.shape}")
        if k < 1:
            raise ValueError(f"k must be at least 1, got {k}")
        if len(self._index) == 0:
            return []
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
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + ".tmp")
        try:
            with temporary.open("wb") as file:
                file.write(data)
                file.flush()
                os.fsync(file.fileno())  # on the disk before the rename, not only in a cache
            _replace(temporary, path)
            _sync_folder(path.parent)
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise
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


def _keys(chunk_ids: Sequence[int]) -> npt.NDArray[np.uint64]:
    ids = np.asarray(chunk_ids, dtype=np.int64)  # signed first: -1 must not become 2**64 - 1
    if ids.ndim != 1:
        raise ValueError("chunk ids must be a flat list")
    if (ids < 0).any():
        raise ValueError("chunk ids can't be negative")
    return ids.astype(np.uint64)


def _replace(temporary: Path, path: Path) -> None:
    """Rename ``temporary`` over ``path``. On Windows the rename is refused while another program
    has ``path`` open, e.g. a search loading the index (about a second per GB of index), so it is
    tried again for up to ``_REPLACE_TRIES`` x ``_REPLACE_WAIT`` seconds."""
    for attempt in range(1, _REPLACE_TRIES):
        try:
            temporary.replace(path)
            return
        except PermissionError:
            log.debug("The vector index file is in use; trying again (%d)", attempt)
            time.sleep(_REPLACE_WAIT)
    temporary.replace(path)  # the last try: if the file is still in use, the error goes up


def _sync_folder(folder: Path) -> None:
    """Make the rename itself survive a power cut. Linux needs the folder synced; Windows can't
    open a folder this way, and NTFS records the rename in its own journal."""
    if os.name == "nt":
        return
    descriptor = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
