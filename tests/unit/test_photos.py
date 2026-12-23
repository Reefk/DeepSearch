"""Photos found by what they show (Phase 10): the photo pass (ingest/photos.py), photo search and
the merge into one list (search/photos.py, search/factory.py). FakeImageEmbedder: a photo's
vector is its colour, and "red" finds the red photos."""

import io
import sqlite3
from collections.abc import Iterator, Sequence
from pathlib import Path

import pytest
from PIL import Image

from deepsearch.api.schemas import SearchRequest
from deepsearch.api.service import SearchService
from deepsearch.core.config import ImageSettings, Settings, StorageSettings, VectorIndexSettings
from deepsearch.ingest import photos
from deepsearch.ingest.extract import ExtractionError
from deepsearch.ingest.extract.image import LoadedImage, UnreadableNowError, load_image
from deepsearch.ingest.photos import IMAGE_MODEL_KEY, PhotoReport, photo_pass
from deepsearch.ingest.pipeline import IndexingStopped, index_folders
from deepsearch.models.embedder import Passage, Vectors
from deepsearch.models.fake import FakeEmbedder
from deepsearch.models.image_model import FakeImageEmbedder
from deepsearch.models.registry import ModelError
from deepsearch.models.translator import FakeTranslator
from deepsearch.search import factory, trust
from deepsearch.search.hybrid import MEANING, PHOTO, WORDS
from deepsearch.search.photo_folders import split
from deepsearch.search.photos import RETRY_SECONDS, PhotoSearch, blend
from deepsearch.search.results import FileHit
from deepsearch.store import maintenance, share, thumbnails
from deepsearch.store.db import connect, get_meta, set_meta
from deepsearch.store.filters import FileFilter, scope_of
from deepsearch.store.vectors import image_index_path, load_index

HEIC = Path(__file__).parents[1] / "fixtures" / "heic"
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


