"""The real page reader (Phase 12, ADR-012) on pictures of the test corpus' PDFs, whose text is
known: clean, and as a poor scan (blurred, noisy, a little crooked). The bar is the owner's: at
least 85% of the Hebrew words.

Skipped unless the model is downloaded (~80 MB): CI's model job downloads it.
"""

import re
from collections import Counter
from pathlib import Path

import numpy as np
import pypdfium2 as pdfium
import pytest
from PIL import Image, ImageFilter

from deepsearch.models import page_reader
from deepsearch.models.page_reader import OnnxPageReader, get_page_reader

SPEC = get_page_reader(page_reader.DEFAULT_PAGE_READER)
CORPUS = Path(__file__).parents[1] / "fixtures" / "corpus"

pytestmark = [
    pytest.mark.model,
    pytest.mark.skipif(
        not page_reader.is_downloaded(SPEC), reason="the page reader isn't downloaded"
    ),
]


@pytest.fixture(scope="module")
def reader() -> OnnxPageReader:
    return OnnxPageReader(SPEC)


def page(name: str) -> tuple[Counter[str], Image.Image]:
    """The words of the first page of a corpus PDF, and its picture."""
    [path] = CORPUS.rglob(name)
    pdf = pdfium.PdfDocument(path.read_bytes())
    try:
        text = pdf[0].get_textpage().get_text_range()
        picture = pdf[0].render(scale=150 / 72).to_pil().convert("RGB")  # pyright: ignore[reportArgumentType]
    finally:
        pdf.close()
    return words(text), picture


def words(text: str) -> Counter[str]:
    return Counter(re.findall(r"\w+", text))


def poor(picture: Image.Image) -> Image.Image:
    small = (picture.width * 2 // 3, picture.height * 2 // 3)
    blurred = picture.resize(small).resize(picture.size).rotate(0.7, fillcolor="white")
    pixels = np.asarray(blurred.filter(ImageFilter.GaussianBlur(0.6)), dtype=np.float32)
    noise = np.random.default_rng(0).normal(0, 14, (picture.height, picture.width, 1))
    return Image.fromarray(np.clip(pixels + noise, 0, 255).astype(np.uint8))


HEBREW = ["הוראות-הפעלה-מכונת-כביסה.pdf", "חוזה-שכירות.pdf", "סיכום-הרצאה-מערכת-השמש.pdf"]
ENGLISH = ["car-insurance-policy.pdf", "annual-budget-report-2025.pdf"]


@pytest.mark.parametrize("scan", ["clean", "poor"])
@pytest.mark.parametrize(("names", "bar"), [(HEBREW, 0.85), (ENGLISH, 0.95)])
def test_most_words_are_read(
    reader: OnnxPageReader, names: list[str], bar: float, scan: str
) -> None:
    right = total = 0
    for name in names:
        truth, picture = page(name)
        read = reader.read(picture if scan == "clean" else poor(picture))
        right += sum((truth & words(read.text)).values())
        total += sum(truth.values())
        assert read.confidence > 0.85

    assert right / total >= bar, f"{right} of {total} words"


def test_a_page_without_text_gives_nothing(reader: OnnxPageReader) -> None:
    read = reader.read(Image.new("RGB", (800, 1000), "white"))

    assert (read.text, read.confidence) == ("", 0.0)


def test_noise_is_not_read_with_confidence(reader: OnnxPageReader) -> None:
    noise = np.random.default_rng(1).integers(0, 255, (600, 600, 3), dtype=np.uint8)

    read = reader.read(Image.fromarray(noise))

    assert not read.text or read.confidence < 0.7
