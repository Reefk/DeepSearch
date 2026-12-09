"""The exact vector index: compares the query with every stored vector (ADR-003, Phase 2).

No graph and no approximation: a search multiplies the query with every vector (one matrix
product, which numpy spreads over all CPU cores) and keeps the best ``k``. So it always returns the
true top results, there is nothing to build, and it needs only numpy. Its time grows with the
number of chunks; Phase 2 measures how far that is fast enough.

In memory the vectors are float32 (1,536 bytes per chunk at 384 numbers), because numpy multiplies
float16 slowly. They are rounded through float16 when added, so the scores are the same before and
after a save. On disk they are float16.

The file (all numbers little-endian):

=========  ======================  =============================================
Bytes      What                    Example
=========  ======================  =============================================
8          magic                   ``DSEXACT\\0`` (how ``load_index`` tells the kinds apart)
4          format version          1
4          numbers per vector      384
8          number of vectors       2
8 x n      chunk ids (int64)       17, 18
2 x d x n  vectors (float16)       one row of ``d`` numbers per chunk id, in the same order
=========  ======================  =============================================

So a chunk costs 8 + 2 x 384 = 776 bytes on disk, against ~916 in the HNSW file (no graph links).
"""

import logging
import struct
from collections.abc import Sequence
from pathlib import Path

import numpy as np
import numpy.typing as npt

from deepsearch.models.embedder import Vectors
from deepsearch.store.vectors import (
    EXACT_MAGIC,
    Neighbour,
    VectorIndexError,
    checked_query,
    checked_rows,
    keys_of,
    write_atomically,
)

log = logging.getLogger(__name__)

_FORMAT_VERSION = 1
_HEADER = struct.Struct("<8sIIQ")  # magic, format version, numbers per vector, number of vectors
_IDS = np.dtype("<i8")
_STORED = np.dtype("<f2")
_FIRST_CAPACITY = 1024


