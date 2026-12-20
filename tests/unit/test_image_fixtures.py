"""The fixture photos and the image questions (ROADMAP Phase 10).

The photos are public domain or CC0, from Wikimedia Commons; ``sources.json`` records each one's
page and licence. These checks keep it that way: a photo can't be added without its source, and
the English and Hebrew questions stay pairs (the same need, the same answers), so the two
languages can be compared question by question.
"""

import json
from pathlib import Path

from PIL import Image

from deepsearch.eval.queries import load_queries

REPO = Path(__file__).parents[2]
IMAGES = REPO / "tests" / "fixtures" / "images"
PHOTOS = IMAGES / "photos"
SOURCES = IMAGES / "sources.json"
QUERIES = REPO / "eval" / "queries"
FREE_LICENCES = {"CC0", "Public domain"}


def sources() -> list[dict[str, str]]:
    return json.loads(SOURCES.read_text(encoding="utf-8"))


def photo_files() -> set[str]:
    return {path.relative_to(IMAGES).as_posix() for path in PHOTOS.rglob("*") if path.is_file()}


def test_every_photo_has_a_recorded_source_and_every_source_a_photo() -> None:
    recorded = [entry["path"] for entry in sources()]
    assert len(recorded) == len(set(recorded))
    assert set(recorded) == photo_files()


def test_every_photo_is_public_domain_or_cc0_from_wikimedia_commons() -> None:
    for entry in sources():
        assert entry["license"] in FREE_LICENCES, entry["path"]
        assert entry["source"].startswith("https://commons.wikimedia.org/wiki/File:"), entry["path"]
        assert entry["subject"], entry["path"]


def test_the_photos_are_small_and_carry_no_metadata() -> None:
    for name in photo_files():
        with Image.open(IMAGES / name) as image:
            assert max(image.size) <= 512, name
            assert not image.getexif(), name  # no camera, place or date details


def test_the_set_has_each_format_the_extractor_reads() -> None:
    assert {Path(name).suffix for name in photo_files()} == {".jpg", ".png", ".webp"}


def test_the_image_questions_point_at_real_photos() -> None:
    for lang in ("en", "he"):
        queries = load_queries(QUERIES / f"images-{lang}.jsonl", corpus=PHOTOS)
        assert {query.lang for query in queries} == {lang}
        assert {query.type for query in queries} == {"image", "no_answer"}


def test_the_english_and_hebrew_image_questions_are_pairs() -> None:
    english = load_queries(QUERIES / "images-en.jsonl", corpus=PHOTOS)
    hebrew = load_queries(QUERIES / "images-he.jsonl", corpus=PHOTOS)
    assert len(english) == len(hebrew)
    for en, he in zip(english, hebrew, strict=True):
        assert dict(en.relevant) == dict(he.relevant), (en.id, he.id)


def test_every_photo_is_the_answer_to_some_question() -> None:
    answers = {
        f"photos/{path}"
        for query in load_queries(QUERIES / "images-en.jsonl", corpus=PHOTOS)
        for path, grade in query.relevant.items()
        if grade == 2
    }
    assert answers == photo_files()
