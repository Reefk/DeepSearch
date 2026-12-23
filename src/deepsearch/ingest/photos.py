"""The photo pass: each photo gets a vector from the image model and a thumbnail (Phase 10,
ADR-008).

It runs at the end of every indexing run, after the embedding pass. Before that pass it runs once
without the image model (``waiting_too``), for the thumbnails alone: they take a few hundredths of
a second each, while the vectors of thousands of new files take much longer, and photos found by
name or folder should show their picture meanwhile (v0.11.1). By the end each photo has one
chunk in the database ("Photo taken on ...", embedded by the text model with the photo's name and
folder: ``ingest/extract/image.py``). This pass adds the photo's *pixels*: the image model's vector
of what it shows, so "a dog running in a field" finds ``IMG_2034.jpg``, and a thumbnail for the
app (``store/thumbnails.py``), if it has none yet. Thumbnails are made also
without an image model (``images.search`` off), unless ``images.thumbnails_mb`` is 0.

**Where the vectors live.** In a vector file of their own beside the text one
(``store.vectors.image_index_path``), keyed by the id of the photo's chunk: the image model's
vectors have another size and can't be compared with the text model's. It is always an exact
index (numpy only; about 1 MB per thousand photos at int8). Like the text vectors, they are not
copied into SQLite.

**What needs a vector** is worked out each time, from the database and that file, so nothing is
stored about the pass's progress and a crash or a stop costs only the unsaved vectors:

* photo chunks of indexed files that have no vector yet are embedded, the oldest chunk first;
  copies of one photo share one chunk, so it is embedded once;
* vectors whose chunk the database no longer has (the photo changed or was deleted) are removed;
* a photo that can't be decoded (damaged, or over ``images.decode_budget_mb``) is recorded in the
  ``image_failures`` table and not tried again until it changes. One that can't be opened right
  now (locked by another program) is simply tried again at the next run.

**A change of image model** (``images.model``) deletes the vector file and starts again, as a
change of text model does: vectors of two models can't be compared. The model is recorded in
``meta`` only after the old file is gone, so a search never pairs old vectors with the new model.

The model loads only when a photo needs a vector (and downloads then, the first time); a run with
nothing to embed never loads it.
"""

import contextlib
import logging
import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from deepsearch.core.config import Settings, VectorIndexSettings
from deepsearch.ingest.extract import ExtractionError
from deepsearch.ingest.extract.image import UnreadableNowError, load_image
from deepsearch.models.image_model import ImageEmbedder
from deepsearch.models.registry import ModelError
from deepsearch.store import share, thumbnails
from deepsearch.store.db import get_meta, set_meta, transaction
from deepsearch.store.vectors import (
    VectorIndex,
    VectorIndexError,
    image_index_path,
    load_index,
    new_index,
)

log = logging.getLogger(__name__)

IMAGE_MODEL_KEY = "image_model"
"""``meta`` key: the image model whose vectors the photo vector file holds."""
SHARE_EVERY = 20
"""Photos between two updates of how many still wait (the progress bar, ``store/share.py``)."""
PIXELS = 256
"""Photos are decoded no bigger than this a side: what the image model reads."""


def index_settings(settings: Settings) -> VectorIndexSettings:
    """The photo index is always exact, with the text index's precision."""
    return settings.vector_index.model_copy(update={"kind": "exact"})


@dataclass
class PhotoReport:
    embedded: int = 0
    """Photos given a vector."""
    thumbnails: int = 0
    """Photos given a thumbnail."""
    failed: int = 0
    """Photos that couldn't be decoded (recorded, not tried again until they change)."""
    waiting: int = 0
    """Photos left without their vector or thumbnail for now: they couldn't be opened, or weren't
    reached (a stop, or the model couldn't be loaded). The next run tries them."""
    removed: int = 0
    """Vectors removed: their photo changed or is gone."""
    dropped: int = 0
    """Thumbnails dropped to stay under ``images.thumbnails_mb``."""
    saves: int = 0
    stopped: bool = False
    model_problem: str | None = None
    """Why the image model couldn't be loaded (no network for the first download, say)."""
    seconds: float = 0.0


@dataclass
class _Todo:
    chunk_id: int
    files: list[str]
    """The photo's copies: one is enough."""
    vector: bool
    thumbnail: bool


