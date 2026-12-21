"""The Crossmodal-3600 benchmark's steps, on three made-up photos in the same format as the real
files (the real photos and captions are downloaded at run time, never in the repo)."""

import json
from collections.abc import Sequence
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from deepsearch.eval import crossmodal
from deepsearch.eval.crossmodal import Photo, Vectors, load_photos, markdown, recall, score
from deepsearch.models.image_model import FakeImageEmbedder

COLOURS = {"aa01": ("red", "אדום", (220, 20, 20)), "bb02": ("green", "ירוק", (20, 200, 20))}
COLOURS["cc03"] = ("blue", "כחול", (20, 20, 220))
HEBREW_TO_ENGLISH = {f"תפוח {he}": f"an apple, {en}" for en, he, _ in COLOURS.values()}


def _folder(tmp_path: Path) -> Path:
    """captions.jsonl and images/, as ``download`` leaves them."""
    (tmp_path / "images").mkdir()
    lines: list[str] = []
    for key, (en, he, rgb) in COLOURS.items():
        Image.new("RGB", (64, 48), rgb).save(tmp_path / "images" / f"{key}.jpg")
        row = {
            "image/key": key,
            "image/locale": "en",
            "en": {"caption": [f"a {en} thing", "another caption"]},
            "he": {"caption": [f"תפוח {he}", "כיתוב אחר"]},
        }
        lines.append(json.dumps(row, ensure_ascii=False))
    (tmp_path / "captions.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return tmp_path


def test_load_photos_keeps_the_first_english_and_hebrew_captions(tmp_path: Path) -> None:
    folder = _folder(tmp_path)

    photos = load_photos(folder / "captions.jsonl")

    assert photos[0] == Photo("aa01", "a red thing", "תפוח אדום")
    assert [p.file for p in photos] == ["aa01.jpg", "bb02.jpg", "cc03.jpg"]
    assert [p.key for p in load_photos(folder / "captions.jsonl", limit=2)] == ["aa01", "bb02"]


def test_recall_counts_the_right_photo_in_the_top_k() -> None:
    photos = np.eye(3, dtype=np.float32)
    # Question 0 finds its photo first; question 1 second (photo 0 is closer); question 2 last.
    questions = np.array([[1, 0, 0], [0.9, 0.5, 0], [0.5, 0.4, 0.1]], dtype=np.float32)

    assert recall(questions, photos, ks=(1, 2, 3)) == {"R@1": 0.333, "R@2": 0.667, "R@3": 1.0}


def test_recall_counts_a_tie_against_the_right_photo() -> None:
    """A question that matches nothing (all scores equal) must not score as found."""
    photos = np.eye(3, dtype=np.float32)

    assert recall(np.zeros((3, 3), dtype=np.float32), photos, ks=(1, 3)) == {"R@1": 0.0, "R@3": 1.0}


def test_score_translates_the_hebrew_captions_and_finds_each_photo(tmp_path: Path) -> None:
    folder = _folder(tmp_path)
    photos = load_photos(folder / "captions.jsonl")

    result = score(
        photos,
        folder / "images",
        FakeImageEmbedder(),
        HEBREW_TO_ENGLISH.__getitem__,
        folder / "cache",
        budget_mb=50,
    )

    assert result["photos"] == 3
    assert result["english"] == {"R@1": 1.0, "R@5": 1.0, "R@10": 1.0}
    assert result["hebrew_translated"] == {"R@1": 1.0, "R@5": 1.0, "R@10": 1.0}
    # The fake reads no Hebrew colour names: as typed, nothing is found first.
    assert result["hebrew_as_typed"] == {"R@1": 0.0, "R@5": 1.0, "R@10": 1.0}
    assert "translate_median_s" in result


def test_a_second_run_goes_on_from_the_saved_vectors_and_translations(tmp_path: Path) -> None:
    folder = _folder(tmp_path)
    photos = load_photos(folder / "captions.jsonl")
    first = score(
        photos,
        folder / "images",
        FakeImageEmbedder(),
        HEBREW_TO_ENGLISH.__getitem__,
        folder / "cache",
        budget_mb=50,
    )

    def nothing_left_to_translate(text: str) -> str:
        raise AssertionError(f"translated again: {text}")

    model = FakeImageEmbedder()
    again = score(
        photos, folder / "images", model, nothing_left_to_translate, folder / "cache", budget_mb=50
    )

    assert model.images_embedded == 0
    assert {k: v for k, v in again.items() if k != "translate_median_s"} == {
        k: v for k, v in first.items() if k != "translate_median_s"
    }


def test_a_photo_block_is_saved_for_each_model(tmp_path: Path) -> None:
    folder = _folder(tmp_path)
    photos = load_photos(folder / "captions.jsonl")
    model = FakeImageEmbedder()
    crossmodal.photo_vectors(photos, folder / "images", model, folder / "cache", budget_mb=50)

    other = FakeImageEmbedder(name="another-model")
    crossmodal.photo_vectors(photos, folder / "images", other, folder / "cache", budget_mb=50)

    assert other.images_embedded == 3  # not the first model's vectors
    assert len(list((folder / "cache").glob("*.npy"))) == 2


def test_markdown_shows_the_three_question_sets() -> None:
    scores = {"R@1": 0.5, "R@5": 0.75, "R@10": 0.875}
    result: dict[str, object] = {"photos": 3600, "image_model": "m:1024"}
    result |= {"english": scores, "hebrew_translated": scores, "hebrew_as_typed": scores}

    text = markdown(result)

    assert "| Hebrew captions, translated (as shipped) | 0.500 | 0.750 | 0.875 |" in text
    assert "3600" in text


def test_download_does_nothing_when_the_files_are_there(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = _folder(tmp_path)

    def no_network(url: str, path: Path) -> Path:
        raise AssertionError(f"downloaded {url}")

    monkeypatch.setattr(crossmodal, "_fetch", no_network)

    crossmodal.download(folder)


def test_captions_go_to_the_image_model_in_small_batches(tmp_path: Path) -> None:
    """All 3,600 at once ran a GitHub runner out of memory."""
    sizes: list[int] = []

    class Counting(FakeImageEmbedder):
        def embed_texts(self, texts: Sequence[str]) -> Vectors:
            sizes.append(len(texts))
            return super().embed_texts(texts)

    texts = [f"a red thing {i}" for i in range(crossmodal.TEXT_BATCH * 2 + 5)]

    vectors = crossmodal.text_vectors(Counting(), texts)

    assert sizes == [crossmodal.TEXT_BATCH, crossmodal.TEXT_BATCH, 5]
    assert vectors.shape == (len(texts), 8)


def test_prepare_saves_the_slow_part_so_scoring_needs_neither_photos_nor_translator(
    tmp_path: Path,
) -> None:
    folder = _folder(tmp_path)
    photos = load_photos(folder / "captions.jsonl")
    crossmodal.prepare(
        photos,
        folder / "images",
        FakeImageEmbedder(),
        HEBREW_TO_ENGLISH.__getitem__,
        folder / "cache",
        budget_mb=50,
    )
    for photo in (folder / "images").iterdir():
        photo.unlink()

    def no_translator(text: str) -> str:
        raise AssertionError(text)

    result = score(
        photos,
        folder / "images",
        FakeImageEmbedder(),
        no_translator,
        folder / "cache",
        budget_mb=50,
    )

    assert result["hebrew_translated"] == {"R@1": 1.0, "R@5": 1.0, "R@10": 1.0}
