"""Photos found by what they show (Phase 10): the photo pass (ingest/photos.py), photo search and
the merge into one list (search/photos.py, search/factory.py). FakeImageEmbedder: a photo's
vector is its colour, and "red" finds the red photos."""

import sqlite3
from collections.abc import Iterator, Sequence
from pathlib import Path

import pytest
from PIL import Image

from deepsearch.core.config import ImageSettings, Settings, StorageSettings, VectorIndexSettings
from deepsearch.ingest import photos
from deepsearch.ingest.extract.image import LoadedImage, UnreadableNowError, load_image
from deepsearch.ingest.photos import IMAGE_MODEL_KEY, PhotoReport, embed_photos
from deepsearch.ingest.pipeline import IndexingStopped, index_folders
from deepsearch.models.embedder import Vectors
from deepsearch.models.fake import FakeEmbedder
from deepsearch.models.image_model import FakeImageEmbedder
from deepsearch.models.registry import ModelError
from deepsearch.models.translator import FakeTranslator
from deepsearch.search import factory, trust
from deepsearch.search.hybrid import MEANING, PHOTO, WORDS
from deepsearch.search.photos import PhotoSearch, blend
from deepsearch.search.results import FileHit
from deepsearch.store import maintenance
from deepsearch.store.db import connect, get_meta, set_meta
from deepsearch.store.vectors import image_index_path, load_index

RED = (220, 20, 20)
GREEN = (20, 200, 30)
BLUE = (20, 30, 220)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    folder = tmp_path / "תמונות"  # Hebrew folder name: paths must not assume English
    photo(folder / "Trips" / "IMG_0001.jpg", RED)
    photo(folder / "Trips" / "IMG_0002.png", GREEN)
    photo(folder / "Home" / "IMG_0003.webp", BLUE)
    (folder / "notes.txt").write_text("a shopping list: bread, milk", encoding="utf-8")
    return folder


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    data = tmp_path / "data"
    return Settings(
        storage=StorageSettings(db_path=data / "index.db", vectors_path=data / "vectors.index"),
        vector_index=VectorIndexSettings(kind="exact"),
        images=ImageSettings(min_similarity=0.5),
    )


@pytest.fixture
def conn(settings: Settings) -> Iterator[sqlite3.Connection]:
    connection = connect(settings.storage.db_path)
    yield connection
    connection.close()


def photo(path: Path, colour: tuple[int, int, int], size: tuple[int, int] = (64, 48)) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, colour).save(path)


def index(
    root: Path, conn: sqlite3.Connection, settings: Settings, model: FakeImageEmbedder | None
) -> PhotoReport | None:
    report = index_folders(
        [root],
        conn=conn,
        embedder=FakeEmbedder(),
        settings=settings,
        image_model=model,
        first_folders=(),
    )
    return report.photos


def stored(settings: Settings, model: FakeImageEmbedder) -> set[int]:
    path = image_index_path(settings.storage.vectors_path)
    found = load_index(path, dims=model.dims, settings=photos.index_settings(settings))
    return set(found.chunk_ids())


def photo_chunks(conn: sqlite3.Connection) -> set[int]:
    rows = conn.execute("SELECT id FROM chunks WHERE locator_kind = 'image'").fetchall()
    return {int(row[0]) for row in rows}


def failures(conn: sqlite3.Connection) -> int:
    return int(conn.execute("SELECT COUNT(*) FROM image_failures").fetchone()[0])


def names(hits: Sequence[FileHit]) -> list[str]:
    return [Path(hit.path).name for hit in hits]


def search(
    conn: sqlite3.Connection,
    settings: Settings,
    model: FakeImageEmbedder,
    translator: FakeTranslator | None = None,
) -> PhotoSearch:
    translate = translator.translate if translator is not None else None
    return PhotoSearch(conn, settings, model, translate)


def with_images(settings: Settings, **changes: object) -> Settings:
    images = settings.images.model_copy(update=changes)
    return settings.model_copy(update={"images": images})


# --- the photo pass ------------------------------------------------------------------------------