def photo_pass(
    conn: sqlite3.Connection,
    settings: Settings,
    model: ImageEmbedder | None,
    *,
    should_stop: Callable[[], bool] = lambda: False,
    clock: Callable[[], float] = time.monotonic,
    on_photo: Callable[[PhotoReport], None] | None = None,
    waiting_too: bool = False,
) -> PhotoReport:
    """Give every photo its vector (with ``model``) and its thumbnail (unless
    ``images.thumbnails_mb`` is 0), decoding a photo once when it needs both (see the module
    docstring). ``waiting_too``: also photos whose text vector isn't made yet (``pending``)."""
    started = clock()
    report = PhotoReport()
    path = image_index_path(settings.storage.vectors_path)
    index: VectorIndex | None = None
    if model is not None:
        if get_meta(conn, IMAGE_MODEL_KEY) != model.key:
            _start_over(conn, path, model)
        index = _open(path, model, settings)
    photos = _photo_chunks(conn, waiting_too=waiting_too)
    if index is not None:
        report.removed = index.remove([c for c in index.chunk_ids() if c not in photos])
    cap = int(settings.images.thumbnails_mb * 2**20)
    have_thumbnail = thumbnails.made(conn) if cap > 0 else set[int]()
    todo = [
        _Todo(
            chunk_id,
            files,
            index is not None and chunk_id not in index,
            cap > 0 and chunk_id not in have_thumbnail,
        )
        for chunk_id, files in sorted(photos.items())
        if files
    ]
    todo = [item for item in todo if item.vector or item.thumbnail]
    budget = int(settings.images.decode_budget_mb * 2**20)
    save_every = settings.vector_index.save_every_minutes * 60
    unsaved = report.removed > 0
    embedding = index is not None and model is not None
    last_save = clock()
    done = 0
    to_embed = sum(item.vector for item in todo)
    if index is not None:
        share.set_photos_waiting(conn, to_embed)
    try:
        for item in todo:
            if should_stop():
                report.stopped = True
                break
            try:
                pixels = _load_any(item.files, budget)
            except UnreadableNowError as exc:
                log.debug("Photo %d can't be opened now: %s", item.chunk_id, exc)
                continue  # counted as waiting: tried again at the next run
            except ExtractionError as exc:
                if waiting_too:
                    continue  # the pass at the end of the run records it
                _record_failure(conn, item.chunk_id, str(exc))
                report.failed += 1
                continue
            if item.thumbnail:
                thumbnails.put(conn, item.chunk_id, thumbnails.encode(pixels))
                report.thumbnails += 1
            if item.vector:
                if not embedding or index is None or model is None:
                    continue  # the model failed: this photo waits for its vector
                try:
                    index.add([item.chunk_id], model.embed_images([pixels]))
                except ModelError as exc:
                    log.warning("The image model isn't available; photos wait: %s", exc)
                    report.model_problem = str(exc)
                    embedding = False  # thumbnails go on without it
                    continue
                report.embedded += 1
                unsaved = True
                if report.embedded % SHARE_EVERY == 0:
                    share.set_photos_waiting(conn, to_embed - report.embedded - report.failed)
            done += 1
            if on_photo is not None:
                on_photo(report)
            if clock() - last_save >= save_every:
                if unsaved and index is not None:
                    index.save(path)
                    report.saves += 1
                    unsaved = False
                report.dropped += thumbnails.drop_oldest(conn, cap)
                last_save = clock()
    finally:
        if unsaved and index is not None:
            index.save(path)
            report.saves += 1
        if cap > 0:
            report.dropped += thumbnails.drop_oldest(conn, cap)
        report.waiting = len(todo) - done - report.failed
        if index is not None:
            share.set_photos_waiting(conn, to_embed - report.embedded - report.failed)
        report.seconds = clock() - started
    return report


def _start_over(conn: sqlite3.Connection, path: Path, model: ImageEmbedder) -> None:
    """Another image model (or the first): the old vectors go before the new model is recorded."""
    if path.exists():
        log.info("The image model changed: every photo is embedded again")
    path.unlink(missing_ok=True)
    with transaction(conn):
        conn.execute("DELETE FROM image_failures")  # the new model may read them
        set_meta(conn, IMAGE_MODEL_KEY, model.key)


def _open(path: Path, model: ImageEmbedder, settings: Settings) -> VectorIndex:
    if path.exists():
        try:
            return load_index(path, dims=model.dims, settings=index_settings(settings))
        except VectorIndexError as exc:
            log.warning("The photo vector file can't be read; photos are embedded again: %s", exc)
            path.unlink(missing_ok=True)
    return new_index(model.dims, index_settings(settings))


def _load_any(files: list[str], budget: int) -> Image.Image:
    """The photo from the first of its copies that opens: one may have been moved or deleted since
    the folders were checked. Raises :class:`UnreadableNowError` when none can be read now."""
    for file in files[:-1]:
        with contextlib.suppress(UnreadableNowError):
            return load_image(Path(file), max_side=PIXELS, budget_bytes=budget).pixels
    return load_image(Path(files[-1]), max_side=PIXELS, budget_bytes=budget).pixels


def _photo_chunks(conn: sqlite3.Connection, *, waiting_too: bool = False) -> dict[int, list[str]]:
    """``{photo chunk id: the indexed files holding it}`` (maybe none), without the failed ones.
    ``waiting_too``: a file still waiting for its vectors counts as well."""
    rows = conn.execute(
        "SELECT chunks.id, files.path FROM chunks"
        " LEFT JOIN files ON files.content_id = chunks.content_id"
        "  AND (files.status = 'indexed' OR (? AND files.status = 'pending'))"
        " WHERE chunks.locator_kind = 'image'"
        " AND chunks.id NOT IN (SELECT chunk_id FROM image_failures)"
        " ORDER BY chunks.id, files.id",
        (waiting_too,),
    )
    photos: dict[int, list[str]] = {}
    for chunk_id, path in rows:
        copies = photos.setdefault(int(chunk_id), [])
        if path is not None:
            copies.append(str(path))
    return photos


def _record_failure(conn: sqlite3.Connection, chunk_id: int, error: str) -> None:
    log.info("Photo %d can't be decoded: %s", chunk_id, error)
    with transaction(conn):
        conn.execute(
            "INSERT OR REPLACE INTO image_failures (chunk_id, error) VALUES (?, ?)",
            (chunk_id, error),
        )
