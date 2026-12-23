"""Text in photos and screenshots (Phase 12): the photo text pass (ingest/pipeline.py), which photos
go first and which text is used (ingest/photo_text.py), and what search finds afterwards.
FakePageReader gives the photos' texts."""

import sqlite3
from collections.abc import Iterable, Iterator
from dataclasses import replace
from functools import partial
from pathlib import Path

import pytest
from PIL import Image

from deepsearch.api.schemas import Result, SearchRequest
from deepsearch.api.service import SearchService
from deepsearch.core.config import (
    ChunkingSettings,
    OcrSettings,
    Settings,
    StorageSettings,
    VectorIndexSettings,
)
from deepsearch.ingest import photo_text, pipeline
from deepsearch.ingest.extract.image import TooLargeError
from deepsearch.ingest.pipeline import IndexingStopped, IndexReport, index_folders
from deepsearch.models.fake import FakeEmbedder
from deepsearch.models.image_model import FakeImageEmbedder
from deepsearch.models.page_reader import FakePageReader, OpenPicture, PageText
from deepsearch.models.registry import ModelError
from deepsearch.models.side_by_side import side_by_side
from deepsearch.search import factory, trust
from deepsearch.search.photo_text import Enough, merged
from deepsearch.search.results import FileHit
from deepsearch.store import reading, scans, share
from deepsearch.store.db import connect
from deepsearch.store.share import Share
from deepsearch.store.vectors import image_index_path, load_index

TICKET = "two tickets for the giraffe exhibition on Thursday"
HEBREW = "החבילה שלך מחכה בסניף הדואר הקרוב"


def photo(path: Path, colour: str = "white", size: tuple[int, int] = (40, 30)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, colour).save(path)
    return path


@pytest.fixture
def root(tmp_path: Path) -> Path:
    folder = tmp_path / "תמונות"
    folder.mkdir()
    return folder


@pytest.fixture
def settings(tmp_path: Path, root: Path) -> Settings:
    data = tmp_path / "data"
    base = Settings(
        storage=StorageSettings(db_path=data / "index.db", vectors_path=data / "vectors.index"),
        vector_index=VectorIndexSettings(kind="exact"),
    )
    return base.model_copy(update={"index": base.index.model_copy(update={"roots": [root]})})


@pytest.fixture
def conn(settings: Settings) -> Iterator[sqlite3.Connection]:
    connection = connect(settings.storage.db_path)
    yield connection
    connection.close()


def index(
    root: Path,
    conn: sqlite3.Connection,
    settings: Settings,
    reader: FakePageReader | None,
    model: FakeImageEmbedder | None = None,
    **options: object,
) -> IndexReport:
    return index_folders(
        [root],
        conn=conn,
        embedder=FakeEmbedder(),
        settings=settings,
        page_reader=reader,
        image_model=model or FakeImageEmbedder(),
        first_folders=(),
        **options,  # pyright: ignore[reportArgumentType]
    )


def found(settings: Settings, query: str) -> list[Result]:
    service = SearchService(settings, FakeEmbedder())
    try:
        return service.search(SearchRequest(query=query, mode="lexical")).results
    finally:
        service.close()


def bar(conn: sqlite3.Connection) -> Share:
    return share.read(conn, scans=True, photos=True, photo_text=True)


def chunks(conn: sqlite3.Connection) -> list[tuple[int, str]]:
    rows = conn.execute("SELECT id, locator_kind FROM chunks ORDER BY content_id, ordinal")
    return [(int(row[0]), str(row[1])) for row in rows]


# --- what search finds ---------------------------------------------------------------------------


@pytest.mark.parametrize(("text", "query"), [(TICKET, "giraffe"), (HEBREW, "החבילה")])
def test_a_photo_is_found_by_the_text_in_it(
    root: Path, conn: sqlite3.Connection, settings: Settings, text: str, query: str
) -> None:
    photo(root / "IMG_1.png")

    report = index(root, conn, settings, FakePageReader(text))

    [result] = found(settings, query)
    assert (result.name, result.place, result.thumbnail) == ("IMG_1.png", "text in photo", True)
    assert query in result.snippet
    assert [result.snippet[mark.start : mark.end] for mark in result.marks] == [query]
    assert (report.photos_looked_at, report.photos_with_text) == (1, 1)
    assert conn.execute("SELECT status FROM files").fetchone()[0] == "indexed"


