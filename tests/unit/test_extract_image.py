"""Photo reading (Phase 10): size, EXIF date and rotation, decoding within the memory budget,
odd pixel formats, and damaged or wrong files."""

import json
import sys
from datetime import datetime
from pathlib import Path

import pytest
from PIL import Image

from deepsearch.core.config import ImageSettings
from deepsearch.ingest.extract import EXTRACTORS, ExtractionError, Locator, Segment, extract, image
from deepsearch.ingest.extract.image import (
    IMAGE_EXTENSIONS,
    load_image,
    parse_exif_date,
    read_image_info,
)
from deepsearch.search.results import place

PHOTOS = Path(__file__).parents[1] / "fixtures" / "images" / "photos"
HEIC = PHOTOS.parents[1] / "heic"
"""Two made-up pictures, saved once with pillow-heif 1.9.0 (pi-heif only reads)."""
MB = 2**20
BUDGET = 400 * MB

EXIF_IFD = 0x8769
DATE_TIME_ORIGINAL = 0x9003
DATE_TIME_DIGITIZED = 0x9004
DATE_TIME = 0x0132
ORIENTATION = 0x0112
FORMATS = {"jpg": "JPEG", "jpeg": "JPEG", "png": "PNG", "webp": "WEBP"}


def save(
    path: Path,
    size: tuple[int, int] = (64, 48),
    *,
    mode: str = "RGB",
    color: float | tuple[int, ...] = (200, 30, 30),
    exif: dict[int, str | int] | None = None,
    camera: dict[int, str] | None = None,
) -> Path:
    """Write a one-colour image, with the given EXIF tags (``camera``: the EXIF sub-directory)."""
    im = Image.new(mode, size, color)
    tags = Image.Exif()
    for tag, value in (exif or {}).items():
        tags[tag] = value
    if camera:
        sub = tags.get_ifd(EXIF_IFD)
        for tag, value in camera.items():
            sub[tag] = value
    if exif or camera:
        im.save(path, exif=tags)
    else:
        im.save(path)
    return path


