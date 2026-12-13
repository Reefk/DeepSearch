"""The tray icon, drawn in code: a terracotta rounded square with a cream magnifying glass. Drawn
at the exact size Windows asks for (it depends on the screen's scaling), so it is always sharp, and
the repository holds no image file.

Each pixel is sampled 4 x 4 times; the share of samples inside a shape is its coverage, which
smooths the edges (anti-aliasing)."""

import math
import struct

BACKGROUND = (201, 100, 66)  # terracotta, the page's accent colour (--accent in app.css)
FOREGROUND = (250, 249, 245)  # cream
SAMPLES = 4

Pixel = tuple[int, int, int, int]
"""Red, green, blue, alpha; 0-255 each."""


def render(size: int) -> list[list[Pixel]]:
    """The icon as ``size`` rows of ``size`` pixels, top row first."""
    if size < 8:
        raise ValueError(f"icon size {size} is too small to draw")
    rows: list[list[Pixel]] = []
    step = 1 / SAMPLES
    for row in range(size):
        line: list[Pixel] = []
        for col in range(size):
            inside_square = 0
            on_glass = 0
            for sy in range(SAMPLES):
                for sx in range(SAMPLES):
                    # Sample point in 0..1 units of the icon.
                    x = (col + (sx + 0.5) * step) / size
                    y = (row + (sy + 0.5) * step) / size
                    if _in_rounded_square(x, y):
                        inside_square += 1
                        if _on_magnifier(x, y):
                            on_glass += 1
            total = SAMPLES * SAMPLES
            alpha = inside_square / total
            glass = on_glass / inside_square if inside_square else 0.0
            r, g, b = (_mix(bg, fg, glass) for bg, fg in zip(BACKGROUND, FOREGROUND, strict=True))
            line.append((r, g, b, round(alpha * 255)))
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


def _mix(background: int, foreground: int, share: float) -> int:
    return round(background + (foreground - background) * share)


def _in_rounded_square(x: float, y: float) -> bool:
    radius = 0.24
    # Distance from the inner rectangle whose corners are the rounding circles' centres.
    dx = max(radius - x, 0.0, x - (1 - radius))
    dy = max(radius - y, 0.0, y - (1 - radius))
    return dx * dx + dy * dy <= radius * radius


def _on_magnifier(x: float, y: float) -> bool:
    # The glass: a ring around (0.44, 0.44).
    ring = math.hypot(x - 0.44, y - 0.44)
    if 0.15 <= ring <= 0.245:
        return True
    # The handle: a thick segment from the ring towards the bottom-right corner.
    return _segment_distance(x, y, (0.61, 0.61), (0.76, 0.76)) <= 0.06


def _segment_distance(x: float, y: float, a: tuple[float, float], b: tuple[float, float]) -> float:
    ax, ay = a
    bx, by = b
    length = (bx - ax) ** 2 + (by - ay) ** 2
    t = max(0.0, min(1.0, ((x - ax) * (bx - ax) + (y - ay) * (by - ay)) / length))
    return math.hypot(x - (ax + t * (bx - ax)), y - (ay + t * (by - ay)))
