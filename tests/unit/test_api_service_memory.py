"""The app frees the image model when nobody searches (``images.unload_minutes``)."""

import time
from pathlib import Path

import pytest

from deepsearch.api.service import SearchService
from deepsearch.core.config import ImageSettings, Settings, StorageSettings
from deepsearch.models.image_model import FakeImageEmbedder
from deepsearch.store.vectors import image_index_path


class Model(FakeImageEmbedder):
    def __init__(self) -> None:
        super().__init__()
        self.freed = 0

    def release_texts(self) -> None:
        self.freed += 1


def started(folder: Path, model: Model, minutes: float) -> None:
    """The app's start: the model is loaded ahead of the first search."""
    vectors = folder / "vectors.usearch"
    image_index_path(vectors).write_bytes(b"photos were indexed")
    settings = Settings(
        storage=StorageSettings(db_path=folder / "index.db", vectors_path=vectors),
        images=ImageSettings(unload_minutes=minutes),
    )
    loading = SearchService(settings, None, image_model=model).warm_up()
    assert loading is not None
    loading.join(10)
    assert model.texts_embedded == ["photo"]


def test_an_app_nobody_searches_in_frees_the_model(tmp_path: Path) -> None:
    model = Model()
    started(tmp_path, model, minutes=0.05 / 60)
    deadline = time.monotonic() + 10
    while not model.freed and time.monotonic() < deadline:
        time.sleep(0.01)
    assert model.freed == 1


@pytest.mark.parametrize("minutes", [0, 10])
def test_it_stays_loaded_until_then_and_with_0_always(tmp_path: Path, minutes: float) -> None:
    model = Model()
    started(tmp_path, model, minutes)
    time.sleep(0.2)
    assert model.freed == 0