def halves(path: Path, size: tuple[int, int], orientation: int) -> Path:
    """Left half red, right half blue, stored with an EXIF orientation (PNG: exact pixels)."""
    im = Image.new("RGB", size, (0, 0, 255))
    im.paste((255, 0, 0), (0, 0, size[0] // 2, size[1]))
    tags = Image.Exif()
    tags[ORIENTATION] = orientation
    im.save(path, exif=tags)
    return path


def test_every_image_type_is_tested() -> None:
    assert set(FORMATS) | {"heic", "heif"} == IMAGE_EXTENSIONS  # HEIC: from files, below


@pytest.mark.parametrize("ext", ["heic", "heif"])
def test_a_heic_photo_gives_its_size_date_and_pixels(tmp_path: Path, ext: str) -> None:
    path = tmp_path / f"IMG_0001.{ext}"
    path.write_bytes((HEIC / "plain.heic").read_bytes())
    info = read_image_info(path)
    assert (info.width, info.height, info.format) == (320, 240, "HEIF")
    assert info.taken == datetime(2024, 12, 25, 18, 30, 5)
    pixels = load_image(path, max_side=160, budget_bytes=BUDGET).pixels
    assert (pixels.mode, pixels.size) == ("RGB", (160, 120))
    assert_blue_top_left(pixels)
    assert extract(path) == [Segment("Photo taken on 25 December 2024", Locator("image", 1, 1))]


def test_a_heic_photo_is_not_turned_twice() -> None:
    """The HEIC library turns the photo upright; its first EXIF orientation (6) is done with."""
    path = HEIC / "turned.heic"
    with Image.open(path) as im:
        assert im.info["original_orientation"] == 6
    loaded = load_image(path, max_side=160, budget_bytes=BUDGET)
    assert loaded.pixels.size == (160, 120)
    assert (loaded.info.width, loaded.info.height) == (320, 240)
    assert_blue_top_left(loaded.pixels)


def test_a_damaged_heic_photo_is_an_extraction_error(tmp_path: Path) -> None:
    whole = (HEIC / "plain.heic").read_bytes()
    path = tmp_path / "cut.heic"
    path.write_bytes(whole[: len(whole) - 100])
    with pytest.raises(ExtractionError):
        load_image(path, max_side=160, budget_bytes=BUDGET)


def test_a_heic_over_the_budget_is_refused() -> None:
    with pytest.raises(ExtractionError, match="Too large"):
        load_image(HEIC / "plain.heic", max_side=160, budget_bytes=1000)


def test_without_the_heic_library_only_heic_photos_fail(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "pi_heif", None)  # importing it now fails
    assert image._add_heic() is False  # pyright: ignore[reportPrivateUsage]


def assert_blue_top_left(pixels: Image.Image) -> None:
    """The test photos are red with a blue top left quarter."""
    blue = pixels.getpixel((10, 10))
    red = pixels.getpixel((pixels.width - 10, pixels.height - 10))
    assert isinstance(blue, tuple) and isinstance(red, tuple)
    assert blue[2] > 180 > blue[0]
    assert red[0] > 180 > red[2]


@pytest.mark.parametrize("ext", sorted(FORMATS))
def test_each_format_gives_its_size_and_rgb_pixels(tmp_path: Path, ext: str) -> None:
    path = save(tmp_path / f"photo.{ext}", (640, 480))
    info = read_image_info(path)
    assert (info.width, info.height, info.format) == (640, 480, FORMATS[ext])
    assert info.taken is None
    loaded = load_image(path, max_side=256, budget_bytes=BUDGET)
    assert loaded.info == info
    assert loaded.pixels.mode == "RGB"
    assert loaded.pixels.size == (256, 192)  # shape kept, longest side max_side


def test_a_small_photo_is_not_enlarged(tmp_path: Path) -> None:
    path = save(tmp_path / "small.png", (40, 30))
    assert load_image(path, max_side=256, budget_bytes=BUDGET).pixels.size == (40, 30)


@pytest.mark.parametrize("ext", ["jpg", "png", "webp"])
def test_the_date_taken_comes_first(tmp_path: Path, ext: str) -> None:
    path = save(
        tmp_path / f"p.{ext}",
        exif={DATE_TIME: "2025:01:02 10:00:00"},
        camera={
            DATE_TIME_ORIGINAL: "2024:12:25 18:30:05",
            DATE_TIME_DIGITIZED: "2024:12:26 09:00:00",
        },
    )
    assert read_image_info(path).taken == datetime(2024, 12, 25, 18, 30, 5)


def test_a_scan_falls_back_to_the_digitized_date(tmp_path: Path) -> None:
    path = save(
        tmp_path / "scan.jpg",
        exif={DATE_TIME: "2025:01:02 10:00:00"},
        camera={DATE_TIME_DIGITIZED: "2003:07:14 12:00:00"},
    )
    assert read_image_info(path).taken == datetime(2003, 7, 14, 12)


def test_then_to_the_date_last_changed(tmp_path: Path) -> None:
    path = save(tmp_path / "edited.jpg", exif={DATE_TIME: "2025:01:02 10:00:00"})
    assert read_image_info(path).taken == datetime(2025, 1, 2, 10)


def test_a_camera_without_its_clock_set_gives_no_date(tmp_path: Path) -> None:
    path = save(
        tmp_path / "p.jpg",
        exif={DATE_TIME: "    :  :     :  :  "},
        camera={DATE_TIME_ORIGINAL: "0000:00:00 00:00:00"},
    )
    assert read_image_info(path).taken is None


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2024:12:25 18:30:05", datetime(2024, 12, 25, 18, 30, 5)),
        (b"2024:12:25 18:30:05\x00", datetime(2024, 12, 25, 18, 30, 5)),
        ("2024:12:25 18:30:05+02:00", datetime(2024, 12, 25, 18, 30, 5)),  # zone ignored
        ("2024-12-25 18:30:05", datetime(2024, 12, 25, 18, 30, 5)),
        ("2024:12:25", datetime(2024, 12, 25)),
        (" 2024:12:25 18:30:05 ", datetime(2024, 12, 25, 18, 30, 5)),
        ("0000:00:00 00:00:00", None),
        ("1800:01:01 00:00:00", None),
        ("2024:13:45 99:00:00", None),
        ("", None),
        ("yesterday", None),
        (None, None),
        (20241225, None),
    ],
)
def test_exif_date_text(value: object, expected: datetime | None) -> None:
    assert parse_exif_date(value) == expected


