"""Which models in the shared cache are DeepSearch's, and which of those are old
(models/installed.py). The cache is made up: the real one is never read."""

from pathlib import Path

import pytest
from huggingface_hub import constants
from model_cache import add_model

from deepsearch.core.config import ModelSettings, RerankSettings, SearchSettings, Settings
from deepsearch.models import installed
from deepsearch.models.image_model import DEFAULT_IMAGE_MODEL, get_image_model
from deepsearch.models.installed import Version
from deepsearch.models.registry import get_model

ARCTIC = "Snowflake/snowflake-arctic-embed-l-v2.0"
SMALL = "intfloat/multilingual-e5-small"
OTHER_VERSION = "f" * 40


@pytest.fixture
def cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    cache = tmp_path / "hub"
    cache.mkdir()
    monkeypatch.setattr(constants, "HF_HUB_CACHE", str(cache))
    return cache


def add(cache: Path, name: str, size: int = 100) -> None:
    add_model(cache, name, get_model(name).revision, {"model.onnx": b"0" * size})


def names(models: list[installed.Installed]) -> list[str]:
    return [model.name for model in models]


def test_the_chosen_model_is_in_use_and_another_of_ours_is_old(cache: Path) -> None:
    add(cache, ARCTIC, 300)
    add(cache, SMALL, 200)

    found = installed.find(Settings())

    assert names(found.used) == [ARCTIC] and found.used_size == 300
    assert names(found.old) == [SMALL] and found.old_size == 200


def test_the_settings_decide_which_one_is_old(cache: Path) -> None:
    add(cache, ARCTIC)
    add(cache, SMALL)

    found = installed.find(Settings(models=ModelSettings(embedder=SMALL)))

    assert names(found.used) == [SMALL]
    assert names(found.old) == [ARCTIC]


def test_other_programs_models_are_never_listed(cache: Path) -> None:
    add_model(cache, "someone/another-model", OTHER_VERSION, {"model.onnx": b"1" * 100})
    add_model(cache, SMALL, OTHER_VERSION, {"model.onnx": b"2" * 100})  # ours, not our version

    found = installed.find(Settings())

    assert found.used == [] and found.old == []


def test_photo_search_switched_off_keeps_its_model(cache: Path) -> None:
    spec = get_image_model(DEFAULT_IMAGE_MODEL)
    add_model(cache, spec.name, spec.revision, {"vision.onnx": b"0" * 100})
    settings = Settings()
    off = settings.model_copy(
        update={"images": settings.images.model_copy(update={"search": False})}
    )

    assert names(installed.find(off).used) == [spec.name]


def test_a_reranker_and_the_lemma_model_count_only_while_they_are_on() -> None:
    reranker = RerankSettings().model

    assert not installed.in_use(Settings()) & {reranker, installed.LEMMAS.name}
    on = Settings(
        rerank=RerankSettings(enabled=True), search=SearchSettings(hebrew_prefixes="model")
    )
    assert {reranker, installed.LEMMAS.name} <= installed.in_use(on)


def test_the_version_a_release_replaced_is_old(
    cache: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = Version(ARCTIC, OTHER_VERSION)
    monkeypatch.setattr(installed, "RETIRED", {before: "Text search"})
    add(cache, ARCTIC)
    add_model(cache, *before, {"model.onnx": b"3" * 50})

    found = installed.find(Settings())

    assert [model.revision for model in found.used] == [get_model(ARCTIC).revision]
    assert [model.revision for model in found.old] == [OTHER_VERSION]


def test_every_model_the_default_settings_use_is_known() -> None:
    assert installed.in_use(Settings()) <= {version.name for version in installed.known()}


def test_without_a_cache_there_are_no_models(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(constants, "HF_HUB_CACHE", str(tmp_path / "missing"))

    assert installed.find(Settings()) == installed.Models([], [])


# --- removing the old ones -----------------------------------------------------------------------


def test_removing_old_models_leaves_the_used_one_and_other_programs(cache: Path) -> None:
    theirs = {
        add_model(cache, "someone/another-model", OTHER_VERSION, {"model.onnx": b"1" * 100}),
        add_model(cache, SMALL, OTHER_VERSION, {"model.onnx": b"2" * 100}),  # not our version
    }
    add(cache, ARCTIC, 300)
    add(cache, SMALL, 200)

    removed, freed = installed.remove_old(Settings())

    assert names(removed) == [SMALL] and freed == 200
    assert names(installed.find(Settings()).used) == [ARCTIC]
    assert installed.find(Settings()).old == []
    for snapshot in theirs:
        assert (snapshot / "model.onnx").stat().st_size == 100


def test_with_no_old_models_nothing_is_deleted(cache: Path) -> None:
    add(cache, ARCTIC)
    theirs = add_model(cache, "someone/another-model", OTHER_VERSION, {"model.onnx": b"1"})

    assert installed.remove_old(Settings()) == ([], 0)
    assert theirs.exists() and names(installed.find(Settings()).used) == [ARCTIC]