class ExactIndex:
    """A ``VectorIndex`` that compares the query with every vector. Open a saved one with
    ``load()``.

    The vectors sit in one array with room to grow (doubling, so adding n vectors one file at a
    time copies them about twice in all). Removing a vector moves the last one into its row, so
    there are never unused slots, and ``_row`` maps each chunk id to its row."""

    def __init__(self, dims: int) -> None:
        if dims < 1:
            raise ValueError(f"dims must be at least 1, got {dims}")
        self._dims = dims
        self._count = 0
        self._ids = np.zeros(_FIRST_CAPACITY, dtype=np.int64)
        self._rows = np.zeros((_FIRST_CAPACITY, dims), dtype=np.float32)
        self._row: dict[int, int] = {}

    @classmethod
    def load(cls, path: Path, *, dims: int) -> "ExactIndex":
        """Open an index saved by ``save()``. ``dims`` is the size the current model makes."""
        try:
            data = path.read_bytes()
        except FileNotFoundError as exc:
            raise VectorIndexError(f"There is no vector index at {path}") from exc
        if len(data) < _HEADER.size:
            raise VectorIndexError(f"The vector index at {path} is damaged: too short")
        magic, version, stored_dims, count = _HEADER.unpack_from(data)
        if magic != EXACT_MAGIC:
            raise VectorIndexError(f"The vector index at {path} is damaged: not an exact index")
        if version != _FORMAT_VERSION:
            raise VectorIndexError(
                f"The vector index at {path} has format {version}; this DeepSearch reads "
                f"format {_FORMAT_VERSION}"
            )
        if stored_dims != dims:
            raise VectorIndexError(
                f"The vector index at {path} holds vectors of size {stored_dims}, "
                f"but the model makes {dims}: the files must be embedded again"
            )
        expected = _HEADER.size + count * (_IDS.itemsize + dims * _STORED.itemsize)
        if len(data) != expected:
            raise VectorIndexError(
                f"The vector index at {path} is damaged: {len(data)} bytes, expected {expected}"
            )
        ids = np.frombuffer(data, dtype=_IDS, count=count, offset=_HEADER.size)
        vectors = np.frombuffer(
            data, dtype=_STORED, count=count * dims, offset=_HEADER.size + count * _IDS.itemsize
        ).reshape(count, dims)
        if (ids < 0).any() or len(np.unique(ids)) != count:
            raise VectorIndexError(f"The vector index at {path} is damaged: bad chunk ids")
        index = cls(dims)
        index._grow_to(count)
        index._ids[:count] = ids
        index._rows[:count] = vectors  # float16 -> float32
        index._count = count
        index._row = {int(chunk_id): row for row, chunk_id in enumerate(ids.tolist())}
        return index

    @property
    def dims(self) -> int:
        return self._dims

    def __len__(self) -> int:
        return self._count

    def __contains__(self, chunk_id: object) -> bool:
        return isinstance(chunk_id, int) and chunk_id in self._row

    @property
    def unused_slots(self) -> int:
        return 0  # a removal fills its row with the last vector

    def chunk_ids(self) -> list[int]:
        return self._ids[: self._count].tolist()

    def add(self, chunk_ids: Sequence[int], vectors: Vectors) -> None:
        keys = keys_of(chunk_ids)
        rows = checked_rows(keys, vectors, self._dims)
        if len(keys) == 0:
            return
        # After a crash, a file is embedded again while the saved index may hold its vectors.
        self._remove(keys.astype(np.int64).tolist())
        start = self._count
        self._grow_to(start + len(keys))
        self._ids[start : start + len(keys)] = keys
        # Rounded to what the file stores, so scores don't change after a save and a load.
        self._rows[start : start + len(keys)] = rows.astype(np.float16)
        self._count += len(keys)
        for offset, chunk_id in enumerate(keys.tolist()):
            self._row[chunk_id] = start + offset

    def remove(self, chunk_ids: Sequence[int]) -> int:
        return self._remove(keys_of(chunk_ids).astype(np.int64).tolist())

    def vectors(self, chunk_ids: Sequence[int]) -> Vectors:
        ids = keys_of(chunk_ids).astype(np.int64).tolist()
        missing = [chunk_id for chunk_id in ids if chunk_id not in self._row]
        if missing:
            raise VectorIndexError(f"Not in the vector index: chunk ids {missing[:5]}")
        return self._rows[[self._row[chunk_id] for chunk_id in ids]].copy()

    def search(self, query: npt.NDArray[np.float32], k: int) -> list[Neighbour]:
        vector = checked_query(query, k, self._dims)
        if self._count == 0:
            return []
        scores = self._rows[: self._count] @ vector
        ids = self._ids[: self._count]
        k = min(k, self._count)
        # Every chunk scoring at least the k-th best score, so ties at the cut are all seen, then
        # best first and, between equal scores, the smaller chunk id first: the same order every
        # run, whatever order the vectors were added in.
        kth_best = np.partition(scores, self._count - k)[self._count - k]
        candidates = np.flatnonzero(scores >= kth_best)
        order = candidates[np.lexsort((ids[candidates], -scores[candidates]))][:k]
        return [Neighbour(int(ids[row]), float(scores[row])) for row in order]

    def rebuilt(self) -> "ExactIndex":
        """A copy that takes no more memory than its vectors need."""
        fresh = ExactIndex(self._dims)
        fresh._ids = self._ids[: self._count].copy()
        fresh._rows = self._rows[: self._count].copy()
        fresh._count = self._count
        fresh._row = dict(self._row)
        return fresh

    def save(self, path: Path) -> None:
        count = self._count
        header = _HEADER.pack(EXACT_MAGIC, _FORMAT_VERSION, self._dims, count)
        ids = self._ids[:count].astype(_IDS)
        vectors = self._rows[:count].astype(_STORED)
        size = write_atomically(path, [header, memoryview(ids), memoryview(vectors)])
        log.info("Saved the vector index: %d vectors, %.1f MB", count, size / 1e6)

    def _remove(self, chunk_ids: list[int]) -> int:
        removed = 0
        for chunk_id in chunk_ids:
            row = self._row.pop(chunk_id, None)
            if row is None:
                continue
            last = self._count - 1
            if row != last:  # move the last vector into the gap
                moved = int(self._ids[last])
                self._ids[row] = moved
                self._rows[row] = self._rows[last]
                self._row[moved] = row
            self._count = last
            removed += 1
        return removed

    def _grow_to(self, needed: int) -> None:
        if needed <= len(self._ids):
            return
        capacity = max(len(self._ids), _FIRST_CAPACITY)  # a rebuilt() copy can be empty
        while capacity < needed:
            capacity *= 2
        ids = np.zeros(capacity, dtype=np.int64)
        rows = np.zeros((capacity, self._dims), dtype=np.float32)
        ids[: self._count] = self._ids[: self._count]
        rows[: self._count] = self._rows[: self._count]
        self._ids, self._rows = ids, rows
