"""Photos (jpg, png, webp, heic): their size, the date they were taken, and their pixels (Phase 10).

A photo has no text of its own: it is one unit, found by what it shows (ADR-008) and by its name.
:func:`extract_image` gives the pipeline its one short segment, "Photo taken on 25 December 2024"
(or just "Photo"), with an ``image`` locator. Like every file's first chunk it is embedded with the
cleaned file name and folder in front (``text/names.py``), so
``Trips/2025-04 Dead Sea/IMG_5121.jpg`` is found by "dead sea trip" even before its pixels are
looked at. Reading is done in two steps, so the cheap one stays cheap:

* :func:`read_image_info` reads only the file's header: width, height and the EXIF date. No pixels
  are decoded.
* :func:`load_image` decodes the pixels, turned upright and no bigger than ``max_side``, for the
  image model and the thumbnail.

**Memory budget.** Pillow keeps a decoded photo at 4 bytes a pixel, and while it is turned into RGB
two copies exist: a 48-megapixel phone photo would take about 380 MB, and a large scanned PNG
several GB. Before decoding, :func:`load_image` works out what the decode will take. A JPEG can
be decoded at 1/2, 1/4 or 1/8 of its size directly (Pillow's ``draft``), which is both faster and
smaller, so a JPEG is decoded at the smallest of these that is still at least ``max_side``. If
the decode would still be over ``budget_bytes`` (``images.decode_budget_mb``), the file is
refused with a :class:`TooLargeError` instead of being decoded. Photos are decoded one at a time,
so this also caps the memory used for decoding; where several are read for text at once, only one
of them may be a large one (``ingest/photo_text.py``).

**HEIC** (what iPhones save) is opened by pi-heif, which adds the format to Pillow (ADR-028). It
turns the photo upright itself, and says so in the EXIF block (orientation 1), so it isn't turned
twice. If its compiled part can't be loaded on a computer, HEIC files fail one by one, and
everything else works.
"""

import logging
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from PIL import Image, UnidentifiedImageError

from deepsearch.ingest.extract.base import ExtractionError, Locator, Segment
from deepsearch.ingest.fs import fs_path

log = logging.getLogger(__name__)

IMAGE_EXTENSIONS = frozenset({"jpg", "jpeg", "png", "webp", "heic", "heif"})
"""File types this module reads (lower case, no dot)."""


def _add_heic() -> bool:
    """Teach Pillow to open HEIC. False when pi-heif can't be loaded (Smart App Control, say)."""
    try:
        from pi_heif import register_heif_opener

        register_heif_opener()
    except Exception as exc:  # a blocked or missing library shows up as several kinds
        log.warning("HEIC photos can't be opened on this computer: %s", exc)
        return False
    return True


_FORMATS = ("JPEG", "PNG", "WEBP", "GIF", "BMP", "AVIF", *(("HEIF",) if _add_heic() else ()))
"""What a photo's content may be. Pillow goes by the content, not the name, and knows about 40 old
formats besides these; for one of them (EPS) it even starts another program, Ghostscript. A file
from the internet named ``.jpg`` must not reach those. GIF, BMP and AVIF are here because real
pictures are often saved with the wrong ending."""

# EXIF tags (numbers from the EXIF 2.3 standard).
_EXIF_IFD = 0x8769  # the sub-directory that holds the camera's own tags
_DATE_TIME_ORIGINAL = 0x9003  # when the photo was taken
_DATE_TIME_DIGITIZED = 0x9004  # when it was stored as digital data (a scan's date)
_DATE_TIME = 0x0132  # when the file was last changed, by the camera or a program
_ORIENTATION = 0x0112
_SIDEWAYS = frozenset({5, 6, 7, 8})  # orientations that turn the photo by 90°
_UPRIGHT = {  # EXIF orientation -> the turn that shows the photo the right way up
    2: Image.Transpose.FLIP_LEFT_RIGHT,
    3: Image.Transpose.ROTATE_180,
    4: Image.Transpose.FLIP_TOP_BOTTOM,
    5: Image.Transpose.TRANSPOSE,
    6: Image.Transpose.ROTATE_270,
    7: Image.Transpose.TRANSVERSE,
    8: Image.Transpose.ROTATE_90,
}

_DECODE_BYTES_PER_PIXEL = 8
"""Pillow keeps most modes at 4 bytes a pixel, and the decoded image and its RGB copy exist at the
same time."""


class UnreadableNowError(ExtractionError):
    """The file couldn't be opened (gone, locked by another program, no permission): unlike a
    damaged photo, trying again later may work."""


class TooLargeError(ExtractionError):
    """Decoding the photo would take more memory than allowed."""


@dataclass(frozen=True, slots=True)
class ImageInfo:
    """What a photo's header says, without decoding it."""

    width: int
    """Width as the photo is shown (after its EXIF rotation)."""
    height: int
    taken: datetime | None
    """When it was taken, from EXIF, in the camera's local time; None if the file doesn't say."""
    format: str
    """Pillow's name for the format: ``JPEG``, ``PNG``, ``WEBP`` or ``HEIF``."""


