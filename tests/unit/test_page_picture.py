"""A PDF page drawn for the preview, with the search words marked (ingest/page_picture.py)."""

import io
from pathlib import Path

import pytest
from PIL import Image

from deepsearch.ingest.extract.base import ExtractionError
from deepsearch.ingest.page_picture import MARK_COLOUR, WIDTH, draw_page

CORPUS = Path(__file__).parents[1] / "fixtures" / "corpus"
ENGLISH = next((CORPUS / "en").rglob("home-insurance-policy.pdf"))
HEBREW = next((CORPUS / "he" / "community").glob("*.pdf"))  # its letters are stored in reverse


def drawn(path: Path, words: tuple[str, ...] = ()) -> Image.Image:
    data = draw_page(path, 1, words)
    assert data is not None
    return Image.open(io.BytesIO(data)).convert("RGB")


def marked_pixels(picture: Image.Image) -> int:
    """Pixels of about the mark's colour: a JPEG changes colours a little."""
    near = [
        channel.point([255 if abs(level - want) < 12 else 0 for level in range(256)])
        for channel, want in zip(picture.split(), MARK_COLOUR, strict=True)
    ]
    everywhere = zip(*(channel.tobytes() for channel in near), strict=True)
    return sum(all(pixel) for pixel in everywhere)


def test_a_page_is_drawn_sharp_and_unmarked() -> None:
    picture = drawn(ENGLISH)

    assert abs(picture.width - WIDTH) <= 1
    assert picture.height > picture.width  # an upright page
    assert marked_pixels(picture) == 0


def test_the_words_are_marked_in_any_case_and_only_whole_words() -> None:
    assert marked_pixels(drawn(ENGLISH, ("INSURANCE",))) > 1000
    assert marked_pixels(drawn(ENGLISH, ("insuranc",))) == 0
    assert marked_pixels(drawn(ENGLISH, ("", "zebra"))) == 0


def test_hebrew_stored_in_reverse_is_marked() -> None:
    assert marked_pixels(drawn(HEBREW, ("העירונית",))) > 1000


@pytest.mark.parametrize("number", [0, -1, 99])
def test_a_page_that_isnt_there(number: int) -> None:
    assert draw_page(ENGLISH, number) is None


def test_a_damaged_file_is_an_error(tmp_path: Path) -> None:
    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"%PDF-1.7 nothing more")

    with pytest.raises(ExtractionError):
        draw_page(broken, 1)
