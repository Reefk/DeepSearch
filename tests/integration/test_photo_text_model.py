"""The real page reader on photos and screenshots of text (Phase 12, ADR-012), made here from known
sentences: phone screenshots (light and dark), a computer's screen with small letters, and a phone
photo of a printed page (slanted, unevenly lit, a little blurred, noisy, saved as JPEG). The bar is
the owner's for scans: at least 85% of the words.

Skipped unless the model is downloaded (~80 MB): CI's model job downloads it.
"""

import contextlib
import io
import re
from collections import Counter
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from deepsearch.api.schemas import SearchRequest
from deepsearch.api.service import SearchService
from deepsearch.core.config import IndexSettings, Settings, StorageSettings
from deepsearch.ingest.pipeline import index_folders
from deepsearch.models import page_reader
from deepsearch.models.fake import FakeEmbedder
from deepsearch.models.page_reader import OnnxPageReader, PageText, get_page_reader
from deepsearch.store.db import connect

SPEC = get_page_reader(page_reader.DEFAULT_PAGE_READER)
FONT = Path(__file__).parents[1] / "fixtures" / "fonts" / "NotoSansHebrew-Regular.ttf"

pytestmark = [
    pytest.mark.model,
    pytest.mark.skipif(
        not page_reader.is_downloaded(SPEC), reason="the page reader isn't downloaded"
    ),
]

ENGLISH = [
    "Your parcel is waiting at the post office",
    "Please bring an identity card with you",
    "The meeting moved to Thursday morning",
    "Remember to water the garden tonight",
    "The plumber will arrive before noon",
    "Total amount to pay by credit card",
    "Two tickets for the evening concert",
    "Thank you and have a pleasant journey",
]
HEBREW = [
    "החבילה שלך מחכה בסניף הדואר",
    "יש להביא תעודת זהות או דרכון",
    "הפגישה נדחתה ליום חמישי בבוקר",
    "לא לשכוח להשקות את הגינה הערב",
    "השרברב יגיע לפני הצהריים",
    "הסכום לתשלום בכרטיס אשראי",
    "שני כרטיסים להופעה של הערב",
    "תודה רבה ונסיעה טובה לכולם",
]


@pytest.fixture(scope="module")
def reader() -> OnnxPageReader:
    return OnnxPageReader(SPEC)


def draw(
    lines: list[str], size: tuple[int, int], letters: int, *, ink: str, paper: str
) -> Image.Image:
    """The lines under each other. Pillow draws from left to right, so a Hebrew line (these have no
    numbers or English in them) is given to it backwards and set at the right. The basic layout:
    where Pillow finds the Raqm library (Linux), it would turn the line around once more."""
    picture = Image.new("RGB", size, paper)
    pen = ImageDraw.Draw(picture)
    basic = ImageFont.Layout.BASIC
    english = ImageFont.load_default(letters)  # Pillow's own font; the Hebrew one has no English
    for number, line in enumerate(lines):
        hebrew = "א" <= line[0] <= "ת"
        font = ImageFont.truetype(str(FONT), letters, layout_engine=basic) if hebrew else english
        shown = line[::-1] if hebrew else line
        left = size[0] - letters - pen.textlength(shown, font) if hebrew else letters
        pen.text((left, letters * (2 + 2 * number)), shown, fill=ink, font=font)
    return picture


def phone(lines: list[str]) -> Image.Image:
    return draw(lines, (1080, 2340), 42, ink="#202124", paper="white")


def dark_phone(lines: list[str]) -> Image.Image:
    return draw(lines, (1080, 2340), 42, ink="#e4e6eb", paper="#18191a")


def computer(lines: list[str]) -> Image.Image:
    return draw(lines, (1920, 1080), 18, ink="#333333", paper="#f5f5f5")


