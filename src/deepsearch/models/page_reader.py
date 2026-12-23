"""Reads the text in a picture of a page: OCR for scans (Phase 12, ADR-012).

The models are paddleocr-hebrew's (Apache-2.0; Hebrew and English), run by ONNX Runtime. The code
around them is our own, with numpy and Pillow only: the project's package needs OpenCV, whose wheel
holds FFmpeg (LGPL), and pyclipper.

A page is read in three steps:

1. **Find the words.** The first model gives every pixel the probability that it belongs to a
   word. Touching pixels above a threshold are one word (:func:`word_boxes`). The model marks
   words a little smaller than they are (that is how it keeps neighbours apart), so each box is
   widened by ``area * ratio / perimeter`` of its shape, the rule the model was trained with.
2. **Read each word.** The second model reads a word's picture, 48 pixels high, as a row of
   steps, each with a probability per character. The best character of each step, without
   repeats and blanks, is the word (:func:`ctc_text`).
3. **Put the words in reading order** (:func:`reading_order`): lines from top to bottom, and
   each line from right to left if it is Hebrew. An English phrase inside a Hebrew line keeps its
   own order.
"""

import itertools
import logging
import math
import threading
import unicodedata
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import numpy as np
from numpy.typing import NDArray
from PIL import Image

from deepsearch.models.registry import ModelError

log = logging.getLogger(__name__)

Floats = NDArray[np.float32]
Box = tuple[int, int, int, int]
"""Left, top, right, bottom, in pixels (right and bottom are outside)."""


@dataclass(frozen=True, slots=True)
class PageReaderSpec:
    name: str
    """Hugging Face repository with the ONNX files."""
    revision: str
    """Pinned commit (40 hex characters)."""
    detector_file: str
    recognizer_file: str
    charset_file: str
    """One character per line, in the order of the recognizer's classes."""
    license: str
    commercial_use: bool
    base_model: str
    threshold: float = 0.4
    """Pixels at least this likely to be text belong to a word."""
    widen: float = 1.3
    max_side: int = 1280
    """The page is shrunk to this many pixels on its long side to find the words. They are then
    read from the full-size picture."""

    def __post_init__(self) -> None:
        if len(self.revision) != 40:
            raise ValueError(f"{self.name}: pin a full commit, not {self.revision!r}")

    @property
    def key(self) -> str:
        return f"{self.name}@{self.revision}:{self.recognizer_file}"

    @property
    def files(self) -> list[str]:
        return [self.detector_file, self.recognizer_file, self.charset_file, "LICENSE", "NOTICE"]


PAGE_READERS: dict[str, PageReaderSpec] = {
    spec.name: spec
    for spec in [
        PageReaderSpec(
            name="Rivok/paddleocr-hebrew",
            revision="2df59d5205b392e22a2862275d637e442a90dc7d",
            detector_file="word-det/det.onnx",
            recognizer_file="server-svtrv2/ctc.onnx",
            charset_file="charset_v2f.txt",
            license="Apache-2.0",
            commercial_use=True,
            base_model="PaddlePaddle/PaddleOCR",
        ),
    ]
}
DEFAULT_PAGE_READER = "Rivok/paddleocr-hebrew"


def get_page_reader(name: str) -> PageReaderSpec:
    try:
        return PAGE_READERS[name]
    except KeyError:
        known = ", ".join(sorted(PAGE_READERS))
        raise ModelError(f"Unknown page reader {name!r}. Known: {known}") from None


@dataclass(frozen=True, slots=True)
class PageText:
    text: str
    """The lines of the page, in reading order. Empty if no text was found."""
    confidence: float
    """How sure the model is of the characters it read, 0..1 (their mean probability)."""


@dataclass(frozen=True, slots=True)
class Word:
    text: str
    box: Box


class PageReader(Protocol):
    @property
    def key(self) -> str:
        """The model's name and version: pages read by another one are read again."""
        ...

    def read(self, image: Image.Image, *, min_words: int = 1) -> PageText:
        """The text of the picture; none if fewer than ``min_words`` words are found in it
        (finding them is quick, reading them isn't)."""
        ...


