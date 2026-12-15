"""The vector index's changes file (ADR-003 amendment of 2026-12-15, Phase 6 step 7).

Saving the vector index rewrites the whole file: about 650 MB per GB of text. With the watcher a
run follows every saved file, so the index would be rewritten dozens of times a day for a few
changed vectors. Instead, a run appends what it changed to a small file next to the index
(``vectors.index.delta``): the vectors added and the chunk ids removed, about 0.5 KB per changed
chunk. Each append is flushed to the disk at once, so a change is safe within seconds.

* **Loading** (:func:`open_index`): the full index, then the changes replayed on top, in order.
* **A crash mid-append** leaves a record cut short. Every record has its length and a checksum, so
  replaying stops at the first one that doesn't check out; the files whose vectors it held are
  still ``pending`` in the database (they are marked ``indexed`` only after the append), and the
  next run embeds them again. The writer cuts such a tail off before it appends.
* **Merging:** the whole index is rewritten only now and then (``vector_index.delta_merge_percent``
  of its size, or ``vector_index.delta_merge_hours``, owner's choice), with the changes in it;
  then the changes file is deleted. A crash between the two is harmless: replaying changes on an
  index that already holds them gives the same index (a removal of a missing id does nothing, an
  added vector replaces the one with its id).
* **Search** reads only the new records (:func:`replay` from where it stopped) instead of loading
  the whole index again; a file with another start time (a merge happened) means a full load.

The file (all numbers little-endian):

=========  =====================  ============================================================
Bytes      What                   Notes
=========  =====================  ============================================================
8          magic                  ``DSDELTA\\0``
4          format version         1
4          numbers per vector     must match the index
4          precision              0 = float16, 1 = int8, as the index stores its vectors
4          (unused, zero)
8          created (float64)      Unix seconds: the merge's "every so many hours" counts from it
=========  =====================  ============================================================

Then records, each: 4 bytes payload length, 4 bytes CRC-32 of the payload, then the payload:
1 byte kind (1 = add, 2 = remove), 3 unused, 4 bytes count ``n``, 8 x n chunk ids (int64); an add
then holds the vectors as the index stores them: int8, 4 x n scales (float32) and d x n codes;
float16, 2 x d x n numbers. So the replayed vectors are exactly the ones the index held.
"""

import logging
import os
import struct
import time
import zlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from deepsearch.core.config import VectorIndexSettings
from deepsearch.store.exact import from_int8, to_int8
from deepsearch.store.vectors import Precision, VectorIndex, VectorIndexError, load_index

log = logging.getLogger(__name__)

SUFFIX = ".delta"
MAGIC = b"DSDELTA\x00"
FORMAT_VERSION = 1
_HEADER = struct.Struct("<8sIIIId")
_RECORD = struct.Struct("<II")  # payload length, CRC-32
_PAYLOAD = struct.Struct("<B3xI")  # kind, count
_ADD, _REMOVE = 1, 2
_PRECISION_CODES: dict[Precision, int] = {"float16": 0, "int8": 1}
_IDS = np.dtype("<i8")
_SCALES = np.dtype("<f4")
_INT8 = np.dtype("i1")
_FLOAT16 = np.dtype("<f2")
_DISCARD_TRIES = 60
_DISCARD_WAIT = 0.5


def delta_path(vectors_path: Path) -> Path:
    """The changes file of the index at ``vectors_path``."""
    return vectors_path.with_name(vectors_path.name + SUFFIX)


@dataclass(frozen=True, slots=True)
class Replayed:
    end: int
    """Where the last good record ends: the next replay starts here."""
    size: int
    """The file's size when read: more than ``end`` after a crash mid-append, or while a save is
    appending."""
    created: float | None = None
    """When the file was started (its header), ``None`` when there was none. A merge deletes
    the file, so a reader that sees another value must load the whole index again."""


def open_index(
    path: Path, *, dims: int, settings: VectorIndexSettings | None = None
) -> tuple[VectorIndex, Replayed]:
    """The saved index with its changes replayed, and how far the changes file was read."""
    index = load_index(path, dims=dims, settings=settings)
    return index, replay(delta_path(path), index)


def replay(path: Path, index: VectorIndex, start: int = 0) -> Replayed:
    """Apply the records of the changes file at ``path`` to ``index``, from offset ``start`` (0:
    the whole file). Stops at the end or at the first record cut short or damaged."""
    data = _read(path)
    if len(data) < _HEADER.size:
        return Replayed(0, len(data))  # no file, or an append cut short before its first record
    created = _check_header(data, path, index)
    offset = max(start, _HEADER.size)
    for payload, end in _records(data, offset):
        _apply(payload, index)
        offset = end
    return Replayed(offset, len(data), created)


