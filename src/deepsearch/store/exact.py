"""The exact vector index: compares the query with every stored vector (ADR-003, Phase 2).

No graph and no approximation: a search multiplies the query with every vector (one matrix
product, which numpy spreads over all CPU cores) and keeps the best ``k``. So it always returns the
true top results, there is nothing to build, and it needs only numpy. Its time grows with the
number of chunks; Phase 2 measures how far that is fast enough.

How the numbers are stored (``precision``, ADR-011 amendment 2026-12-10):

* ``int8`` (the default): each vector is divided by its largest number and rounded to a whole
  number from -127 to 127, so the largest uses the full range; the divisor (the "scale", 4 bytes)
  is stored with it. No number moves by more than half a step (1/254 of the largest).
* ``float16``: each number in 2 bytes.

In memory the vectors are float32, because numpy multiplies small numbers slowly. They are rounded
to the stored precision when added, so the scores are the same before and after a save.

The file (all numbers little-endian):

=========  ======================  =============================================
Bytes      What                    Example
=========  ======================  =============================================
8          magic                   ``DSEXACT\\0`` (how ``load_index`` tells the kinds apart)
4          format version          2
4          numbers per vector      512
8          number of vectors       2
4          precision               0 = float16, 1 = int8
4          (unused, zero)          keeps the chunk ids at a multiple of 8 bytes
8 x n      chunk ids (int64)       17, 18
           int8 only:
4 x n      scales (float32)        one per chunk id, in the same order
d x n      vectors (int8)          one row of ``d`` numbers per chunk id
           float16 only:
2 x d x n  vectors (float16)       one row of ``d`` numbers per chunk id
=========  ======================  =============================================

So a chunk costs 8 + 4 + 512 = 524 bytes on disk at 512 numbers in int8 (~375 MB per GB of plain
text), and 8 + 2 x 384 = 776 bytes at 384 in float16. Format 1 (no precision field, always
float16, made before 2026-12-10) is still read.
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
    Precision,
    VectorIndexError,
    checked_query,
    checked_rows,
    keys_of,
    write_atomically,
)

log = logging.getLogger(__name__)

_FORMAT_VERSION = 2
_HEADER_V1 = struct.Struct("<8sIIQ")  # magic, format version, numbers per vector, vectors
_HEADER = struct.Struct("<8sIIQII")  # ... then precision and 4 unused bytes
_PRECISION_CODES: dict[Precision, int] = {"float16": 0, "int8": 1}
_IDS = np.dtype("<i8")
_FLOAT16 = np.dtype("<f2")
_SCALES = np.dtype("<f4")
_INT8 = np.dtype("i1")
_FIRST_CAPACITY = 1024


def to_int8(rows: Vectors) -> tuple[npt.NDArray[np.int8], npt.NDArray[np.float32]]:
    """Each row as whole numbers from -127 to 127, and the scale that turns them back."""
    scales = (np.abs(rows).max(axis=1) / 127).astype(np.float32)
    scales[scales == 0] = 1  # an all-zero row (never a length-1 vector) stays zero
    codes = np.round(rows / scales[:, np.newaxis]).clip(-127, 127).astype(np.int8)
    return codes, scales


def from_int8(codes: npt.NDArray[np.int8], scales: npt.NDArray[np.float32]) -> Vectors:
    """The float32 vectors ``to_int8`` stands for. The only way back, so adding and loading give
    exactly the same numbers."""
    return codes.astype(np.float32) * scales[:, np.newaxis]


class ExactIndex:
    """A ``VectorIndex`` that compares the query with every vector. Open a saved one with
    ``load()``.

    The vectors sit in one array with room to grow (doubling, so adding n vectors one file at a
    time copies them about twice in all). Removing a vector moves the last one into its row, so
    there are never unused slots, and ``_row`` maps each chunk id to its row. With int8, each row's
    scale is kept too (``_scales``), so a save writes back the exact numbers that were added."""

    def __init__(self, dims: int, precision: Precision = "int8") -> None:
        if dims < 1:
            raise ValueError(f"dims must be at least 1, got {dims}")
        if precision not in _PRECISION_CODES:
            raise ValueError(f"precision must be float16 or int8, got {precision!r}")
        self._dims = dims
        self._precision: Precision = precision
        self._count = 0
        self._ids = np.zeros(_FIRST_CAPACITY, dtype=np.int64)
        self._rows = np.zeros((_FIRST_CAPACITY, dims), dtype=np.float32)
        self._scales = np.ones(_FIRST_CAPACITY, dtype=np.float32)
        self._row: dict[int, int] = {}

    @classmethod
    def load(cls, path: Path, *, dims: int) -> "ExactIndex":
        """Open an index saved by ``save()``. ``dims`` is the size the current model makes."""
        try:
            data = path.read_bytes()
        except FileNotFoundError as exc:
            raise VectorIndexError(f"There is no vector index at {path}") from exc
        if len(data) < _HEADER_V1.size:
            raise VectorIndexError(f"The vector index at {path} is damaged: too short")
        magic, version, stored_dims, count = _HEADER_V1.unpack_from(data)
        if magic != EXACT_MAGIC:
            raise VectorIndexError(f"The vector index at {path} is damaged: not an exact index")
        if version == 1:
            precision: Precision = "float16"
            start = _HEADER_V1.size
        elif version == _FORMAT_VERSION:
            if len(data) < _HEADER.size:
                raise VectorIndexError(f"The vector index at {path} is damaged: too short")
            code = _HEADER.unpack_from(data)[4]
            known: dict[int, Precision] = {
                number: name for name, number in _PRECISION_CODES.items()
            }
            if code not in known:
                raise VectorIndexError(f"The vector index at {path} is damaged: precision {code}")
            precision = known[code]
            start = _HEADER.size
        else:
            raise VectorIndexError(
                f"The vector index at {path} has format {version}; this DeepSearch reads "
                f"formats 1 and {_FORMAT_VERSION}"
            )
        if stored_dims != dims:
            raise VectorIndexError(
                f"The vector index at {path} holds vectors of size {stored_dims}, "
                f"but the model makes {dims}: the files must be embedded again"
            )
        per_vector = (
            _SCALES.itemsize + dims * _INT8.itemsize
            if precision == "int8"
            else dims * _FLOAT16.itemsize
        )
        expected = start + count * (_IDS.itemsize + per_vector)
        if len(data) != expected:
            raise VectorIndexError(
                f"The vector index at {path} is damaged: {len(data)} bytes, expected {expected}"
            )
        ids = np.frombuffer(data, dtype=_IDS, count=count, offset=start)
        if (ids < 0).any() or len(np.unique(ids)) != count:
            raise VectorIndexError(f"The vector index at {path} is damaged: bad chunk ids")
        offset = start + count * _IDS.itemsize
        index = cls(dims, precision)
        index._grow_to(count)
        index._ids[:count] = ids
        if precision == "int8":
            scales = np.frombuffer(data, dtype=_SCALES, count=count, offset=offset)
            codes = np.frombuffer(
                data, dtype=_INT8, count=count * dims, offset=offset + count * _SCALES.itemsize
            ).reshape(count, dims)
            index._scales[:count] = scales
            index._rows[:count] = from_int8(codes, scales.astype(np.float32))
        else:
            vectors = np.frombuffer(data, dtype=_FLOAT16, count=count * dims, offset=offset)
            index._rows[:count] = vectors.reshape(count, dims)  # float16 -> float32
        index._count = count
        index._row = {int(chunk_id): row for row, chunk_id in enumerate(ids.tolist())}
        return index

    @property
    def dims(self) -> int:
        return self._dims

    @property
    def precision(self) -> Precision:
        return self._precision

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
        self._put(keys, checked_rows(keys, vectors, self._dims))

    def restore(self, chunk_ids: Sequence[int], vectors: Vectors) -> None:
        keys = keys_of(chunk_ids)
        self._put(keys, checked_rows(keys, vectors, self._dims, normalized=False))

    def _put(self, keys: npt.NDArray[np.uint64], rows: Vectors) -> None:
        if len(keys) == 0:
            return
        # After a crash, a file is embedded again while the saved index may hold its vectors.
        self._remove(keys.astype(np.int64).tolist())
        start = self._count
        end = start + len(keys)
        self._grow_to(end)
        self._ids[start:end] = keys
        # Rounded to what the file stores, so scores don't change after a save and a load.
        if self._precision == "int8":
            codes, scales = to_int8(rows)
            self._scales[start:end] = scales
            self._rows[start:end] = from_int8(codes, scales)
        else:
            self._rows[start:end] = rows.astype(np.float16)
        self._count = end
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
        fresh = ExactIndex(self._dims, self._precision)
        fresh._ids = self._ids[: self._count].copy()
        fresh._rows = self._rows[: self._count].copy()
        fresh._scales = self._scales[: self._count].copy()
        fresh._count = self._count
        fresh._row = dict(self._row)
        return fresh

    def save(self, path: Path) -> None:
        count = self._count
        code = _PRECISION_CODES[self._precision]
        header = _HEADER.pack(EXACT_MAGIC, _FORMAT_VERSION, self._dims, count, code, 0)
        parts: list[bytes | memoryview] = [header, memoryview(self._ids[:count].astype(_IDS))]
        if self._precision == "int8":
            scales = self._scales[:count]
            # The rows are exactly codes x scale (see add), so dividing gives the codes back.
            codes = np.round(self._rows[:count] / scales[:, np.newaxis]).astype(_INT8)
            parts += [memoryview(scales.astype(_SCALES)), memoryview(codes)]
        else:
            parts.append(memoryview(self._rows[:count].astype(_FLOAT16)))
        size = write_atomically(path, parts)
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
                self._scales[row] = self._scales[last]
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
        scales = np.ones(capacity, dtype=np.float32)
        ids[: self._count] = self._ids[: self._count]
        rows[: self._count] = self._rows[: self._count]
        scales[: self._count] = self._scales[: self._count]
        self._ids, self._rows, self._scales = ids, rows, scales