def photo_of_page(lines: list[str]) -> Image.Image:
    """The page on a brown table, seen from an angle, with a shadow over one side."""
    page = draw(lines, (1500, 2000), 50, ink="#222222", paper="#fbfaf5")
    # Pillow wants, for each corner of the new picture, the matching place in the old one.
    corners = [(0, 0), (1700, 0), (1700, 2200), (0, 2200)]
    places = [(-130, -90), (1600, -40), (1660, 2130), (-60, 2060)]
    rows, wanted = [], []
    for (x, y), (u, v) in zip(corners, places, strict=True):
        rows += [[x, y, 1, 0, 0, 0, -u * x, -u * y], [0, 0, 0, x, y, 1, -v * x, -v * y]]
        wanted += [u, v]
    turn = np.linalg.solve(np.array(rows, dtype=float), np.array(wanted, dtype=float))
    seen = page.transform(
        (1700, 2200),
        Image.Transform.PERSPECTIVE,
        turn.tolist(),
        Image.Resampling.BILINEAR,
        fillcolor="#6b4a2f",
    ).filter(ImageFilter.GaussianBlur(1.2))
    light = np.linspace(1.0, 0.55, seen.width)[None, :, None]
    noise = np.random.default_rng(0).normal(0, 8, (seen.height, seen.width, 1))
    pixels = np.clip(np.asarray(seen, dtype=np.float32) * light + noise, 0, 255)
    saved = io.BytesIO()
    Image.fromarray(pixels.astype(np.uint8)).save(saved, "JPEG", quality=70)
    return Image.open(saved).convert("RGB")


def words(text: str) -> Counter[str]:
    return Counter(re.findall(r"\w+", text))


@pytest.mark.parametrize("lines", [ENGLISH, HEBREW], ids=["english", "hebrew"])
@pytest.mark.parametrize("make", [phone, dark_phone, computer, photo_of_page])
def test_most_words_in_a_picture_are_read(
    reader: OnnxPageReader, make: Callable[[list[str]], Image.Image], lines: list[str]
) -> None:
    truth = words(" ".join(lines))

    read = reader.read(make(lines))

    right = sum((truth & words(read.text)).values())
    assert right / sum(truth.values()) >= 0.85
    assert read.confidence > 0.7


def test_read_together_or_one_by_one_the_text_is_the_same(reader: OnnxPageReader) -> None:
    pictures = [phone(ENGLISH), dark_phone(HEBREW), computer(ENGLISH), photo_of_page(HEBREW)]
    pictures.append(Image.new("RGB", (800, 600), "steelblue"))
    together = OnnxPageReader(SPEC, threads=4)

    read = dict(
        together.read_many(((n, picture.copy) for n, picture in enumerate(pictures)), min_words=5)
    )

    for n, picture in enumerate(pictures):
        alone, page = reader.read(picture, min_words=5), read[n]
        assert isinstance(page, PageText)
        assert page.text == alone.text
        assert page.confidence == pytest.approx(alone.confidence, abs=1e-3)  # pyright: ignore[reportUnknownMemberType]


def test_a_screenshot_is_found_by_its_words(reader: OnnxPageReader, tmp_path: Path) -> None:
    """The whole way with the real reader: files on disk, one indexing run, a search."""
    folder = tmp_path / "Screenshots"
    folder.mkdir()
    phone(ENGLISH).save(folder / "one.png")
    photo_of_page(HEBREW).save(folder / "two.jpg")
    Image.new("RGB", (800, 600), "steelblue").save(folder / "sky.png")
    data = tmp_path / "data"
    settings = Settings(
        index=IndexSettings(roots=[folder]),
        storage=StorageSettings(db_path=data / "index.db", vectors_path=data / "vectors.index"),
    )
    with contextlib.closing(connect(settings.storage.db_path)) as conn:
        report = index_folders(
            [folder],
            conn=conn,
            embedder=FakeEmbedder(),
            settings=settings,
            page_reader=reader,
            first_folders=(),
        )

    assert (report.photos_looked_at, report.photos_with_text) == (3, 2)
    service = SearchService(settings, FakeEmbedder())
    try:
        for query, name in (("plumber arrive noon", "one.png"), ("השרברב הצהריים", "two.jpg")):
            [found] = service.search(SearchRequest(query=query, mode="lexical")).results
            assert (found.name, found.place) == (name, "text in photo")
    finally:
        service.close()
