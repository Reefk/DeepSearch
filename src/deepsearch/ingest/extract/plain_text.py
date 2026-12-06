"""Plain text and Markdown files: detect the encoding, then split into paragraphs."""

import codecs
import re
import unicodedata
from pathlib import Path

import charset_normalizer

from deepsearch.ingest.extract.base import ExtractionError, Locator, Segment, clean_text
from deepsearch.ingest.fs import fs_path

# Byte-order marks, longest first: the UTF-32 LE mark starts with the UTF-16 LE one.
_BOMS = (
    (codecs.BOM_UTF32_LE, "utf-32"),
    (codecs.BOM_UTF32_BE, "utf-32"),
    (codecs.BOM_UTF8, "utf-8-sig"),
    (codecs.BOM_UTF16_LE, "utf-16"),
    (codecs.BOM_UTF16_BE, "utf-16"),
)


def extract_text_file(path: Path) -> list[Segment]:
    """Paragraphs (separated by blank lines), each with its first and last line number."""
    data = Path(fs_path(path)).read_bytes()
    return paragraphs(clean_text(decode(data)))


def decode(data: bytes) -> str:
    """Bytes to text, without assuming UTF-8 or any single language.

    1. A byte-order mark names the encoding.
    2. Valid UTF-8 (the common case today) is taken as UTF-8. Text with NUL bytes is not trusted
       here: it is usually UTF-16 without a mark.
    3. Otherwise ``charset-normalizer`` picks the most likely encoding (e.g. cp1252 for old Western
       files, cp1255 for old Hebrew ones), with our tie-breaker (see :func:`_guess`).
    """
    for bom, encoding in _BOMS:
        if data.startswith(bom):
            return data.decode(encoding, errors="replace")
    if b"\x00" not in data:
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            pass
    return _guess(data)


def _guess(data: bytes) -> str:
    """The most likely decoding of a file in an old single-byte encoding.

    Old encodings are ambiguous: charset-normalizer often gives cp1250 and cp1252 exactly the same
    score (and picks cp1250, turning "crème" into "crčme"), and on a very short file almost every
    code page ties. Among the candidates that tie with the best one, prefer the decoding with the
    fewest implausible words, then one of our languages' encodings.
    """
    matches = list(charset_normalizer.from_bytes(data))
    if not matches:
        raise ExtractionError("Not a text file, or its encoding couldn't be detected")

    def score(match: charset_normalizer.CharsetMatch) -> tuple[float, float]:
        return round(match.percent_chaos, 1), round(match.percent_coherence, 1)

    tied = [(match, str(match)) for match in matches if score(match) == score(matches[0])]

    def rank(candidate: tuple[charset_normalizer.CharsetMatch, str]) -> tuple[int, int]:
        match, text = candidate
        preference = min(
            (PREFERRED_LEGACY_ENCODINGS.index(name) for name in match.could_be_from_charset
             if name in PREFERRED_LEGACY_ENCODINGS),
            default=len(PREFERRED_LEGACY_ENCODINGS),
        )  # fmt: skip
        return implausible_words(text), preference

    return min(tied, key=rank)[1]  # min() keeps charset-normalizer's order among equals


PREFERRED_LEGACY_ENCODINGS = ("cp1252", "cp1255")
"""Old Windows encodings of the product's languages (English, then Hebrew): only break ties."""

_WORD = re.compile(r"[^\W\d_]{2,}")  # runs of two or more letters, in any script


def implausible_words(text: str) -> int:
    """Count words real text almost never has — the marks of a wrong encoding guess:

    * letters from two scripts in one word (``cafי``: a Latin file read as Hebrew);
    * a Latin word made only of accented letters (``åáõ``: a Hebrew file read as Latin).
    """
    count = 0
    for word in _WORD.findall(text):
        scripts = {_script(char) for char in word}
        if len(scripts) > 1 or (scripts == {"LATIN"} and _no_ascii(word)):
            count += 1
    return count


def _script(char: str) -> str:
    """The first word of the character's Unicode name: LATIN, HEBREW, CYRILLIC, ARABIC…"""
    return unicodedata.name(char, "UNKNOWN").split(" ")[0]


def _no_ascii(word: str) -> bool:
    return not any(char.isascii() for char in word)


def paragraphs(text: str) -> list[Segment]:
    """Split on blank lines. Lines keep their indentation; trailing spaces are dropped."""
    segments: list[Segment] = []
    block: list[str] = []
    first_line = 0
    for number, line in enumerate(text.split("\n"), start=1):
        if line.strip():
            if not block:
                first_line = number
            block.append(line.rstrip())
        elif block:
            segments.append(_segment(block, first_line))
            block = []
    if block:
        segments.append(_segment(block, first_line))
    return segments


def _segment(lines: list[str], first_line: int) -> Segment:
    return Segment("\n".join(lines), Locator("line", first_line, first_line + len(lines) - 1))
