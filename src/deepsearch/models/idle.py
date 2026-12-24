"""Free the image model's text half when nobody searches (Phase 14).

The app stays open by the clock all day, and that half holds about 0.56 GB for the sake of photo
search. :class:`FreedWhenIdle` wraps the model and lets go of it some minutes after the last
search; the next search loads it again, which takes about a second.
"""

import logging
import threading
import time
from collections.abc import Callable, Sequence
from typing import Protocol

from PIL import Image

from deepsearch.models.embedder import Vectors
from deepsearch.models.image_model import ImageEmbedder

log = logging.getLogger(__name__)


class Timer(Protocol):
    daemon: bool

    def start(self) -> None: ...


class FreedWhenIdle:
    """An image model whose text half is freed ``seconds`` after its last use.

    One timer at a time: when it rings and the model was used meanwhile, it is set again for the
    time left, so a search never starts or stops a thread of its own. A search that runs at the
    moment of freeing keeps its own hold on the model and finishes."""

    def __init__(
        self,
        model: ImageEmbedder,
        seconds: float,
        *,
        clock: Callable[[], float] = time.monotonic,
        timer: Callable[[float, Callable[[], None]], Timer] = threading.Timer,
    ) -> None:
        if seconds <= 0:
            raise ValueError(f"seconds must be positive, got {seconds}")
        self._model = model
        self._seconds = seconds
        self._clock = clock
        self._timer = timer
        self._last_used = 0.0
        self._waiting = False
        self._lock = threading.Lock()

    @property
    def key(self) -> str:
        return self._model.key

    @property
    def dims(self) -> int:
        return self._model.dims

    def embed_images(self, images: Sequence[Image.Image]) -> Vectors:
        return self._model.embed_images(images)

    def embed_texts(self, texts: Sequence[str]) -> Vectors:
        try:
            return self._model.embed_texts(texts)
        finally:
            with self._lock:
                self._last_used = self._clock()
                if not self._waiting:
                    self._wait(self._seconds)

    def release_texts(self) -> None:
        self._model.release_texts()

    def _wait(self, seconds: float) -> None:
        """Set the timer (called with the lock held)."""
        timer = self._timer(seconds, self._ring)
        timer.daemon = True  # quitting the app doesn't wait for it
        timer.start()
        self._waiting = True

    def _ring(self) -> None:
        with self._lock:
            left = self._last_used + self._seconds - self._clock()
            if left > 0:
                self._wait(left)
                return
            self._waiting = False
        self._model.release_texts()
        log.info("No search for a while: the image model's memory is freed")