class OnnxPageReader:
    """The two models, run by ONNX Runtime. Nothing loads before the first page; with
    ``download`` the files (~80 MB) are fetched then if they aren't in the local cache."""

    def __init__(
        self,
        spec: PageReaderSpec,
        *,
        threads: int | None = None,
        download: bool = False,
        folder: Path | None = None,
    ) -> None:
        self._spec = spec
        self._threads = threads
        self._download = download
        self._folder = folder
        self._loaded: tuple[Any, Any, list[str]] | None = None
        self._lock = threading.Lock()

    @property
    def key(self) -> str:
        return self._spec.key

    def read(self, image: Image.Image, *, min_words: int = 1) -> PageText:
        detector, recognizer, charset = self._models()
        page = image.convert("RGB")
        boxes = self._find(detector, page)
        if len(boxes) < min_words:
            return PageText("", 0.0)
        crops = [(box, page.crop(box)) for box in boxes]
        words: list[Word] = []
        sure: list[float] = []
        texts = _recognize(recognizer, charset, [crop for _, crop in crops])
        for (box, _), (text, scores) in zip(crops, texts, strict=True):
            text = fix_abbreviation(straight_quotes(text).strip())
            if text:
                words.append(Word(text, box))
                sure.extend(scores)
        lines = [" ".join(word.text for word in line) for line in reading_order(words)]
        return PageText("\n".join(lines), float(np.mean(sure)) if sure else 0.0)

    def _find(self, detector: Any, page: Image.Image) -> list[Box]:
        spec = self._spec
        scale = min(1.0, spec.max_side / max(page.size))
        width, height = (max(1, int(side * scale)) for side in page.size)
        small = page if scale == 1.0 else page.resize((width, height), Image.Resampling.BILINEAR)
        found = _run(detector, detector_input(small))[0, 0, :height, :width]
        boxes = word_boxes(found > spec.threshold, spec.widen)
        return [
            (
                max(0, int(left / scale)),
                max(0, int(top / scale)),
                min(page.width, int(right / scale)),
                min(page.height, int(bottom / scale)),
            )
            for left, top, right, bottom in boxes
        ]

    def _models(self) -> tuple[Any, Any, list[str]]:
        from deepsearch.models.onnx import make_session

        with self._lock:
            if self._loaded is None:
                spec = self._spec
                folder = self._folder or _folder(spec, download=self._download)
                charset = (folder / spec.charset_file).read_text(encoding="utf-8").splitlines()
                self._loaded = (
                    make_session(spec, folder / spec.detector_file, self._threads),
                    make_session(spec, folder / spec.recognizer_file, self._threads),
                    ["", *charset, " "],  # class 0 is "no character", the last one a space
                )
            return self._loaded


def is_downloaded(spec: PageReaderSpec) -> bool:
    try:
        _folder(spec, download=False)
    except ModelError:
        return False
    return True


def ensure_downloaded(spec: PageReaderSpec) -> Path:
    """The model's folder in the local cache, downloaded first if it isn't there."""
    return _folder(spec, download=True)


def _folder(spec: PageReaderSpec, *, download: bool) -> Path:
    """The model's folder in the local cache, downloaded first if it isn't there."""
    from huggingface_hub import snapshot_download

    def get(local_only: bool) -> Path:
        return Path(
            snapshot_download(
                spec.name,
                revision=spec.revision,
                allow_patterns=spec.files,
                local_files_only=local_only,
            )
        )

    needed = (spec.detector_file, spec.recognizer_file, spec.charset_file)
    try:
        folder = get(local_only=True)
        if all((folder / name).is_file() for name in needed):
            return folder
    except Exception as exc:  # not in the cache: the library has many kinds
        if not download:
            raise ModelError(f"The page reader {spec.name} is not downloaded: {exc}") from exc
    if not download:
        raise ModelError(f"The page reader {spec.name} is not downloaded completely")
    log.info("Downloading the page reader %s (about 80 MB)", spec.name)
    try:
        return get(local_only=False)
    except Exception as exc:  # no network, missing repository or version
        raise ModelError(f"The page reader {spec.name} could not be downloaded: {exc}") from exc


def _run(session: Any, values: Floats) -> Floats:
    return np.asarray(session.run(None, {session.get_inputs()[0].name: values})[0])


# --- 1. find the words ------------------------------------------------------------------------

_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)
_MIN_AREA = 3
_MIN_SIDE = 6
"""Smaller shapes are dirt, not words (pixels, on the shrunken page)."""