def test_without_an_image_model_photos_get_thumbnails_but_no_vectors(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    report = index(root, conn, settings, None)

    assert report is not None
    assert (report.embedded, report.thumbnails) == (0, 3)
    assert not image_index_path(settings.storage.vectors_path).exists()
    assert len(photo_chunks(conn)) == 3  # still found by name and folder


def test_without_a_model_or_thumbnails_the_photo_pass_doesnt_run(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    assert index(root, conn, with_images(settings, thumbnails_mb=0), None) is None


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


def test_a_photo_whose_first_copy_is_gone_is_read_from_another(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    """A folder moved during the run: the index still has the old paths, before the new ones."""
    copy = root / "Backup" / "IMG_0001.jpg"
    copy.parent.mkdir()
    copy.write_bytes((root / "Trips" / "IMG_0001.jpg").read_bytes())
    index(root, conn, with_images(settings, thumbnails_mb=0), None)
    first = conn.execute(
        "SELECT path FROM files WHERE path LIKE '%IMG_0001.jpg' ORDER BY id LIMIT 1"
    ).fetchone()[0]
    Path(first).unlink()

    report = photo_pass(conn, settings, FakeImageEmbedder())

    assert (report.embedded, report.thumbnails, report.waiting) == (3, 3, 0)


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


def broken_png(path: Path) -> None:
    """A PNG whose header is fine and whose second block of pixels has a damaged name."""
    path.parent.mkdir(parents=True, exist_ok=True)
    data = io.BytesIO()
    Image.effect_noise((400, 400), 90).convert("RGB").save(data, "PNG")
    first = data.getvalue().index(b"IDAT")
    second = data.getvalue().index(b"IDAT", first + 4)
    path.write_bytes(data.getvalue()[:second] + b"\x9e\x9e\x9e\xaa" + data.getvalue()[second + 4 :])


def test_a_damaged_png_is_recorded_and_the_other_photos_go_on(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    broken_png(root / "A first" / "broken.png")
    with pytest.raises(ExtractionError, match="Damaged image"):
        load_image(root / "A first" / "broken.png", max_side=256, budget_bytes=2**30)

    report = index(root, conn, settings, FakeImageEmbedder())

    assert report is not None
    assert (report.embedded, report.failed) == (3, 1)
    assert failures(conn) == 1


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

    report = photo_pass(conn, settings, model, should_stop=lambda: model.images_embedded >= 1)

    assert report.stopped
    assert (report.embedded, report.waiting, report.saves) == (1, 2, 1)
    assert len(stored(settings, model)) == 1
    assert share.read(conn, scans=False, photos=True) == share.Share(2, 4)  # the bar: 2 photos wait

    photo_pass(conn, settings, model, should_stop=lambda: False)
    assert share.read(conn, scans=False, photos=True) == share.Share(4, 4)


def test_thumbnails_are_made_before_the_slow_embedding(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    """v0.11.1: thousands of new photos had no picture until every file was embedded."""
    seen: list[int] = []

    class Watching(FakeEmbedder):
        def embed_documents(self, passages: Sequence[Passage]) -> Vectors:
            seen.append(len(thumbnails.made(conn)))
            return super().embed_documents(passages)

    report = index_folders(
        [root],
        conn=conn,
        embedder=Watching(),
        settings=settings,
        image_model=FakeImageEmbedder(),
        first_folders=(),
    )

    assert seen and min(seen) == 3
    assert report.photos is not None
    assert (report.photos.thumbnails, report.photos.embedded) == (3, 3)  # counted once


def test_heic_photos_kept_by_name_are_read_after_the_update(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    """An index made before v0.11.1 holds HEIC photos by name only; the next check reads them."""
    (root / "Trips" / "IMG_0004.heic").write_bytes((HEIC / "plain.heic").read_bytes())
    before = settings.model_copy(
        update={"index": settings.index.model_copy(update={"extensions": ["jpg", "png", "webp"]})}
    )
    model = FakeImageEmbedder()
    index(root, conn, before, model)
    assert len(stored(settings, model)) == 3

    report = index(root, conn, settings, model)

    assert report is not None
    assert (report.thumbnails, report.embedded) == (1, 1)
    row = conn.execute("SELECT category, status FROM files WHERE ext = 'heic'").fetchone()
    assert tuple(row) == ("image", "indexed")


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


def test_only_photos_in_the_scope_are_found(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    model = FakeImageEmbedder()
    index(root, conn, settings, model)
    searcher = PhotoSearch(conn, with_images(settings, min_similarity=-1.0), model)

    everything = searcher.search("red", 10)
    png = searcher.search("red", 10, scope=scope_of(conn, FileFilter(ext=("png",))))
    none = searcher.search("red", 10, scope=scope_of(conn, FileFilter(ext=("pdf",))))

    assert len(everything) == 3
    assert [hit.path for hit in png] == [h.path for h in everything if h.path.endswith(".png")]
    assert none == []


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


def test_photo_search_says_what_it_searched_for_when_it_translated(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    model = FakeImageEmbedder()
    index(root, conn, settings, model)
    photos = search(conn, settings, model, FakeTranslator({"אדום": "red"}))

    hebrew, english = photos.find("אדום"), photos.find("red")

    assert (names(hebrew.hits), hebrew.searched_as) == (["IMG_0001.jpg"], "red")
    assert (names(english.hits), english.searched_as) == (["IMG_0001.jpg"], None)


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


def test_blend_keeps_the_first_files_first_and_the_scores_going_down() -> None:
    """A photo the other search found too adds both its ranks, and without ``keep`` it would
    pass the first documents (ADR-008 amendment of 2026-12-21)."""
    base = [
        hit("a.pdf", 0.9, MEANING),
        hit("b.txt", 0.8, MEANING),
        hit("c.txt", 0.7, WORDS),
        hit("d.jpg", 0.6, WORDS),
    ]
    found = [hit("d.jpg", 0.3, PHOTO), hit("e.jpg", 0.2, PHOTO)]

    merged = blend(base, found, top=10, keep=3)

    assert names(blend(base, found, top=10))[0] == "d.jpg"
    assert names(merged) == ["a.pdf", "b.txt", "c.txt", "d.jpg", "e.jpg"]
    assert merged[3].matched_by == (WORDS, PHOTO)
    assert merged[3].score == pytest.approx(1 / 64 + 1 / 64)  # the photo's rank counts from 4
    scores = [h.score for h in merged]
    assert scores == sorted(scores, reverse=True)


def test_in_the_results_of_all_types_only_close_photos_join(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    model = FakeImageEmbedder()
    loose = with_images(settings, min_similarity=0.0, list_min_similarity=0.5)
    index(root, conn, loose, model)
    searcher = factory.open_search(conn, loose, FakeEmbedder(), image_model=model)

    everything = factory.ranked(searcher, "red", 10)
    photos_only = factory.ranked(searcher, "red", 10, photos_wanted=True)

    assert names(everything.lists[PHOTO]) == ["IMG_0001.jpg"]  # the others score ~0.1
    assert names([h for h in everything.hits if PHOTO in h.matched_by]) == ["IMG_0001.jpg"]
    assert set(names(photos_only.lists[PHOTO])) == {"IMG_0001.jpg", "IMG_0002.png", "IMG_0003.webp"}


def test_when_the_documents_clearly_match_the_first_ones_stay_first(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    model = FakeImageEmbedder()
    index(root, conn, settings, model)
    text = factory.open_search(conn, settings, FakeEmbedder())
    query = "red shopping list"
    documents = factory.ranked(text, query, 10).hits

    sure = factory.WithPhotos(text, search(conn, settings, model), keep=1, sure=-1.0)
    never = factory.WithPhotos(text, search(conn, settings, model), keep=1, sure=None)

    assert names(documents)[0] == "notes.txt"
    assert names(sure.search(query))[:2] == ["notes.txt", "IMG_0001.jpg"]
    assert names(never.search(query))[0] == "IMG_0001.jpg"  # tied with notes.txt, first by path


def test_the_documents_sure_score_is_per_model() -> None:
    assert trust.sure_for("Snowflake/snowflake-arctic-embed-l-v2.0", 512) == 0.28
    assert trust.sure_for("Snowflake/snowflake-arctic-embed-l-v2.0", 256) is None
    assert trust.sure_for("some/new-model", 512) is None


def test_the_images_filter_shows_every_photo_found(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    model = FakeImageEmbedder()
    loose = with_images(settings, min_similarity=0.0, list_min_similarity=0.5)
    index(root, conn, loose, model)
    service = SearchService(loose, FakeEmbedder(), image_model=model)
    try:
        everything = service.search(SearchRequest(query="red", top=10))
        pictures = service.search(SearchRequest(query="red", top=10, types=["jpg", "png", "webp"]))
    finally:
        service.close()

    def pictured(results: Sequence[object]) -> set[str]:
        return {Path(r.path).name for r in results if PHOTO in r.matched_by}  # type: ignore[attr-defined]

    assert pictured(everything.results) == {"IMG_0001.jpg"}
    assert pictured(pictures.results) == {"IMG_0001.jpg", "IMG_0002.png", "IMG_0003.webp"}


# --- a folder's name and what to see in it (search/photo_folders.py) -----------------------------


@pytest.fixture
def trips(tmp_path: Path) -> Path:
    """Two trips and a document. In שוויץ the red photo has the last name."""
    folder = tmp_path / "תמונות"
    for number, colour in enumerate((BLUE, GREEN, (190, 60, 60), RED), start=1):
        photo(folder / "שוויץ 2023" / f"IMG_{number:04}.jpg", colour)
    photo(folder / "יוון" / "IMG_0009.jpg", (225, 15, 15))
    (folder / "notes.txt").write_text("a shopping list: bread, milk", encoding="utf-8")
    return folder


@pytest.mark.parametrize(
    ("query", "rest"),
    [
        ("שוויץ אדום", "אדום"),
        ("אדום בשוויץ", "אדום"),  # with its prefix
        ("red in שוויץ", "red"),
        ("a red car at שוויץ 2023", "red car"),
        ("שוויץ", None),  # nothing else to look for
        ("שוויץ 2023", None),
        ("שוויץ 2022", None),  # a number is nothing to see
        ("red car", None),  # no folder
        ("שווי אדום", None),  # only whole words
        ("IMG_0001 red", None),  # a file's own name is no folder
    ],
)
def test_a_folder_name_is_split_from_what_to_see(
    trips: Path, conn: sqlite3.Connection, settings: Settings, query: str, rest: str | None
) -> None:
    index(trips, conn, settings, None)

    parts = split(conn, query)

    assert (parts.rest if parts is not None else None) == rest
    if parts is not None:
        assert {Path(path).parent.name for path in parts.paths} == {"שוויץ 2023"}
        assert len(parts.photos.files) == 4


def test_only_photos_in_the_scope_name_a_folder(
    trips: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    index(trips, conn, settings, None)

    assert split(conn, "שוויץ red", scope_of(conn, FileFilter(ext=("txt",)))) is None


@pytest.mark.parametrize("photos_wanted", [False, True])
def test_a_folders_photos_are_ordered_by_what_else_the_query_asks(
    trips: Path, conn: sqlite3.Connection, settings: Settings, photos_wanted: bool
) -> None:
    """As "שוויץ שלג": the folder's photos that show snow first, not by file name."""
    model = FakeImageEmbedder()
    loose = with_images(settings, min_similarity=0.5, list_min_similarity=0.9)
    index(trips, conn, loose, model)
    translate = FakeTranslator({"אדום": "red"}).translate
    searcher = factory.open_search(
        conn, loose, FakeEmbedder(), image_model=model, translate=translate
    )

    found = factory.ranked(searcher, "שוויץ אדום", 10, photos_wanted=photos_wanted)

    pictures = [name for name in names(found.hits) if name.endswith(".jpg")]
    assert names(found.hits)[0] == "IMG_0004.jpg"  # red, in the folder
    assert pictures[:2] == ["IMG_0004.jpg", "IMG_0003.jpg"]  # reddish, below the list's own floor
    assert {"IMG_0001.jpg", "IMG_0002.jpg"} <= set(pictures[2:])  # only the folder's name matches
    assert found.photo_query == "red"
    assert PHOTO in found.hits[0].matched_by
    assert len(found.hits) == len({hit.path for hit in found.hits})
    scores = [hit.score for hit in found.hits]
    assert scores == sorted(scores, reverse=True)


def test_a_folder_name_in_a_question_about_documents_brings_no_photos(
    trips: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    """No photo of the folder clearly shows the rest: the results stay as they were."""
    model = FakeImageEmbedder()
    loose = with_images(settings, min_similarity=0.0, list_min_similarity=0.999)
    index(trips, conn, loose, model)
    text = factory.open_search(conn, loose, FakeEmbedder())
    searcher = factory.open_search(conn, loose, FakeEmbedder(), image_model=model)
    query = "shopping list שוויץ"

    assert factory.ranked(searcher, query, 10).hits == factory.ranked(text, query, 10).hits


def test_results_say_what_photo_search_looked_for_and_why_a_photo_matched(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    model = FakeImageEmbedder()
    index(root, conn, settings, model)
    translator = FakeTranslator({"אדום": "red", "רשימת": "shopping", "קניות": "list"})
    service = SearchService(
        settings, FakeEmbedder(), image_model=model, translate=translator.translate
    )
    try:
        red = service.search(SearchRequest(query="אדום", top=10))
        listing = service.search(SearchRequest(query="רשימת קניות", top=10))
        pictures = service.search(SearchRequest(query="רשימת קניות", top=10, types=["jpg"]))
        english = service.search(SearchRequest(query="red", top=10))
    finally:
        service.close()
    searcher = factory.open_search(conn, settings, FakeEmbedder(), image_model=model)
    behind = {Path(h.path).name: h.matched_by for h in factory.ranked(searcher, "red").hits}

    assert red.photos_searched_as == "red"
    assert listing.photos_searched_as is None  # no photo among the results: no line
    assert pictures.photos_searched_as == "shopping list"  # the Images filter: always
    assert english.photos_searched_as is None  # not translated
    assert behind["IMG_0001.jpg"] == (MEANING, PHOTO)  # its tiny text matched by meaning too
    shown = {Path(r.path).name: r.matched_by for r in english.results}
    assert shown["IMG_0001.jpg"] == [PHOTO]  # shown: "picture" is the reason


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


class NoTextHalf(FakeImageEmbedder):
    """An image model whose text half can't be loaded or downloaded."""

    tries = 0

    def embed_texts(self, texts: Sequence[str]) -> Vectors:
        self.tries += 1
        raise ModelError("no network for the download")


def test_the_app_searches_without_photos_when_the_image_model_cant_load(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    index(root, conn, settings, FakeImageEmbedder())
    model = NoTextHalf()
    service = SearchService(settings, FakeEmbedder(), image_model=model)

    answers = [service.search(SearchRequest(query="shopping list")) for _ in range(2)]
    service.close()

    assert [answer.results[0].name for answer in answers] == ["notes.txt", "notes.txt"]
    assert model.tries == 1  # not a new download try at every search


def test_a_search_for_photos_only_goes_on_when_the_image_model_cant_load(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    """A filter searches up to three times (asked for, related, everything): one try is enough,
    and the photos are still listed."""
    index(root, conn, settings, FakeImageEmbedder())
    model = NoTextHalf()
    service = SearchService(settings, FakeEmbedder(), image_model=model)

    answer = service.search(SearchRequest(query="photos of the red"))
    service.close()

    assert answer.understood is not None
    assert answer.understood.type_label == "Image"
    names = {result.name for result in answer.results}
    assert names == {"IMG_0001.jpg", "IMG_0002.png", "IMG_0003.webp"}  # not notes.txt
    assert model.tries == 1


def test_photo_search_tries_the_image_model_again_after_a_while(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    index(root, conn, settings, FakeImageEmbedder())
    model, now = NoTextHalf(), [0.0]
    photos_only = PhotoSearch(conn, settings, model, strict=False, clock=lambda: now[0])

    assert photos_only.search("red") == []
    now[0] = RETRY_SECONDS + 1
    assert photos_only.search("red") == []

    assert model.tries == 2


def test_a_strict_photo_search_says_that_the_image_model_cant_load(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    index(root, conn, settings, FakeImageEmbedder())

    with pytest.raises(ModelError):
        PhotoSearch(conn, settings, NoTextHalf()).search("red")


def test_the_photo_threshold_must_be_a_similarity() -> None:
    with pytest.raises(ValueError):
        ImageSettings(min_similarity=2)
    with pytest.raises(ValueError):
        ImageSettings(list_min_similarity=-2)
    with pytest.raises(ValueError):
        ImageSettings(keep_documents=-1)


# --- thumbnails ----------------------------------------------------------------------------------


def file_id(conn: sqlite3.Connection, path: Path) -> int:
    return int(conn.execute("SELECT id FROM files WHERE path = ?", (str(path),)).fetchone()[0])


def thumbnail_rows(conn: sqlite3.Connection) -> list[tuple[int, bool]]:
    rows = conn.execute("SELECT chunk_id, data IS NOT NULL FROM thumbnails ORDER BY chunk_id")
    return [(int(chunk_id), bool(has)) for chunk_id, has in rows]


def test_every_photo_gets_a_small_webp_thumbnail_once(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    photo(root / "Big" / "IMG_0009.jpg", RED, size=(1200, 800))

    first = index(root, conn, settings, FakeImageEmbedder())
    second = index(root, conn, settings, FakeImageEmbedder())

    assert first is not None and second is not None
    assert (first.thumbnails, second.thumbnails) == (4, 0)
    data = thumbnails.of_file(conn, file_id(conn, root / "Big" / "IMG_0009.jpg"))
    assert data is not None
    with Image.open(io.BytesIO(data)) as picture:
        assert picture.format == "WEBP"
        assert picture.size == (256, 171)
        red, green, blue = picture.convert("RGB").getpixel((128, 85))  # type: ignore[misc]
        assert red > 180 > green and blue < 80
    assert len(data) < 4096  # one colour packs small; photos average ~6 KB


def test_copies_of_a_photo_share_one_thumbnail(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    copy = root / "Backup" / "IMG_0001.jpg"
    copy.parent.mkdir()
    copy.write_bytes((root / "Trips" / "IMG_0001.jpg").read_bytes())

    report = index(root, conn, settings, None)

    original = file_id(conn, root / "Trips" / "IMG_0001.jpg")
    assert report is not None and report.thumbnails == 3
    assert thumbnails.of_file(conn, original) == thumbnails.of_file(conn, file_id(conn, copy))
    notes = file_id(conn, root / "notes.txt")
    assert thumbnails.files_with(conn, [original, file_id(conn, copy), notes]) == {
        original,
        file_id(conn, copy),
    }


def test_a_changed_or_deleted_photo_takes_its_thumbnail_along(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    index(root, conn, settings, None)
    photo(root / "Trips" / "IMG_0001.jpg", BLUE, size=(80, 60))
    (root / "Home" / "IMG_0003.webp").unlink()

    report = index(root, conn, settings, None)

    assert report is not None and report.thumbnails == 1
    assert {chunk for chunk, _ in thumbnail_rows(conn)} == photo_chunks(conn)


def test_past_the_cap_the_oldest_thumbnails_are_dropped_and_not_made_again(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    index(root, conn, settings, None)
    sizes = [len(row[0]) for row in conn.execute("SELECT data FROM thumbnails ORDER BY chunk_id")]
    newest_two = (sizes[1] + sizes[2]) / 2**20
    capped = with_images(settings, thumbnails_mb=newest_two)
    photo(root / "New" / "IMG_0004.jpg", GREEN, size=(60, 40))

    first = index(root, conn, capped, None)
    second = index(root, conn, capped, None)

    assert first is not None and second is not None
    assert first.thumbnails == 1 and first.dropped >= 1
    assert (second.thumbnails, second.dropped) == (0, 0)
    assert thumbnails.total_bytes(conn) <= newest_two * 2**20
    kept = [has for _, has in thumbnail_rows(conn)]
    assert kept[0] is False and kept[-1] is True  # the oldest went first
    assert len(kept) == 4  # a dropped one keeps its row, so it isn't made every run


def test_no_thumbnails_when_their_cap_is_zero(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    report = index(root, conn, with_images(settings, thumbnails_mb=0), FakeImageEmbedder())

    assert report is not None and (report.embedded, report.thumbnails) == (3, 0)
    assert thumbnail_rows(conn) == []


def test_thumbnails_are_made_even_when_the_image_model_cant_load(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    class Offline(FakeImageEmbedder):
        def embed_images(self, images: Sequence[Image.Image]) -> Vectors:
            raise ModelError("no network for the first download")

    report = index(root, conn, settings, Offline())

    assert report is not None
    assert (report.thumbnails, report.embedded, report.waiting) == (3, 0, 3)


def test_a_large_picture_is_shrunk_before_it_is_stored() -> None:
    data = thumbnails.encode(Image.new("RGB", (900, 300), BLUE))

    with Image.open(io.BytesIO(data)) as picture:
        assert picture.size == (256, 85)


# --- the app's search service --------------------------------------------------------------------


def test_the_service_marks_photos_with_a_thumbnail_and_warms_the_model_up(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    model = FakeImageEmbedder()
    service = SearchService(settings, FakeEmbedder(), image_model=model)
    try:
        assert service.warm_up() is None  # nothing indexed yet: nothing to load
        index(root, conn, settings, model)

        warming = service.warm_up()
        assert warming is not None
        warming.join(5)
        assert model.texts_embedded == ["photo"]

        answer = service.search(SearchRequest(query="a red car", top=5))
        by_name = {Path(r.path).name: r for r in answer.results}
        assert by_name["IMG_0001.jpg"].thumbnail
        assert "photo" in by_name["IMG_0001.jpg"].matched_by
        assert service.file_info(by_name["IMG_0001.jpg"].file_id).thumbnail
        notes = service.names("notes", top=5)
        assert [r.thumbnail for r in notes] == [False]
    finally:
        service.close()
