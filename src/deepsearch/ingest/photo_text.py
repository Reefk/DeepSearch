"""Text inside photos and screenshots: which photos go first, and which text is used (Phase 12,
ADR-012).

Every photo is looked at once by the page reader, which first finds the words. A photo with fewer
than ``ocr.min_photo_words`` of them isn't read any further, so a photo without text costs about
half a second. On 225 random real photos (2026-12-23) this missed none of the photos
with text, and one by one it came to about 20 minutes per 1,000 photos.

**Order.** The photo vectors tell which photos probably hold text: a photo closer to "a page of
text" than to "a photo of a landscape" goes first. It is only a guess (skipping the unlikely half
would have missed 9% of the photos with text), so it sets the order and nothing is left out.

**Memory.** Several photos are open at once (``models/side_by_side.py``). A usual photo takes up to
a quarter of ``images.decode_budget_mb`` to decode; larger ones wait for each other
(:class:`Opener`).
"""

import logging
import sqlite3
import threading
from collections.abc import Sequence
from pathlib import Path

import numpy as np
from PIL import Image

from deepsearch.core.config import OcrSettings, Settings
from deepsearch.ingest.extract.base import Locator, Segment
from deepsearch.ingest.extract.image import TooLargeError, load_image
from deepsearch.ingest.photos import IMAGE_MODEL_KEY, index_settings
from deepsearch.ingest.scans import MAX_SIDE
from deepsearch.models.image_model import ImageEmbedder
from deepsearch.models.registry import ModelError
from deepsearch.store.db import get_meta
from deepsearch.store.scans import Waiting
from deepsearch.store.vectors import VectorIndexError, image_index_path, load_index

log = logging.getLogger(__name__)

TEXT = (
    "a screenshot of a phone or computer screen",
    "a photo of a document with text",
    "a page of text",
    "a receipt",
    "a sign with writing",
)
OTHER = (
    "a photo of people",
    "a photo of a landscape",
    "a photo of food",
    "a photo of an animal",
    "a photo of a building",
)
ORDER_FROM = 200
"""With fewer photos waiting (about two minutes' work) the order isn't worth loading the image
model's text half for (568 MB, a few seconds)."""


LARGE = 4
"""A photo that takes more than one part in this many of the memory budget is a large one."""


class Opener:
    """Opens photos for the page reader, on any thread."""

    def __init__(self, budget_bytes: int) -> None:
        self._budget = budget_bytes
        self._one_large = threading.Lock()

    def open(self, path: Path) -> Image.Image:
        try:
            return self._load(path, self._budget // LARGE)
        except TooLargeError:  # found from its header: nothing was decoded yet
            with self._one_large:
                return self._load(path, self._budget)

    def _load(self, path: Path, budget: int) -> Image.Image:
        return load_image(path, max_side=MAX_SIDE, budget_bytes=budget).pixels


def segment(text: str) -> Segment:
    """The text of a photo, as the chunker takes it."""
    return Segment(text, Locator("photo_text", 1, 1))


def usable(text: str, confidence: float, settings: OcrSettings) -> bool:
    """Whether the text is worth searching: the model was sure of it, and it has enough words. A
    few letters found in a pattern or on a shirt would only add wrong results."""
    words = sum(any(char.isalnum() for char in word) for word in text.split())
    return confidence >= settings.min_confidence and words >= settings.min_photo_words


def likely_first(
    conn: sqlite3.Connection,
    settings: Settings,
    model: ImageEmbedder | None,
    waiting: Sequence[Waiting],
) -> list[Waiting]:
    """The photos, the most likely to hold text first; in the order they came when there are few
    of them, or no photo vectors to tell."""
    path = image_index_path(settings.storage.vectors_path)
    if model is None or len(waiting) < ORDER_FROM or not path.exists():
        return list(waiting)
    if get_meta(conn, IMAGE_MODEL_KEY) != model.key:
        return list(waiting)
    try:
        index = load_index(path, dims=model.dims, settings=index_settings(settings))
        # One at a time: in a batch, the int8 model's vectors depend on the other texts.
        prompts = np.concatenate([model.embed_texts([text]) for text in (*TEXT, *OTHER)])
    except (ModelError, VectorIndexError, OSError) as exc:
        log.warning("Photos are read for text in no special order: %s", exc)
        return list(waiting)
    finally:
        model.release_texts()
    rows = conn.execute("SELECT id, content_id FROM chunks WHERE locator_kind = 'image'")
    chunks = [(int(chunk), int(content)) for chunk, content in rows if int(chunk) in index]
    if not chunks:
        return list(waiting)
    close = index.vectors([chunk for chunk, _ in chunks]) @ prompts.T
    likely = close[:, : len(TEXT)].max(axis=1) - close[:, len(TEXT) :].max(axis=1)
    score = {content: float(s) for (_, content), s in zip(chunks, likely, strict=True)}
    return sorted(waiting, key=lambda photo: -score.get(photo.content_id, -np.inf))