@pytest.mark.parametrize(
    ("orientation", "top", "bottom"),
    [(6, "red", "blue"), (8, "blue", "red")],  # 6: turn clockwise, 8: anticlockwise
)
def test_a_sideways_photo_is_turned_upright(
    tmp_path: Path, orientation: int, top: str, bottom: str
) -> None:
    path = halves(tmp_path / "phone.png", (80, 40), orientation)
    info = read_image_info(path)
    assert (info.width, info.height) == (40, 80)  # as shown, not as stored
    pixels = load_image(path, max_side=256, budget_bytes=BUDGET).pixels
    assert pixels.size == (40, 80)
    colours = {(255, 0, 0): "red", (0, 0, 255): "blue"}
    assert colours[pixels.getpixel((20, 10))] == top  # pyright: ignore[reportArgumentType]
    assert colours[pixels.getpixel((20, 70))] == bottom  # pyright: ignore[reportArgumentType]


def test_an_upside_down_photo_keeps_its_size(tmp_path: Path) -> None:
    path = halves(tmp_path / "p.png", (80, 40), 3)
    pixels = load_image(path, max_side=256, budget_bytes=BUDGET).pixels
    assert pixels.size == (80, 40)
    assert pixels.getpixel((10, 20)) == (0, 0, 255)  # the left side is now blue


def test_a_big_jpeg_is_decoded_at_a_reduced_size(tmp_path: Path) -> None:
    """4000x3000 needs ~92 MB at full size; at 1/8 (500x375) ~1.5 MB, within a 4 MB budget."""
    path = save(tmp_path / "big.jpg", (4000, 3000))
    loaded = load_image(path, max_side=256, budget_bytes=4 * MB)
    assert loaded.info.width == 4000  # the info still gives the real size
    assert loaded.pixels.size == (256, 192)


def test_an_image_over_the_budget_is_refused(tmp_path: Path) -> None:
    path = save(tmp_path / "scan.png", (2000, 2000))  # PNG has no reduced decode: ~30 MB
    with pytest.raises(ExtractionError, match=r"Too large.*images\.decode_budget_mb"):
        load_image(path, max_side=256, budget_bytes=4 * MB)
    assert read_image_info(path).width == 2000  # reading the header still works


def test_pillows_own_size_limit_is_an_extraction_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = save(tmp_path / "bomb.png", (100, 100))
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 1000)  # 10,000 px is over twice the limit
    with pytest.raises(ExtractionError, match="Too large"):
        read_image_info(path)


@pytest.mark.parametrize(
    ("mode", "color"),
    [
        ("RGBA", (10, 20, 30, 0)),
        ("LA", (100, 128)),
        ("L", 128),
        ("1", 1),
        ("P", 3),
        ("I;16", 40000),
    ],
)
def test_other_pixel_formats_become_rgb(
    tmp_path: Path, mode: str, color: float | tuple[int, ...]
) -> None:
    path = save(tmp_path / f"p-{mode.replace(';', '')}.png", mode=mode, color=color)
    assert load_image(path, max_side=32, budget_bytes=BUDGET).pixels.mode == "RGB"


def test_a_cmyk_jpeg_becomes_rgb(tmp_path: Path) -> None:
    path = save(tmp_path / "print.jpg", mode="CMYK", color=(0, 255, 255, 0))
    pixels = load_image(path, max_side=32, budget_bytes=BUDGET).pixels
    assert pixels.mode == "RGB"
    red, green, blue = pixels.getpixel((5, 5))  # pyright: ignore[reportGeneralTypeIssues]
    assert red > 200
    assert green < 60
    assert blue < 60


@pytest.mark.parametrize("ext", ["png", "webp"])
def test_an_animated_image_gives_its_first_frame(tmp_path: Path, ext: str) -> None:
    frames = [Image.new("RGB", (32, 32), c) for c in [(255, 0, 0), (0, 255, 0), (0, 0, 255)]]
    path = tmp_path / f"anim.{ext}"
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=100, lossless=True)
    pixels = load_image(path, max_side=32, budget_bytes=BUDGET).pixels
    assert pixels.getpixel((16, 16)) == (255, 0, 0)


