"""The photo pass: each photo gets a vector from the image model (Phase 10, ADR-008).

It runs at the end of every indexing run, after the embedding pass. By then each photo has one
chunk in the database ("Photo taken on ...", embedded by the text model with the photo's name and
folder: ``ingest/extract/image.py``). This pass adds the photo's *pixels*: the image model's vector
of what it shows, so "a dog running in a field" finds ``IMG_2034.jpg``.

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

import logging
import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from deepsearch.core.config import Settings, VectorIndexSettings
from deepsearch.ingest.extract import ExtractionError
from deepsearch.ingest.extract.image import UnreadableNowError, load_image
from deepsearch.models.image_model import ImageEmbedder
from deepsearch.models.registry import ModelError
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
PIXELS = 256
"""Photos are decoded no bigger than this a side: what the image model reads."""


def index_settings(settings: Settings) -> VectorIndexSettings:
    """The photo index is always exact, with the text index's precision."""
    return settings.vector_index.model_copy(update={"kind": "exact"})


@dataclass
class PhotoReport:
    embedded: int = 0
    """Photos given a vector."""
    failed: int = 0
    """Photos that couldn't be decoded (recorded, not tried again until they change)."""
    waiting: int = 0
    """Photos left without a vector for now: they couldn't be opened, or weren't reached (a stop,
    or the model couldn't be loaded). The next run tries them."""
    removed: int = 0
    """Vectors removed: their photo changed or is gone."""
    saves: int = 0
    stopped: bool = False
    model_problem: str | None = None
    """Why the image model couldn't be loaded (no network for the first download, say)."""
    seconds: float = 0.0


def embed_photos(
    conn: sqlite3.Connection,
    settings: Settings,
    model: ImageEmbedder,
    *,
    should_stop: Callable[[], bool] = lambda: False,
    clock: Callable[[], float] = time.monotonic,
    on_photo: Callable[[PhotoReport], None] | None = None,
) -> PhotoReport:
    """Bring the photo vector file up to date with the database (see the module docstring)."""
    started = clock()
    report = PhotoReport()
    path = image_index_path(settings.storage.vectors_path)
    if get_meta(conn, IMAGE_MODEL_KEY) != model.key:
        _start_over(conn, path, model)
    index = _open(path, model, settings)
    photos = _photo_chunks(conn)
    stale = [chunk_id for chunk_id in index.chunk_ids() if chunk_id not in photos]
    report.removed = index.remove(stale)
    todo = sorted(
        (chunk_id, file) for chunk_id, file in photos.items() if file and chunk_id not in index
    )
    budget = int(settings.images.decode_budget_mb * 2**20)
    save_every = settings.vector_index.save_every_minutes * 60
    unsaved = report.removed > 0
    last_save = clock()
    try:
        for chunk_id, file in todo:
            if should_stop():
                report.stopped = True
                break
            try:
                pixels = load_image(Path(file), max_side=PIXELS, budget_bytes=budget).pixels
            except UnreadableNowError as exc:
                log.debug("Photo %d can't be opened now: %s", chunk_id, exc)
                continue  # counted as waiting: tried again at the next run
            except ExtractionError as exc:
                _record_failure(conn, chunk_id, str(exc))
                report.failed += 1
                continue
            index.add([chunk_id], model.embed_images([pixels]))
            report.embedded += 1
            unsaved = True
            if on_photo is not None:
                on_photo(report)
            if clock() - last_save >= save_every:
                index.save(path)
                report.saves += 1
                unsaved = False
                last_save = clock()
    except ModelError as exc:
        log.warning("The image model isn't available; photos wait for the next run: %s", exc)
        report.model_problem = str(exc)
    finally:
        if unsaved:
            index.save(path)
            report.saves += 1
        report.waiting = len(todo) - report.embedded - report.failed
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


def _photo_chunks(conn: sqlite3.Connection) -> dict[int, str | None]:
    """``{photo chunk id: an indexed file holding it, or None}``, without the failed ones."""
    rows = conn.execute(
        "SELECT chunks.id,"
        " (SELECT files.path FROM files WHERE files.content_id = chunks.content_id"
        "  AND files.status = 'indexed' ORDER BY files.id LIMIT 1)"
        " FROM chunks"
        " WHERE chunks.locator_kind = 'image'"
        " AND chunks.id NOT IN (SELECT chunk_id FROM image_failures)"
    ).fetchall()
    return {int(chunk_id): path for chunk_id, path in rows}


def _record_failure(conn: sqlite3.Connection, chunk_id: int, error: str) -> None:
    log.info("Photo %d can't be decoded: %s", chunk_id, error)
    with transaction(conn):
        conn.execute(
            "INSERT OR REPLACE INTO image_failures (chunk_id, error) VALUES (?, ?)",
            (chunk_id, error),
        )