@dataclass(frozen=True, slots=True)
class LoadedImage:
    info: ImageInfo
    pixels: Image.Image
    """RGB, upright, no side longer than the ``max_side`` it was loaded with."""


def extract_image(path: Path) -> list[Segment]:
    """A photo's one segment: "Photo", and the date it was taken if the file says.

    Reads the header only. Raises :class:`ExtractionError` if the file isn't an image.
    """
    taken = read_image_info(path).taken
    text = f"Photo taken on {taken.day} {taken:%B %Y}" if taken else "Photo"
    return [Segment(text, Locator("image", 1, 1))]


def read_image_info(path: Path) -> ImageInfo:
    """The size and date of the photo at ``path``. Reads the header only.

    Raises :class:`ExtractionError` if the file isn't an image Pillow can read.
    """
    with _open(path) as im:
        return _info(im)


def load_image(path: Path, *, max_side: int, budget_bytes: int) -> LoadedImage:
    """Decode the photo at ``path``: RGB, turned upright, no side longer than ``max_side``.

    An animated file gives its first frame. Raises :class:`ExtractionError` if the file isn't a
    readable image, is damaged, or would need more than ``budget_bytes`` to decode.
    """
    if max_side < 1:
        raise ValueError("max_side must be at least 1")
    with _open(path) as im:
        info = _info(im)
        orientation = _exif(im).get(_ORIENTATION)
        if im.format == "JPEG":
            # Asks the decoder for the smallest of 1/1, 1/2, 1/4, 1/8 that keeps both sides at
            # least max_side; im.size changes to it. Other formats ignore this.
            im.draft("RGB", (max_side, max_side))
        width, height = im.size
        needed = width * height * _DECODE_BYTES_PER_PIXEL
        if needed > budget_bytes:
            raise TooLargeError(
                f"Too large to open: {width} x {height} pixels need {needed // 2**20} MB, "
                f"over the {budget_bytes // 2**20} MB limit (images.decode_budget_mb)"
            )
        try:
            im.load()
            pixels = im.convert("RGB")  # also turns transparency, CMYK, grey and palettes to RGB
        except Exception as exc:  # Pillow raises many kinds (SyntaxError for a broken PNG)
            raise ExtractionError(f"Damaged image: {exc}") from exc
    # Shrink first, then turn: turning the small copy is cheap and needs no third full-size copy.
    pixels.thumbnail((max_side, max_side), Image.Resampling.BILINEAR)
    if isinstance(orientation, int) and orientation in _UPRIGHT:
        pixels = pixels.transpose(_UPRIGHT[orientation])
    return LoadedImage(info, pixels)


def _open(path: Path) -> Image.Image:
    try:
        return Image.open(fs_path(path), formats=_FORMATS)
    except UnidentifiedImageError as exc:
        raise ExtractionError("Not an image Pillow can read (or not what its name says)") from exc
    except Image.DecompressionBombError as exc:
        # Pillow refuses images over ~179 megapixels outright: far over any decode budget.
        raise ExtractionError(f"Too large to open: {exc}") from exc
    except (SyntaxError, ValueError) as exc:  # a header Pillow recognised but can't parse
        raise ExtractionError(f"Damaged image: {exc}") from exc
    except OSError as exc:
        raise UnreadableNowError(f"Can't read the file: {exc.strerror or exc}") from exc


def _exif(im: Image.Image) -> Image.Exif:
    try:
        return im.getexif()
    except OSError, ValueError, SyntaxError:  # a broken EXIF block: the photo itself may be fine
        return Image.Exif()


def _info(im: Image.Image) -> ImageInfo:
    exif = _exif(im)
    width, height = im.size
    if exif.get(_ORIENTATION) in _SIDEWAYS:
        width, height = height, width
    return ImageInfo(width, height, _taken(exif), im.format or "")


def _taken(exif: Image.Exif) -> datetime | None:
    """The best date EXIF has: taken, then digitized, then last changed."""
    try:
        camera = exif.get_ifd(_EXIF_IFD)
    except OSError, ValueError, SyntaxError:
        camera = {}
    for value in (
        camera.get(_DATE_TIME_ORIGINAL),
        camera.get(_DATE_TIME_DIGITIZED),
        exif.get(_DATE_TIME),
    ):
        date = parse_exif_date(value)
        if date is not None:
            return date
    return None


def parse_exif_date(value: object) -> datetime | None:
    """``"2024:12:25 18:30:05"`` -> that datetime; None for a missing or unusable value.

    Cameras write blanks or zeros when their clock wasn't set (``"0000:00:00 00:00:00"``), and
    some programs write a date without the time or with ``-`` instead of ``:``.
    """
    if isinstance(value, bytes):
        value = value.decode("ascii", errors="ignore")
    if not isinstance(value, str):
        return None
    text = value.strip().strip("\x00").strip()
    for pattern in ("%Y:%m:%d %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y:%m:%d"):
        try:
            date = datetime.strptime(text[: len("2024:12:25 18:30:05")], pattern)
        except ValueError:
            continue
        return date if date.year >= 1900 else None
    return None