def detector_input(page: Image.Image) -> Floats:
    """The page as the detector reads it: sides a multiple of 32 (black added at the right and
    the bottom), colours normalized, channels first."""
    width, height = page.size
    full = np.zeros((-(-height // 32) * 32, -(-width // 32) * 32, 3), dtype=np.float32)
    full[:height, :width] = np.asarray(page, dtype=np.float32) / 255.0
    return ((full - _MEAN) / _STD).transpose(2, 0, 1)[None]


def word_boxes(mask: NDArray[np.bool_], widen: float) -> list[Box]:
    """A box around each group of touching pixels, widened by ``area * widen / perimeter``.

    Works on runs (a row's neighbouring True pixels) instead of pixels: a page has a few thousand
    runs but a million pixels, so plain Python is fast enough. Runs that touch in the next row,
    diagonally too, belong together (union-find).
    """
    padded = np.pad(mask, ((0, 0), (1, 1))).astype(np.int8)
    edges = np.diff(padded, axis=1)
    rows, starts = (part.tolist() for part in np.nonzero(edges == 1))
    ends = (np.nonzero(edges == -1)[1] - 1).tolist()  # the run's last pixel
    parent = list(range(len(rows)))

    def root(run: int) -> int:
        while parent[run] != run:
            parent[run] = parent[parent[run]]
            run = parent[run]
        return run

    above = 0  # the first run of the row above that can still touch
    for run, row in enumerate(rows):
        while above < run and (
            rows[above] < row - 1 or (rows[above] == row - 1 and ends[above] < starts[run] - 1)
        ):
            above += 1
        other = above
        while other < run and rows[other] == row - 1 and starts[other] <= ends[run] + 1:
            parent[root(run)] = root(other)
            other += 1

    outlines: dict[int, dict[int, tuple[int, int]]] = defaultdict(dict)
    for run, row in enumerate(rows):
        outline = outlines[root(run)]
        left, right = outline.get(row, (starts[run], ends[run]))
        outline[row] = (min(left, starts[run]), max(right, ends[run]))

    boxes: list[Box] = []
    for outline in outlines.values():
        area, perimeter = _measure(list(outline.values()))
        if area < _MIN_AREA:
            continue
        extra = area * widen / perimeter
        left = math.floor(min(left for left, _ in outline.values()) - extra)
        right = math.ceil(max(right for _, right in outline.values()) + extra) + 1
        top = math.floor(min(outline) - extra)
        bottom = math.ceil(max(outline) + extra) + 1
        if right - left >= _MIN_SIDE and bottom - top >= _MIN_SIDE:
            boxes.append((left, top, right, bottom))
    return boxes


def _measure(outline: Sequence[tuple[int, int]]) -> tuple[float, float]:
    """Area and perimeter of a shape given as the first and last pixel of each of its rows,
    measured through the middles of the pixels at its edge."""

    def step(a: int, b: int) -> float:
        """The way along the edge from one row to the next: straight down, or diagonally and then
        sideways."""
        across = abs(a - b)
        return 1.0 if across == 0 else across - 1 + math.sqrt(2)

    first, last = outline[0], outline[-1]
    area = 0.0
    perimeter = float(first[1] - first[0] + last[1] - last[0])
    for (left, right), (next_left, next_right) in itertools.pairwise(outline):
        area += (right - left + next_right - next_left) / 2
        perimeter += step(left, next_left) + step(right, next_right)
    return area, perimeter


# --- 2. read each word ------------------------------------------------------------------------

_HEIGHT = 48
_MAX_WIDTH = 1280
_WIDTH_STEP = 16
_BATCH = 16


def _recognize(
    session: Any, charset: Sequence[str], crops: Sequence[Image.Image]
) -> list[tuple[str, list[float]]]:
    """Each picture's text, with the probability of each of its characters. Pictures of the same
    width (rounded up to :data:`_WIDTH_STEP`) are read together."""
    read: list[tuple[str, list[float]]] = [("", [])] * len(crops)
    by_width: dict[int, list[int]] = defaultdict(list)
    for index, crop in enumerate(crops):
        if crop.width >= 2 and crop.height >= 2:
            wide = round(_HEIGHT * crop.width / crop.height)
            by_width[max(32, min(_MAX_WIDTH, -(-wide // _WIDTH_STEP) * _WIDTH_STEP))].append(index)
    for width, indexes in by_width.items():
        for start in range(0, len(indexes), _BATCH):
            batch = indexes[start : start + _BATCH]
            values = np.stack([recognizer_input(crops[index], width) for index in batch])
            for index, steps in zip(batch, _run(session, values), strict=True):
                read[index] = ctc_text(steps, charset)
    return read


def recognizer_input(crop: Image.Image, width: int) -> Floats:
    """A word as the recognizer reads it: 48 pixels high, white added at the right up to
    ``width``, blue-green-red, values -1..1, channels first."""
    own = max(1, min(width, round(_HEIGHT * crop.width / crop.height)))
    row = Image.new("RGB", (width, _HEIGHT), "white")
    row.paste(crop.resize((own, _HEIGHT), Image.Resampling.BILINEAR), (0, 0))
    values = np.asarray(row, dtype=np.float32)[:, :, ::-1] / 255.0
    return ((values - 0.5) / 0.5).transpose(2, 0, 1)


def ctc_text(steps: Floats, charset: Sequence[str]) -> tuple[str, list[float]]:
    """The text of one word, and the probability of each character. The model may repeat a
    character over several steps and puts class 0 ("nothing") between two equal letters."""
    best = steps.argmax(axis=1)
    new = (best != 0) & (best != np.concatenate(([-1], best[:-1])))
    at = np.nonzero(new)[0]
    return "".join(charset[int(best[i])] for i in at), [float(steps[i, best[i]]) for i in at]


# --- 3. reading order -------------------------------------------------------------------------

_QUOTES = str.maketrans({"״": '"', "“": '"', "”": '"', "׳": "'", "‘": "'", "’": "'"})  # noqa: RUF001


def straight_quotes(text: str) -> str:
    """One form for every quote mark; two single ones are a double one (צה''ל is צה"ל)."""
    return text.translate(_QUOTES).replace("''", '"')


_ABBREVIATIONS = {
    "עויד": 'עו"ד',
    "דויח": 'דו"ח',
    "דויחות": 'דו"חות',
    "צהיל": 'צה"ל',
    "ארהיב": 'ארה"ב',
    "בעימ": 'בע"מ',
    "בעים": 'בע"מ',
    "פרופי": "פרופ'",
    "וכוי": "וכו'",
}
"""The model reads the thin quote mark of an abbreviation as the thin letter yod. Only forms that
are no Hebrew words are put right (idea and most of the forms: paddleocr-hebrew, Apache-2.0)."""


def fix_abbreviation(word: str) -> str:
    core = word.strip(".,:;()")
    return word.replace(core, _ABBREVIATIONS[core]) if core in _ABBREVIATIONS else word


def reading_order(words: Sequence[Word]) -> list[list[Word]]:
    """The words as lines, top to bottom, each in the order it is read."""
    if not words:
        return []
    heights = sorted(word.box[3] - word.box[1] for word in words)
    near = max(5.0, heights[len(heights) // 2] / 2)
    lines: list[list[Word]] = []
    middle = 0.0
    for word in sorted(words, key=_middle):
        if lines and _middle(word) - middle <= near:
            lines[-1].append(word)
            middle = sum(map(_middle, lines[-1])) / len(lines[-1])
        else:
            lines.append([word])
            middle = _middle(word)
    return [_order(line) for line in lines]


def _middle(word: Word) -> float:
    return (word.box[1] + word.box[3]) / 2


def _order(line: Sequence[Word]) -> list[Word]:
    """One line in reading order; a run of words of the other direction, with the numbers between
    them, is turned around."""
    ordered = sorted(line, key=lambda word: word.box[0] + word.box[2])
    rtl = _is_hebrew_line(ordered)
    if rtl:
        ordered.reverse()
    result: list[Word] = []
    run: list[Word] = []  # words of the other direction
    waiting: list[Word] = []  # numbers and signs after them: part of the run if it goes on
    for word in ordered:
        own, other = _letters(word.text) if rtl else _letters(word.text)[::-1]
        if own:  # a Hebrew word with English in it (ה-CEO) is Hebrew
            result += [*reversed(run), *waiting, word]
            run, waiting = [], []
        elif other:
            run += [*waiting, word]
            waiting = []
        elif run:
            waiting.append(word)
        else:
            result.append(word)
    return [*result, *reversed(run), *waiting]


def _is_hebrew_line(line: Sequence[Word]) -> bool:
    """A line with Hebrew in it, even if a long English name has more letters. The exception is an
    English sentence that quotes a Hebrew word: English at both ends, and far more of it."""
    counts = [_letters(word.text) for word in line]
    hebrew, latin = (sum(count[side] for count in counts) for side in (0, 1))
    lettered = [count for count in counts if any(count)]
    if not hebrew:
        return False
    return bool(lettered[0][0] or lettered[-1][0]) or latin < 3 * hebrew


def _letters(text: str) -> tuple[int, int]:
    """How many letters are Hebrew, and how many are of another alphabet."""
    hebrew = sum(unicodedata.bidirectional(char) in ("R", "AL") for char in text)
    return hebrew, sum(char.isalpha() for char in text) - hebrew


# --- a stand-in for tests ---------------------------------------------------------------------


class FakePageReader:
    """A stand-in reader for tests: no download. It gives the pages it is shown the next texts of
    ``pages`` (then the last one again), and counts them."""

    def __init__(self, *pages: str, confidence: float = 0.95, key: str = "fake-reader") -> None:
        self._pages = pages or ("",)
        self._confidence = confidence
        self._key = key
        self.pages_read = 0

    @property
    def key(self) -> str:
        return self._key

    def read(self, image: Image.Image, *, min_words: int = 1) -> PageText:
        text = self._pages[min(self.pages_read, len(self._pages) - 1)]
        self.pages_read += 1
        return PageText(text, self._confidence if text else 0.0)
