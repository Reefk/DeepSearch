"""The vector index: finds the chunks whose vectors are closest to a query's vector.

Two kinds sit behind one interface, ``VectorIndex`` (ADR-003):

* **Exact** (``store/exact.py``, the default): compares the query with every vector. Always the
  true top results, nothing to build, and only numpy.
* **HNSW** (``store/hnsw.py``, optional): a graph that links every vector to a few close
  neighbours, so a search looks at a few thousand vectors instead of all of them. Approximate,
  built with the usearch library.

``vector_index.kind`` in ``config.yaml`` picks the kind of a *new* index: ``exact`` (the default)
or ``hnsw``. The Phase 2 benchmark (ADR-003 amendment, 2026-12-09) chose exact: on Windows it is
faster than HNSW below ~250k chunks, needs no build time, and keeps working when Windows Smart App
Control blocks usearch's compiled file (it did on the dev machine). A saved index is opened as
whatever kind its file holds.

Shared rules (ADR-003):

* **Keys are chunk ids** (``chunks.id`` in SQLite). Ids are never reused, so a vector left behind
  by a crash can never point at another chunk; the pipeline drops ids the database doesn't know.
* **Small numbers** (``vector_index.precision``, ADR-011 amendment 2026-12-10): the exact index
  stores each number in 1 byte (``int8``, the default) or 2 (``float16``); neither changed a
  result on the evaluation set (``scripts/bench_vector_size.py``). HNSW always uses float16
  (``store/hnsw.py`` says why). Each index rounds a vector to what it stores as soon as it is
  added, so scores are the same before and after a save.
* **The vectors live only in the index** (owner's decision D1, to keep it small): there is no
  second copy in SQLite. ``vectors()`` reads them back, which is how ``rebuilt()`` works without
  the embedding model.
* **Saving is atomic** (``write_atomically``): the index goes to a temporary file that then
  replaces the old one, so a crash leaves the old file or the new one, never half of one.
* **Between whole saves, only the changes are written** (``store/delta.py``, Phase 6): appended to
  a small file beside the index, folded into it now and then.
* **Python reads and writes the files**: usearch's own file functions can't open a path with
  non-English letters on Windows (the project folder has Hebrew letters).
"""

import functools
import logging
import os
import time
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Literal, NamedTuple, Protocol

import numpy as np
import numpy.typing as npt

from deepsearch.core.config import VectorIndexSettings
from deepsearch.models.embedder import Vectors

log = logging.getLogger(__name__)

Precision = Literal["float16", "int8"]
"""How each number of a stored vector is kept (``vector_index.precision``)."""

EXACT_MAGIC = b"DSEXACT\x00"
"""The first bytes of an exact index file; any other file is read as an HNSW graph."""
_REPLACE_TRIES = 60
_REPLACE_WAIT = 0.5
"""Seconds between tries to replace the index file while it's in use (30 s in all, see _replace)."""


class VectorIndexError(Exception):
    """The vector index file is missing, damaged, made for other vectors, or can't be opened."""


class Neighbour(NamedTuple):
    chunk_id: int
    score: float
    """Inner product of the two vectors: their cosine similarity, since both have length 1."""


class VectorIndex(Protocol):
    """What the pipeline and search need from a vector index."""

    @property
    def dims(self) -> int: ...

    @property
    def precision(self) -> Precision: ...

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

    def restore(self, chunk_ids: Sequence[int], vectors: Vectors) -> None:
        """Put back vectors this index held before, read from the changes file (store/delta.py):
        as ``add``, without the length check. Rounding to the stored precision moves a vector's
        length a little (up to 0.003 at 64 numbers in int8), and these are already rounded."""
        ...

    def remove(self, chunk_ids: Sequence[int]) -> int:
        """Remove these chunks' vectors; ids that aren't here are ignored. Returns how many."""
        ...

    def vectors(self, chunk_ids: Sequence[int]) -> Vectors:
        """The stored vectors of these chunks, as float32: what the index compares with a query,
        so they differ slightly from the vectors added (rounded to the stored precision)."""
        ...

    def search(
        self, query: npt.NDArray[np.float32], k: int, *, among: Sequence[int] | None = None
    ) -> list[Neighbour]:
        """The ``k`` chunks closest to ``query``, best first. With ``among``, only those chunks
        count (ids that aren't here are ignored), and each is compared: exact in every index."""
        ...

    def rebuilt(self) -> "VectorIndex":
        """A new, compact index with the same vectors."""
        ...

    def save(self, path: Path) -> None:
        """Write the index to ``path`` atomically."""
        ...


# --- Choosing and opening an index ---


@functools.cache
def usearch_problem() -> str | None:
    """Why usearch can't be loaded on this computer, or None when it can.

    Windows Smart App Control refuses compiled files it doesn't trust ("DLL load failed ... An
    Application Control policy has blocked this file"), and its verdict on a file can change from
    one day to the next. Asked once per process."""
    try:
        import usearch.index  # noqa: F401  # pyright: ignore[reportUnusedImport]
    except (ImportError, OSError) as exc:
        return str(exc)
    return None


IMAGE_INDEX_NAME = "image-vectors.index"