def test_the_photo_keeps_its_vector_and_thumbnail(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    photo(root / "IMG_1.png")
    model = FakeImageEmbedder()
    index(root, conn, settings, None, model)
    [(own, _)] = chunks(conn)

    index(root, conn, settings, FakePageReader(TICKET), model)
    index(root, conn, settings, FakePageReader(TICKET), model)

    assert [kind for _, kind in chunks(conn)] == ["image", "photo_text"]
    assert chunks(conn)[0][0] == own
    assert model.images_embedded == 1
    vectors = load_index(
        image_index_path(settings.storage.vectors_path),
        dims=model.dims,
        settings=settings.vector_index,
    )
    assert vectors.chunk_ids() == [own]
    assert conn.execute("SELECT chunk_id FROM thumbnails").fetchall()[0][0] == own


def test_the_text_has_a_vector_in_the_saved_index(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    photo(root / "IMG_1.png")
    index(root, conn, settings, FakePageReader(TICKET))

    again = index(root, conn, settings, FakePageReader(TICKET))

    assert (again.repaired, again.stale_vectors, again.embedded) == (0, 0, 0)


@pytest.mark.parametrize(
    ("text", "confidence"), [("only four words here", 0.95), (TICKET, 0.6), ("", 0.0)]
)
def test_few_words_or_unsure_text_is_left_out(
    root: Path, conn: sqlite3.Connection, settings: Settings, text: str, confidence: float
) -> None:
    photo(root / "IMG_1.png")

    report = index(root, conn, settings, FakePageReader(text, confidence=confidence))

    assert (report.photos_looked_at, report.photos_with_text) == (1, 0)
    assert [kind for _, kind in chunks(conn)] == ["image"]
    assert conn.execute("SELECT status FROM files").fetchone()[0] == "indexed"


def test_signs_alone_are_no_words() -> None:
    assert not photo_text.usable("one two three four | - ...", 0.9, OcrSettings())
    assert photo_text.usable("one two three four 5", 0.9, OcrSettings())


# --- beside the documents -------------------------------------------------------------------------


def test_a_photo_joins_the_documents_only_with_every_word(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    """A chat on a screenshot shares a word with almost any question."""
    (root / "lease.txt").write_text("The rent is due on the first of each month.", encoding="utf-8")
    photo(root / "IMG_1.png")
    index(root, conn, settings, FakePageReader("did you pay the rent to Dana already"))

    assert [r.name for r in found(settings, "rent due month")] == ["lease.txt"]
    assert {r.name for r in found(settings, "rent")} == {"lease.txt", "IMG_1.png"}
    assert found(settings, "rent Dana")[0].name == "IMG_1.png"


def test_a_search_for_photos_takes_every_match(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    (root / "lease.txt").write_text("The rent is due on the first of each month.", encoding="utf-8")
    photo(root / "IMG_1.png")
    index(root, conn, settings, FakePageReader("did you pay the rent to Dana already"))
    service = SearchService(settings, FakeEmbedder())
    try:
        request = SearchRequest(query="rent due month", mode="lexical", types=["png"])
        assert [r.place for r in service.search(request).results] == ["text in photo"]
    finally:
        service.close()


def test_the_documents_lists_never_hold_photo_text(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    """They decide whether the documents clearly match, and what "No results found" means."""
    (root / "lease.txt").write_text("The rent is due on the first of each month.", encoding="utf-8")
    photo(root / "IMG_1.png")
    index(root, conn, settings, FakePageReader("did you pay the rent to Dana already"))

    ranked = factory.ranked(factory.open_search(conn, settings, FakeEmbedder()), "rent")

    for name in ("meaning", "words"):
        assert "photo_text" not in {hit.locator_kind for hit in ranked.lists[name]}
    assert [hit.locator_kind for hit in ranked.lists["photo_text"]] == ["photo_text"]
    assert trust.signals(ranked.lists).top_photo is not None  # so nothing is hidden


@pytest.mark.parametrize(
    ("sure", "best", "floor"),
    [(0.3, 0.2, 0.35), (0.3, 0.5, 0.55), (None, 0.5, 0.55), (0.3, None, 0.35)],
)
def test_close_in_meaning_is_measured_against_the_documents(
    sure: float | None, best: float | None, floor: float
) -> None:
    assert Enough(sure, 0.05).floor(best) == pytest.approx(floor)  # pyright: ignore[reportUnknownMemberType]


def hit(path: str, kind: str = "line") -> FileHit:
    return FileHit(path, 0.0, 1, kind, 1, 1, "text", matched_by=("name",))


def test_clearly_matching_documents_stay_first() -> None:
    documents = [hit("a"), hit("b"), hit("c"), hit("d")]
    photos = [hit("photo", "photo_text")]

    together = merged(documents, photos, keep=3)

    assert [h.path for h in together] == ["a", "b", "c", "d", "photo"]
    assert [h.path for h in merged(documents, photos, keep=0)][:2] == ["a", "photo"]
    scores = [h.score for h in together]
    assert scores == sorted(scores, reverse=True)


def test_a_photo_found_by_its_name_too_shows_its_text_and_moves_up() -> None:
    text = replace(hit("photo", "photo_text"), matched_by=("words",))

    first, _ = merged([hit("a"), hit("photo", "image")], [text], keep=0)

    assert (first.path, first.locator_kind) == ("photo", "photo_text")
    assert first.matched_by == ("name", "words")


# --- the pass ------------------------------------------------------------------------------------


def test_photos_are_looked_at_once_and_copies_together(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    original = photo(root / "a.png")
    (root / "copy.png").write_bytes(original.read_bytes())
    photo(root / "no-text.png", "blue", (400, 400))  # larger, so it is read last
    reader = FakePageReader(TICKET, "")

    index(root, conn, settings, reader)
    again = index(root, conn, settings, reader)

    assert reader.pages_read == 2
    assert (again.photos_looked_at, again.saves) == (0, 0)
    [result] = found(settings, "giraffe")
    assert len(result.also_at) == 1


@pytest.mark.parametrize("off", [OcrSettings(photos=False), OcrSettings(enabled=False)])
def test_it_can_be_turned_off(
    root: Path, conn: sqlite3.Connection, settings: Settings, off: OcrSettings
) -> None:
    photo(root / "a.png")
    reader = FakePageReader(TICKET)

    index(root, conn, settings.model_copy(update={"ocr": off}), reader if off.enabled else None)

    assert reader.pages_read == 0


def test_a_stopped_run_goes_on_with_the_next_photo(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    for name, colour in (("a", "red"), ("b", "green"), ("c", "blue")):
        photo(root / f"{name}.png", colour)
    first = FakePageReader(TICKET)

    with pytest.raises(IndexingStopped):
        index(root, conn, settings, first, should_stop=lambda: first.pages_read == 2)
    second = FakePageReader(HEBREW)
    index(root, conn, settings, second)

    assert (first.pages_read, second.pages_read) == (2, 1)
    assert (len(found(settings, "giraffe")), len(found(settings, "החבילה"))) == (2, 1)


def test_a_crash_after_the_text_was_stored_leaves_nothing_twice(
    root: Path, conn: sqlite3.Connection, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    photo(root / "a.png")

    def crash(*_: object) -> None:
        raise KeyboardInterrupt

    with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
        patch.setattr(scans, "finish", crash)
        index(root, conn, settings, FakePageReader(TICKET))
    index(root, conn, settings, FakePageReader(TICKET))

    assert [kind for _, kind in chunks(conn)] == ["image", "photo_text"]
    assert len(found(settings, "giraffe")) == 1


def test_a_changed_photo_is_read_again(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    photo(root / "a.png")
    index(root, conn, settings, FakePageReader(TICKET))

    photo(root / "a.png", "red", (50, 50))
    index(root, conn, settings, FakePageReader(HEBREW))

    assert found(settings, "giraffe") == []
    assert len(found(settings, "החבילה")) == 1


def test_another_reader_that_finds_nothing_removes_the_old_text(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    photo(root / "a.png")
    index(root, conn, settings, FakePageReader(TICKET))

    index(root, conn, settings, FakePageReader("", key="new-reader"))

    assert found(settings, "giraffe") == []
    assert conn.execute("SELECT status FROM files").fetchone()[0] == "indexed"
    assert bar(conn) == Share(1, 1)


def test_new_chunk_sizes_keep_the_text(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    photo(root / "a.png")
    reader = FakePageReader(TICKET)
    index(root, conn, settings, reader)
    smaller = settings.model_copy(
        update={"chunking": ChunkingSettings(max_tokens=64, overlap_tokens=8)}
    )

    index(root, conn, smaller, reader)

    assert reader.pages_read == 1
    assert [r.place for r in found(smaller, "giraffe")] == ["text in photo"]


def test_an_error_in_one_photo_does_not_stop_the_others(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    photo(root / "a.png", "red")
    photo(root / "b.png", "green", (60, 60))
    (root / "damaged.png").write_bytes(b"\x89PNG\r\n\x1a\n not really")

    class Broken(FakePageReader):
        def read(self, image: Image.Image, *, min_words: int = 1) -> PageText:
            page = super().read(image, min_words=min_words)
            if self.pages_read == 1:
                raise RuntimeError("a strange picture")
            return page

    index(root, conn, settings, Broken(TICKET))

    assert len(found(settings, "giraffe")) == 1
    assert bar(conn) == Share(3, 3)


def test_a_model_that_cannot_be_downloaded_leaves_the_photos_for_later(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    photo(root / "a.png")

    class Offline(FakePageReader):
        def read(self, image: Image.Image, *, min_words: int = 1) -> PageText:
            raise ModelError("no network")

    index(root, conn, settings, Offline())
    assert bar(conn) == Share(0, 1)

    assert index(root, conn, settings, FakePageReader(TICKET)).photos_with_text == 1


# --- several photos at once ----------------------------------------------------------------------


class Texts:
    """Work for side_by_side: a photo's text by its colour."""

    batches = 1

    def __init__(self, image: Image.Image) -> None:
        self._colour = image.getpixel((0, 0))
        self._page = PageText("", 0.0)

    def read(self, batch: int) -> None:
        if self._colour == (0, 255, 0):
            raise RuntimeError("a strange picture")
        red = self._colour == (255, 0, 0)
        self._page = PageText(TICKET if red else HEBREW, 0.95)

    def result(self) -> PageText:
        return self._page


class Together(FakePageReader):
    """Reads as the real one does: several at once, on other threads."""

    def read_many[T](
        self, pictures: Iterable[tuple[T, OpenPicture]], *, min_words: int = 1
    ) -> Iterator[tuple[T, PageText | Exception]]:
        def look(open_picture: OpenPicture) -> Texts:
            return Texts(open_picture())

        yield from side_by_side(((key, partial(look, open_)) for key, open_ in pictures), workers=4)


def test_photos_read_together_keep_their_own_texts(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    for n in range(30):
        colour = "red" if n % 2 else "blue"
        photo(root / f"{colour}-{n}.png", colour, (40 + n, 30))
    photo(root / "strange.png", "lime")

    report = index(root, conn, settings, Together())

    assert report.photos_looked_at == 31
    assert {r.name[:3] for r in found(settings, "giraffe")} == {"red"}
    assert {r.name[:3] for r in found(settings, "החבילה")} == {"blu"}
    assert marks(conn) == []
    assert bar(conn) == Share(31, 31)


def test_a_stop_leaves_no_marks_and_loses_no_stored_text(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    for n in range(30):
        photo(root / f"photo-{n}.png", "red", (40 + n, 30))
    stored: list[Path] = []

    with pytest.raises(IndexingStopped):
        index(
            root,
            conn,
            settings,
            Together(),
            on_embedded=lambda path, report: (
                stored.append(path) if report.photos_looked_at else None
            ),
            should_stop=lambda: len(stored) >= 5,
        )

    assert marks(conn) == []
    before = len(stored)
    assert 5 <= before < 30
    assert index(root, conn, settings, Together()).photos_looked_at == 30 - before


def test_after_a_crash_only_the_guilty_photo_is_given_up(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    """Every photo open at the crash has a mark. The next run reads those last, one by one."""
    for name in ("good-1", "guilty", "good-2"):
        photo(root / f"{name}.png", "red", (40 + len(name) + ord(name[-1]), 30))
    index(root, conn, settings, None)
    for file in scans.waiting(conn, "fake-reader", photos=True):  # as the first crash leaves them
        if "good-2" not in file.path:
            mark(conn, file.path)

    class Dies(FakePageReader):
        open_marks: list[int] = []  # noqa: RUF012 - one test

        def read(self, image: Image.Image, *, min_words: int = 1) -> PageText:
            self.open_marks.append(sum(count == "2" for count in marks(conn)))
            return super().read(image, min_words=min_words)

    reader = Dies(TICKET)
    index(root, conn, settings, reader)

    assert reader.open_marks == [0, 1, 1]  # the unmarked one first; then never two at once
    assert bar(conn) == Share(3, 3)
    assert marks(conn) == []


def test_a_photo_that_killed_two_runs_is_not_opened(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    photo(root / "a.png")
    index(root, conn, settings, None)
    [file] = scans.waiting(conn, "fake-reader", photos=True)
    mark(conn, file.path)
    mark(conn, file.path)
    reader = Together()

    report = index(root, conn, settings, reader)

    assert (report.photos_looked_at, marks(conn)) == (0, [])
    assert bar(conn) == Share(1, 1)


def mark(conn: sqlite3.Connection, path: str) -> None:
    stat = Path(path).stat()
    row = conn.execute("SELECT size, mtime_ns FROM files WHERE path = ?", (path,)).fetchone()
    assert row[0] == stat.st_size
    reading.start(conn, path, f"photo text {row[0]} {row[1]}")


def marks(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute("SELECT value FROM meta WHERE key LIKE 'reading:%'")
    return [str(row[0]).split()[0] for row in rows]


def test_a_large_photo_needs_the_whole_budget(tmp_path: Path) -> None:
    path = photo(tmp_path / "a.png", size=(100, 100))  # 80,000 bytes to decode

    assert photo_text.Opener(100_000).open(path).size == (100, 100)
    with pytest.raises(TooLargeError):
        photo_text.Opener(79_999).open(path)


# --- the green bar -------------------------------------------------------------------------------


def test_an_unread_photo_counts_as_waiting_once(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    for name, colour in (("a", "red"), ("b", "green")):
        photo(root / f"{name}.png", colour)
    index(root, conn, settings, None)
    share.set_photos_waiting(conn, 2)  # for their vectors as well

    assert bar(conn) == Share(0, 2)
    share.set_photos_waiting(conn, 0)
    assert share.read(conn, scans=True, photos=True, photo_text=False) == Share(2, 2)

    index(root, conn, settings, FakePageReader(TICKET))
    assert bar(conn) == Share(2, 2)


def test_an_online_only_photo_does_not_hold_the_bar_back(
    root: Path, conn: sqlite3.Connection, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    photo(root / "a.png")
    index(root, conn, settings, None)
    monkeypatch.setattr(pipeline, "check_file", lambda *_: None)  # what it gives for no file

    reader = FakePageReader(TICKET)
    index(root, conn, settings, reader)

    assert reader.pages_read == 0
    assert bar(conn) == Share(1, 1)


# --- the order -----------------------------------------------------------------------------------


def test_the_likeliest_photos_go_first(
    root: Path, conn: sqlite3.Connection, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The stand-in image model knows colours only: "text" is white here, everything else green."""
    monkeypatch.setattr(photo_text, "ORDER_FROM", 2)
    monkeypatch.setattr(photo_text, "TEXT", ("white",))
    monkeypatch.setattr(photo_text, "OTHER", ("green",))
    photo(root / "1-green.png", "#008000")
    photo(root / "2-white.png", "white", (300, 300))

    class Watching(FakePageReader):
        seen: list[object] = []  # noqa: RUF012 - one test

        def read(self, image: Image.Image, *, min_words: int = 1) -> PageText:
            self.seen.append(image.getpixel((0, 0)))
            return super().read(image, min_words=min_words)

    reader = Watching(TICKET)
    index(root, conn, settings, reader)

    assert reader.seen == [(255, 255, 255), (0, 128, 0)]


def test_a_few_photos_do_not_load_the_text_half(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    photo(root / "a.png")
    model = FakeImageEmbedder()

    index(root, conn, settings, FakePageReader(TICKET), model)

    assert model.texts_embedded == []