def append(
    path: Path,
    index: VectorIndex,
    added: Sequence[int],
    removed: Sequence[int],
    *,
    clock: Callable[[], float] = time.time,
) -> int:
    """Append these changes of ``index`` to the changes file at ``path`` and flush them to the
    disk: the ``removed`` ids, then the vectors ``index`` now holds for ``added``. A record cut
    short by a crash is cut off first. Returns the bytes written."""
    records: list[bytes] = []
    if removed:
        records.append(_record(_REMOVE, removed, b""))
    if added:
        records.append(_record(_ADD, added, _encode(index, added)))
    if not records:
        return 0
    data = _read(path)
    good = 0
    if len(data) >= _HEADER.size:
        _check_header(data, path, index)
        good = _HEADER.size
        for _, end in _records(data, good):
            good = end
    path.parent.mkdir(parents=True, exist_ok=True)
    written = 0
    with path.open("r+b" if good else "wb") as file:
        file.truncate(good)
        file.seek(good)
        if not good:
            precision = _PRECISION_CODES[index.precision]
            header = _HEADER.pack(MAGIC, FORMAT_VERSION, index.dims, precision, 0, clock())
            written += file.write(header)
        for record in records:
            written += file.write(record)
        file.flush()
        os.fsync(file.fileno())
    return written


def merge_due(
    vectors_path: Path,
    settings: VectorIndexSettings,
    *,
    clock: Callable[[], float] = time.time,
) -> bool:
    """Whether the whole index should be rewritten with the changes in it: the changes file has
    grown past ``delta_merge_percent`` of the index's size, or was started more than
    ``delta_merge_hours`` ago."""
    path = delta_path(vectors_path)
    try:
        size = path.stat().st_size
        full = vectors_path.stat().st_size
    except FileNotFoundError:
        return False
    if size > full * settings.delta_merge_percent / 100:
        return True
    created = created_at(path)
    return created is not None and clock() - created > settings.delta_merge_hours * 3600


def created_at(path: Path) -> float | None:
    """When the changes file at ``path`` was started, ``None`` when there is none."""
    try:
        with path.open("rb") as file:
            head = file.read(_HEADER.size)
    except FileNotFoundError:
        return None
    if len(head) < _HEADER.size or head[: len(MAGIC)] != MAGIC:
        return None
    return float(_HEADER.unpack(head)[5])


def discard(path: Path) -> None:
    """Delete the changes file, if there is one. On Windows a file can't be deleted while a
    search is reading it (a moment), so it is tried again for up to 30 seconds."""
    for attempt in range(1, _DISCARD_TRIES):
        try:
            path.unlink(missing_ok=True)
            return
        except PermissionError:
            log.debug("The vector changes file is in use; trying again (%d)", attempt)
            time.sleep(_DISCARD_WAIT)
    path.unlink(missing_ok=True)  # the last try: if the file is still in use, the error goes up


def _read(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return b""


def _records(data: bytes, offset: int) -> list[tuple[bytes, int]]:
    """The good records from ``offset``, each with where it ends, up to the first bad one."""
    found: list[tuple[bytes, int]] = []
    while offset + _RECORD.size <= len(data):
        length, checksum = _RECORD.unpack_from(data, offset)
        begin = offset + _RECORD.size
        payload = data[begin : begin + length]
        if len(payload) < length or zlib.crc32(payload) != checksum:
            break
        offset = begin + length
        found.append((payload, offset))
    return found


def _check_header(data: bytes, path: Path, index: VectorIndex) -> float:
    """The file's start time, after checking that its vectors fit ``index``."""
    magic, version, dims, precision, _, created = _HEADER.unpack_from(data)
    if magic != MAGIC or version != FORMAT_VERSION:
        raise VectorIndexError(f"{path} is not a vector changes file DeepSearch can read")
    if dims != index.dims or precision != _PRECISION_CODES[index.precision]:
        raise VectorIndexError(
            f"{path} holds vectors of another size or precision than the index beside it"
        )
    return float(created)


def _record(kind: int, chunk_ids: Sequence[int], vectors: bytes) -> bytes:
    ids = np.asarray(chunk_ids, dtype=_IDS)
    payload = _PAYLOAD.pack(kind, len(ids)) + ids.tobytes() + vectors
    return _RECORD.pack(len(payload), zlib.crc32(payload)) + payload


def _encode(index: VectorIndex, chunk_ids: Sequence[int]) -> bytes:
    rows = index.vectors(chunk_ids)
    if index.precision == "int8":
        # The index holds exactly codes x scale (exact.py), so this gives its codes back.
        codes, scales = to_int8(rows)
        return scales.astype(_SCALES).tobytes() + codes.astype(_INT8).tobytes()
    return rows.astype(_FLOAT16).tobytes()


def _apply(payload: bytes, index: VectorIndex) -> None:
    kind, count = _PAYLOAD.unpack_from(payload)
    at = _PAYLOAD.size
    ids: list[int] = np.frombuffer(payload, _IDS, count, at).tolist()
    at += count * _IDS.itemsize
    if kind == _REMOVE:
        index.remove(ids)
        return
    dims = index.dims
    if index.precision == "int8":
        scales = np.frombuffer(payload, _SCALES, count, at)
        at += count * _SCALES.itemsize
        codes = np.frombuffer(payload, _INT8, count * dims, at).reshape(count, dims)
        index.restore(ids, from_int8(codes, scales))
    else:
        half = np.frombuffer(payload, _FLOAT16, count * dims, at).reshape(count, dims)
        index.restore(ids, half.astype(np.float32))