def image_index_path(vectors_path: Path) -> Path:
    """The photo vector file, beside the text one (Phase 10, ``ingest/photos.py``)."""
    return vectors_path.with_name(IMAGE_INDEX_NAME)


def new_index(dims: int, settings: VectorIndexSettings | None = None) -> VectorIndex:
    """An empty index of the kind ``settings.kind`` asks for (see the module docstring)."""
    settings = VectorIndexSettings() if settings is None else settings
    if settings.kind == "exact":
        from deepsearch.store.exact import ExactIndex

        return ExactIndex(dims, settings.precision)
    problem = usearch_problem()
    if problem is not None:
        raise VectorIndexError(
            f"vector_index.kind is 'hnsw', but usearch can't be loaded on this computer "
            f"({problem}). Set it to 'exact'."
        )
    from deepsearch.store.hnsw import HnswIndex

    return HnswIndex(dims, settings)


def load_index(
    path: Path, *, dims: int, settings: VectorIndexSettings | None = None
) -> VectorIndex:
    """Open an index saved by ``save()``, whichever kind it is. ``dims`` is the size the current
    model makes."""
    try:
        with path.open("rb") as file:
            start = file.read(len(EXACT_MAGIC))
    except FileNotFoundError as exc:
        raise VectorIndexError(f"There is no vector index at {path}") from exc
    if start == EXACT_MAGIC:
        from deepsearch.store.exact import ExactIndex

        return ExactIndex.load(path, dims=dims)
    problem = usearch_problem()
    if problem is not None:
        raise VectorIndexError(
            f"The vector index at {path} is an HNSW graph, and usearch can't be loaded on this "
            f"computer ({problem})"
        )
    from deepsearch.store.hnsw import HnswIndex

    return HnswIndex.load(path, dims=dims, settings=settings)


# --- Helpers shared by both kinds ---


def checked_rows(
    keys: npt.NDArray[np.uint64], vectors: Vectors, dims: int, *, normalized: bool = True
) -> Vectors:
    """``vectors`` as float32 rows, after the checks every ``add`` makes (``restore``: all but
    the length check, ``normalized=False``)."""
    rows = np.asarray(vectors, dtype=np.float32)
    if rows.ndim != 2 or rows.shape[1] != dims:
        raise ValueError(f"vectors must have shape (n, {dims}), got {rows.shape}")
    if len(rows) != len(keys):
        raise ValueError(f"{len(keys)} chunk ids for {len(rows)} vectors")
    if len(np.unique(keys)) != len(keys):
        raise ValueError("the same chunk id appears twice")
    if not np.isfinite(rows).all():
        raise ValueError("vectors contain NaN or infinity")
    if normalized and not np.allclose(np.linalg.norm(rows, axis=1), 1, atol=1e-3):
        # Inner product ranks long vectors first: only length-1 vectors give cosine order.
        raise ValueError("vectors must have length 1 (normalized)")
    return rows


def checked_query(query: npt.NDArray[np.float32], k: int, dims: int) -> npt.NDArray[np.float32]:
    vector = np.asarray(query, dtype=np.float32)
    if vector.shape != (dims,):
        raise ValueError(f"the query must have shape ({dims},), got {vector.shape}")
    if k < 1:
        raise ValueError(f"k must be at least 1, got {k}")
    return vector


def best_of(ids: npt.NDArray[np.int64], scores: npt.NDArray[np.float32], k: int) -> list[Neighbour]:
    """The ``k`` best scores, best first and, between equal scores, the smaller chunk id first:
    the same order every run, whatever order the vectors were added in."""
    k = min(k, len(ids))
    if k == 0:
        return []
    # Every chunk scoring at least the k-th best score, so ties at the cut are all seen.
    kth_best = np.partition(scores, len(ids) - k)[len(ids) - k]
    candidates = np.flatnonzero(scores >= kth_best)
    order = candidates[np.lexsort((ids[candidates], -scores[candidates]))][:k]
    return [Neighbour(int(ids[row]), float(scores[row])) for row in order]


def keys_of(chunk_ids: Sequence[int]) -> npt.NDArray[np.uint64]:
    ids = np.asarray(chunk_ids, dtype=np.int64)  # signed first: -1 must not become 2**64 - 1
    if ids.ndim != 1:
        raise ValueError("chunk ids must be a flat list")
    if (ids < 0).any():
        raise ValueError("chunk ids can't be negative")
    return ids.astype(np.uint64)


def write_atomically(path: Path, parts: Iterable[bytes | memoryview]) -> int:
    """Write ``parts`` to ``path`` so that a crash leaves the old file or the new one. Returns the
    number of bytes written."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = temporary_of(path)
    written = 0
    try:
        with temporary.open("wb") as file:
            for part in parts:
                written += file.write(part)
            file.flush()
            os.fsync(file.fileno())  # on the disk before the rename, not only in a cache
        _replace(temporary, path)
        _sync_folder(path.parent)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    return written


def temporary_of(path: Path) -> Path:
    """Where ``write_atomically`` writes ``path`` before putting it in place. A crash in between
    (or a kill: no clean-up runs) leaves it, as big as the whole index; the next indexing run
    deletes it (``ingest/pipeline.py``), as nothing else writes there."""
    return path.with_name(path.name + ".tmp")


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