def test_a_text_file_named_jpg_is_an_extraction_error(tmp_path: Path) -> None:
    path = tmp_path / "notes.jpg"
    path.write_text("not a photo", encoding="utf-8")
    with pytest.raises(ExtractionError, match="Not an image"):
        read_image_info(path)
    with pytest.raises(ExtractionError, match="Not an image"):
        load_image(path, max_side=32, budget_bytes=BUDGET)


@pytest.mark.parametrize("kind", ["EPS", "TIFF", "PCX", "TGA"])
def test_another_format_named_jpg_is_refused(tmp_path: Path, kind: str) -> None:
    path = tmp_path / "photo.jpg"
    Image.new("RGB", (8, 8)).save(path, format=kind)
    with pytest.raises(ExtractionError, match="Not an image"):
        load_image(path, max_side=32, budget_bytes=BUDGET)


@pytest.mark.parametrize("kind", ["PNG", "GIF", "BMP", "MPO"])
def test_a_picture_with_the_wrong_ending_is_still_read(tmp_path: Path, kind: str) -> None:
    path = tmp_path / "photo.jpg"
    Image.new("RGB", (8, 8), "blue").save(path, format=kind)
    assert load_image(path, max_side=32, budget_bytes=BUDGET).pixels.size == (8, 8)


def test_a_cut_off_photo_is_an_extraction_error(tmp_path: Path) -> None:
    whole = save(tmp_path / "whole.jpg", (400, 300)).read_bytes()
    path = tmp_path / "cut.jpg"
    path.write_bytes(whole[: len(whole) // 2])
    with pytest.raises(ExtractionError, match="Damaged"):
        load_image(path, max_side=512, budget_bytes=BUDGET)


def test_a_missing_file_is_an_extraction_error(tmp_path: Path) -> None:
    with pytest.raises(ExtractionError, match="Can't read"):
        read_image_info(tmp_path / "gone.jpg")


def test_max_side_must_be_positive(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="max_side"):
        load_image(save(tmp_path / "p.png"), max_side=0, budget_bytes=BUDGET)


def test_the_file_is_closed_after_reading(tmp_path: Path) -> None:
    """On Windows an open file can't be deleted: the indexer must not hold photos open."""
    path = save(tmp_path / "p.jpg")
    read_image_info(path)
    load_image(path, max_side=32, budget_bytes=BUDGET)
    path.unlink()
    assert not path.exists()


def test_hebrew_folder_and_file_names(tmp_path: Path) -> None:
    folder = tmp_path / "תמונות" / "טיול לים המלח"
    folder.mkdir(parents=True)
    path = save(folder / "גמל במדבר.webp", (300, 200))
    assert read_image_info(path).width == 300
    assert load_image(path, max_side=150, budget_bytes=BUDGET).pixels.size == (150, 100)


def test_every_fixture_photo_loads() -> None:
    """The 58 eval photos: all formats read, no EXIF (stripped on purpose), at most 512 px."""
    sources = json.loads((PHOTOS.parent / "sources.json").read_text(encoding="utf-8"))
    for item in sources:
        loaded = load_image(PHOTOS.parent / item["path"], max_side=256, budget_bytes=BUDGET)
        longest = max(loaded.info.width, loaded.info.height)
        assert loaded.info.taken is None
        assert longest <= 512
        assert max(loaded.pixels.size) == min(256, longest)


def test_the_default_budget_is_400_mb() -> None:
    assert ImageSettings().decode_budget_mb == 400
    with pytest.raises(ValueError, match="greater than 0"):
        ImageSettings(decode_budget_mb=0)


def test_a_photo_is_one_segment_with_its_date(tmp_path: Path) -> None:
    path = save(tmp_path / "p.jpg", camera={DATE_TIME_ORIGINAL: "2025:04:03 10:00:00"})
    assert extract(path) == [Segment("Photo taken on 3 April 2025", Locator("image", 1, 1))]


@pytest.mark.parametrize("name", ["p.png", "p.WEBP", "P.JPEG"])
def test_a_photo_without_a_date_is_just_photo(tmp_path: Path, name: str) -> None:
    assert extract(save(tmp_path / name)) == [Segment("Photo", Locator("image", 1, 1))]


def test_every_photo_type_has_an_extractor() -> None:
    assert EXTRACTORS.keys() >= IMAGE_EXTENSIONS


def test_a_photo_result_says_photo() -> None:
    assert place("image", 1, 1) == "photo"