def test_every_photo_gets_a_vector_once(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    model = FakeImageEmbedder()

    first = index(root, conn, settings, model)
    second = index(root, conn, settings, model)

    assert first is not None and second is not None
    assert (first.embedded, first.failed, first.waiting) == (3, 0, 0)
    assert stored(settings, model) == photo_chunks(conn)
    assert (second.embedded, second.saves) == (0, 0)  # nothing to do: the file isn't rewritten
    assert model.images_embedded == 3
    assert get_meta(conn, IMAGE_MODEL_KEY) == model.key


def test_photos_are_recorded_as_images(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    index(root, conn, settings, FakeImageEmbedder())

    rows = conn.execute("SELECT ext, category FROM files ORDER BY ext").fetchall()

    assert [tuple(row) for row in rows] == [
        ("jpg", "image"),
        ("png", "image"),
        ("txt", "document"),
        ("webp", "image"),
    ]


def test_without_an_image_model_photos_have_no_vectors(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    assert index(root, conn, settings, None) is None
    assert not image_index_path(settings.storage.vectors_path).exists()
    assert len(photo_chunks(conn)) == 3  # still found by name and folder


def test_copies_of_one_photo_are_embedded_once(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    copy = root / "Backup" / "IMG_0001.jpg"
    copy.parent.mkdir()
    copy.write_bytes((root / "Trips" / "IMG_0001.jpg").read_bytes())
    model = FakeImageEmbedder()

    report = index(root, conn, settings, model)

    assert report is not None and report.embedded == 3
    assert model.images_embedded == 3


def test_a_changed_photo_gets_a_new_vector_and_a_deleted_one_loses_it(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    model = FakeImageEmbedder()
    index(root, conn, settings, model)
    photo(root / "Trips" / "IMG_0001.jpg", BLUE, size=(80, 60))  # another photo, same name
    (root / "Home" / "IMG_0003.webp").unlink()

    report = index(root, conn, settings, model)

    assert report is not None
    assert (report.embedded, report.removed) == (1, 2)
    assert stored(settings, model) == photo_chunks(conn)
    assert len(photo_chunks(conn)) == 2


def test_a_photo_too_large_to_decode_is_recorded_and_not_tried_again(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    """Over the decode budget: the name is indexed (only the header is read), the pixels are
    recorded as failed, so every run doesn't decode it again."""
    settings = with_images(settings, decode_budget_mb=1)
    photo(root / "Scans" / "huge.png", RED, size=(1000, 500))  # 1000 x 500 x 8 bytes > 1 MB
    model = FakeImageEmbedder()

    first = index(root, conn, settings, model)
    second = index(root, conn, settings, model)

    assert first is not None and second is not None
    assert (first.embedded, first.failed) == (3, 1)
    assert (second.embedded, second.failed) == (0, 0)
    (error,) = conn.execute("SELECT error FROM image_failures").fetchone()
    assert "images.decode_budget_mb" in error
    (root / "Scans" / "huge.png").unlink()
    index(root, conn, settings, model)
    assert failures(conn) == 0  # the record goes with the photo's chunk


def test_a_photo_that_cant_be_opened_now_is_tried_at_the_next_run(
    root: Path, conn: sqlite3.Connection, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = load_image

    def locked(path: Path, *, max_side: int, budget_bytes: int) -> LoadedImage:
        if path.name == "IMG_0002.png":
            raise UnreadableNowError("Can't read the file: locked")
        return real(path, max_side=max_side, budget_bytes=budget_bytes)

    model = FakeImageEmbedder()
    monkeypatch.setattr(photos, "load_image", locked)
    first = index(root, conn, settings, model)
    monkeypatch.setattr(photos, "load_image", real)
    second = index(root, conn, settings, model)

    assert first is not None and second is not None
    assert (first.embedded, first.waiting, first.failed) == (2, 1, 0)
    assert (second.embedded, second.waiting) == (1, 0)
    assert failures(conn) == 0


def test_another_image_model_embeds_every_photo_again(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    index(root, conn, with_images(settings, decode_budget_mb=1), FakeImageEmbedder())
    photo(root / "Scans" / "huge.png", RED, size=(1000, 500))
    index(root, conn, with_images(settings, decode_budget_mb=1), FakeImageEmbedder())
    assert failures(conn) == 1
    other = FakeImageEmbedder(dims=12, name="another-model")

    report = index(root, conn, settings, other)

    assert report is not None and report.embedded == 4  # the large one is tried again too
    assert get_meta(conn, IMAGE_MODEL_KEY) == other.key
    assert stored(settings, other) == photo_chunks(conn)
    assert failures(conn) == 0


def test_a_stop_keeps_the_photos_done_so_far(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    index(root, conn, settings, None)
    model = FakeImageEmbedder()

    report = embed_photos(conn, settings, model, should_stop=lambda: model.images_embedded >= 1)

    assert report.stopped
    assert (report.embedded, report.waiting, report.saves) == (1, 2, 1)
    assert len(stored(settings, model)) == 1


def test_a_stop_in_the_photo_pass_stops_the_run(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    model = FakeImageEmbedder()
    with pytest.raises(IndexingStopped):
        index_folders(
            [root],
            conn=conn,
            embedder=FakeEmbedder(),
            settings=settings,
            image_model=model,
            first_folders=(),
            should_stop=lambda: model.images_embedded >= 1,
        )
    assert len(stored(settings, model)) == 1


def test_a_model_that_cant_load_leaves_the_photos_for_the_next_run(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    class Offline(FakeImageEmbedder):
        def embed_images(self, images: Sequence[Image.Image]) -> Vectors:
            raise ModelError("no network for the first download")

    report = index(root, conn, settings, Offline())
    later = index(root, conn, settings, FakeImageEmbedder())

    assert report is not None and later is not None
    assert report.model_problem is not None
    assert (report.embedded, report.waiting) == (0, 3)
    assert later.embedded == 3


def test_deleting_and_moving_an_index_take_the_photo_vectors_along(
    root: Path, conn: sqlite3.Connection, settings: Settings, tmp_path: Path
) -> None:
    index(root, conn, settings, FakeImageEmbedder())
    conn.close()
    db, vectors = settings.storage.db_path, settings.storage.vectors_path
    new_db, new_vectors = tmp_path / "moved" / "index.db", tmp_path / "moved" / "vectors.index"

    maintenance.move_index(db, vectors, new_db, new_vectors)
    assert image_index_path(new_vectors).exists()
    assert not image_index_path(vectors).exists()
    deleted = maintenance.delete_index_files(new_db, new_vectors)

    assert image_index_path(new_vectors) in deleted
    assert not image_index_path(new_vectors).exists()


# --- photo search --------------------------------------------------------------------------------


def test_a_photo_is_found_by_what_it_shows(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    model = FakeImageEmbedder()
    index(root, conn, settings, model)

    hits = search(conn, settings, model).search("a red car")

    assert names(hits) == ["IMG_0001.jpg"]
    assert hits[0].matched_by == (PHOTO,)
    assert hits[0].score > 0.9


def test_photos_below_the_threshold_are_not_found(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    """Nothing shows an elephant: the model's best guess is not a result."""
    model = FakeImageEmbedder()
    index(root, conn, settings, model)

    assert search(conn, settings, model).search("an elephant at the zoo") == []


def test_a_hebrew_query_is_translated_for_the_photos(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    model = FakeImageEmbedder()
    index(root, conn, settings, model)
    translator = FakeTranslator({"כחול": "blue"})

    hebrew = search(conn, settings, model, translator).search("כחול")
    english = search(conn, settings, model, translator).search("blue")

    assert names(hebrew) == names(english) == ["IMG_0003.webp"]
    assert translator.calls == ["כחול"]  # the English query isn't translated
    assert model.texts_embedded == ["blue", "blue"]


def test_without_a_ready_translator_the_query_is_used_as_it_is(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    model = FakeImageEmbedder()
    index(root, conn, settings, model)
    translator = FakeTranslator({"כחול": "blue"})

    not_ready = PhotoSearch(conn, settings, model, lambda _: None).search("כחול")
    off = search(conn, with_images(settings, translate_hebrew=False), model, translator)

    assert not_ready == off.search("כחול") == []
    assert translator.calls == []
    assert model.texts_embedded == ["כחול", "כחול"]


def test_photo_search_reads_the_vectors_again_after_indexing(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    model = FakeImageEmbedder()
    index(root, conn, settings, model)
    photo_search = search(conn, settings, model)
    assert names(photo_search.search("green")) == ["IMG_0002.png"]

    photo(root / "Garden" / "IMG_0004.jpg", (30, 210, 40), size=(70, 50))
    index(root, conn, settings, model)

    assert sorted(names(photo_search.search("green"))) == ["IMG_0002.png", "IMG_0004.jpg"]


def test_no_photo_search_before_indexing_or_with_another_models_vectors(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    model = FakeImageEmbedder()
    assert search(conn, settings, model).search("red") == []  # nothing indexed yet
    index(root, conn, settings, model)
    set_meta(conn, IMAGE_MODEL_KEY, "another-model:8")

    assert search(conn, settings, model).search("red") == []
    assert model.texts_embedded == []  # the model isn't run for nothing


def test_photo_search_refuses_a_top_under_one(conn: sqlite3.Connection, settings: Settings) -> None:
    with pytest.raises(ValueError, match="top"):
        search(conn, settings, FakeImageEmbedder()).search("red", top=0)


# --- one list ------------------------------------------------------------------------------------


def hit(path: str, score: float, *by: str) -> FileHit:
    return FileHit(
        path=path,
        score=score,
        chunk_id=1,
        locator_kind="page",
        locator_start=1,
        locator_end=1,
        text="",
        matched_by=by,
    )


def test_blend_merges_by_rank_and_adds_both_lists_for_a_file_in_both() -> None:
    base = [hit("a.pdf", 0.9, MEANING), hit("b.jpg", 0.8, WORDS), hit("c.txt", 0.1, MEANING)]
    found = [hit("d.jpg", 0.2, PHOTO), hit("b.jpg", 0.15, PHOTO)]

    merged = blend(base, found, top=10)

    assert [h.path for h in merged] == ["b.jpg", "a.pdf", "d.jpg", "c.txt"]
    assert merged[0].matched_by == (WORDS, PHOTO)
    assert merged[0].score == pytest.approx(1 / 62 + 1 / 62)
    assert merged[2].matched_by == (PHOTO,)


def test_blend_without_photos_keeps_the_order_and_scores() -> None:
    base = [hit("a.pdf", 0.9, MEANING), hit("b.txt", 0.5, WORDS)]

    assert blend(base, [], top=1) == base[:1]


def test_the_configured_search_finds_photos_and_documents_in_one_list(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    model = FakeImageEmbedder()
    index(root, conn, settings, model)

    searcher = factory.open_search(conn, settings, FakeEmbedder(), image_model=model)
    found = factory.ranked(searcher, "red shopping list", 10)

    assert isinstance(searcher, factory.WithPhotos)
    assert names(found.lists[PHOTO]) == ["IMG_0001.jpg"]
    assert {"IMG_0001.jpg", "notes.txt"} <= set(names(found.hits))
    assert factory.vector_index_kind(searcher) == "exact"


def test_photo_search_off_leaves_the_search_as_it_was(
    conn: sqlite3.Connection, settings: Settings
) -> None:
    off = with_images(settings, search=False)

    searcher = factory.open_search(conn, off, FakeEmbedder(), image_model=FakeImageEmbedder())

    assert not isinstance(searcher, factory.WithPhotos)


def test_a_photo_found_keeps_the_results_that_the_no_answer_rule_would_hide() -> None:
    """A query word in no file and a weak meaning match hide everything, unless a photo was
    found: a photo's own text is too short for the meaning cut-off."""
    rule = trust.NoAnswerRule(max_meaning=0.33)
    weak: dict[str, list[FileHit]] = {MEANING: [hit("a.jpg", 0.2, MEANING)], WORDS: []}
    with_photo = {**weak, PHOTO: [hit("a.jpg", 0.12, PHOTO)]}

    assert rule.hides(trust.signals(weak, coverage=0.5))
    assert not rule.hides(trust.signals(with_photo, coverage=0.5))
    assert trust.signals(with_photo, coverage=0.5).top_photo == pytest.approx(0.12)


def test_the_photo_threshold_must_be_a_similarity() -> None:
    with pytest.raises(ValueError):
        ImageSettings(min_similarity=2)
