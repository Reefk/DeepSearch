"""Unbury's icon, drawn in code: a page coming out of the ground. Drawn at the exact size Windows
asks for (it depends on the screen's scaling), so it is always sharp, and the repository holds no
image file. The smallest sizes get a simpler drawing: a bigger page, and no lines of text on it,
which would only blur.

Each pixel is sampled 4 x 4 times and gets the average of the colours there, which smooths the
edges (anti-aliasing)."""

import math
import struct
import zlib
from dataclasses import dataclass

SKY = (255, 233, 199)
SMALL_SKY = (255, 206, 138)  # darker, so that a tiny white page stands out
PAGE = (255, 255, 255)
FOLD = (242, 163, 58)
TEXT = (224, 98, 58)
SOIL = (181, 80, 43)
DEEP_SOIL = (110, 44, 27)
SAMPLES = 4
SMALL = 28
"""Up to this many pixels, the simpler drawing."""
TILT = math.radians(9)
"""The page leans to the left."""

Colour = tuple[int, int, int]
Pixel = tuple[int, int, int, int]
"""Red, green, blue, alpha; 0-255 each."""


@dataclass(frozen=True, slots=True)
class Drawing:
    """Places are shares of the icon's side, from its top left corner."""

    left: float
    right: float
    top: float
    fold: float
    """The size of the page's folded corner."""
    lines: tuple[tuple[float, float, float], ...]
    """The text on the page: each line's left and right end, and its height."""
    ground: float
    deep_ground: float
    sky: Colour


DETAILED = Drawing(
    0.31, 0.71, 0.13, 0.133, ((0.41, 0.615, 0.355), (0.41, 0.537, 0.455)), 0.62, 0.79, SKY
)
SIMPLE = Drawing(0.26, 0.76, 0.12, 0.19, (), 0.66, 0.84, SMALL_SKY)
LINE_WIDTH = 0.026
"""Half of a text line's thickness."""


def render(size: int) -> list[list[Pixel]]:
    """The icon as ``size`` rows of ``size`` pixels, top row first."""
    if size < 8:
        raise ValueError(f"icon size {size} is too small to draw")
    drawing = SIMPLE if size <= SMALL else DETAILED
    rows: list[list[Pixel]] = []
    step = 1 / SAMPLES
    for row in range(size):
        line: list[Pixel] = []
        for col in range(size):
            red = green = blue = inside = 0
            for sy in range(SAMPLES):
                for sx in range(SAMPLES):
                    # Sample point in 0..1 units of the icon.
                    x = (col + (sx + 0.5) * step) / size
                    y = (row + (sy + 0.5) * step) / size
                    if _in_rounded_square(x, y):
                        r, g, b = _colour(drawing, x, y)
                        red, green, blue, inside = red + r, green + g, blue + b, inside + 1
            alpha = round(inside / (SAMPLES * SAMPLES) * 255)
            n = inside or 1
            line.append((round(red / n), round(green / n), round(blue / n), alpha))
        rows.append(line)
    return rows


def icon_resource(size: int) -> bytes:
    """The icon in the format of one image inside a .ico file (a 32-bit bitmap with alpha), which
    Windows' ``CreateIconFromResourceEx`` reads from memory."""
    pixels = render(size)
    mask_row = ((size + 31) // 32) * 4  # 1 bit per pixel, rows padded to 4 bytes
    header = struct.pack(
        "<IiiHHIIiiII",
        40,  # header size
        size,
        size * 2,  # the colour image and the mask, stacked
        1,  # planes
        32,  # bits per pixel
        0,  # no compression
        size * size * 4 + mask_row * size,
        0,
        0,
        0,
        0,
    )
    colour = bytearray()
    for line in reversed(pixels):  # bitmaps store the bottom row first
        for r, g, b, a in line:
            colour += bytes((b, g, r, a))
    mask = bytes(mask_row * size)  # all zero: the alpha channel decides transparency
    return header + bytes(colour) + mask


def png(size: int) -> bytes:
    """The icon as a PNG file."""
    rows = b"".join(b"\0" + bytes(v for pixel in line for v in pixel) for line in render(size))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        )

    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)  # 8 bits a channel, with alpha
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


def _in_rounded_square(x: float, y: float) -> bool:
    radius = 0.24
    # Distance from the inner rectangle whose corners are the rounding circles' centres.
    dx = max(radius - x, 0.0, x - (1 - radius))
    dy = max(radius - y, 0.0, y - (1 - radius))
    return dx * dx + dy * dy <= radius * radius


def _colour(drawing: Drawing, x: float, y: float) -> Colour:
    """What is drawn at a point, from front to back."""
    wave = math.sin(2 * math.pi * x)
    if y > drawing.deep_ground - 0.025 * wave:
        return DEEP_SOIL
    if y > drawing.ground - 0.032 * wave:
        return SOIL
    # Turn the point back by the page's tilt; the page is then an upright rectangle.
    dx, dy = x - 0.5, y - 0.47
    px = 0.5 + dx * math.cos(TILT) - dy * math.sin(TILT)
    py = 0.47 + dx * math.sin(TILT) + dy * math.cos(TILT)
    if not (drawing.left <= px <= drawing.right and py >= drawing.top):
        return drawing.sky
    across = px - (drawing.right - drawing.fold)
    down = py - drawing.top
    if across > 0 and down < drawing.fold:
        return FOLD if down >= across else drawing.sky
    for start, end, height in drawing.lines:
        if _segment_distance(px, py, (start, height), (end, height)) <= LINE_WIDTH:
            return TEXT
    return PAGE


def _segment_distance(x: float, y: float, a: tuple[float, float], b: tuple[float, float]) -> float:
    ax, ay = a
    bx, by = b
    length = (bx - ax) ** 2 + (by - ay) ** 2
    t = max(0.0, min(1.0, ((x - ax) * (bx - ax) + (y - ay) * (by - ay)) / length))
    return math.hypot(x - (ax + t * (bx - ax)), y - (ay + t * (by - ay)))
