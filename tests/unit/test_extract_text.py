"""Plain text and Markdown extraction: encodings, paragraphs, line locators, errors."""

import re
from pathlib import Path

import pytest
from corpus_content import DOCUMENTS, TextDoc
from corpus_content_he import HEBREW
from hypothesis import given
from hypothesis import strategies as st

from deepsearch.ingest import fs
from deepsearch.ingest.extract import ExtractionError, Locator, Segment, clean_text, extract
from deepsearch.ingest.extract.plain_text import decode, implausible_words, paragraphs

CORPUS = Path(__file__).parents[1] / "fixtures" / "corpus" / "en"
TEXT_DOCS = [doc for doc in DOCUMENTS if isinstance(doc, TextDoc)]


def expected_paragraphs(text: str) -> list[str]:
    """Written independently of the extractor: split on blank lines, drop trailing spaces."""
    blocks = re.split(r"\n[ \t]*\n", text.replace("\r\n", "\n"))
    return [
        "\n".join(line.rstrip() for line in block.strip("\n").split("\n"))
        for block in blocks
        if block.strip()
    ]


# ---------------------------------------------------------------- the fixture corpus


@pytest.mark.parametrize("doc", TEXT_DOCS, ids=lambda doc: doc.name)
def test_corpus_files_come_back_as_their_paragraphs(doc: TextDoc) -> None:
    segments = extract(CORPUS / doc.name)
    assert [s.text for s in segments] == expected_paragraphs(doc.text)


def test_a_cp1252_file_is_decoded_correctly() -> None:
    text = "\n".join(s.text for s in extract(CORPUS / "personal/reviews/cafe-review.txt"))
    assert "Le Petit Café" in text
    assert "�" not in text  # no replacement characters


def test_a_utf8_bom_is_removed() -> None:
    first = extract(CORPUS / "travel/packing-list-iceland.txt")[0]
    assert not first.text.startswith("﻿")


# ---------------------------------------------------------------- encodings


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "utf-16-be", "utf-32"])
def test_unicode_encodings_keep_every_script(encoding: str) -> None:
    text = "שלום עולם — café, naïve, 東京, Привет"
    data = text.encode(encoding)
    if encoding == "utf-16-be":
        data = b"\xfe\xff" + data  # with its byte-order mark
    assert decode(data) == text


@pytest.mark.parametrize(
    ("text", "encoding"),
    [
        # cp1250 and cp1252 score exactly the same here; cp1252 must win.
        ("Le café était fermé. Nous avons marché jusqu'à la rivière, très déçus.", "cp1252"),
        ("crème brûlée", "cp1252"),
        # Old Hebrew files (Phase 5 relies on this): long and very short.
        ("שלום עולם, זהו מסמך בעברית שנשמר בקידוד ישן של חלונות. הוא כולל כמה משפטים.", "cp1255"),
        ("קובץ קצר", "cp1255"),
    ],
)
def test_legacy_windows_encodings_are_detected(text: str, encoding: str) -> None:
    assert decode(text.encode(encoding)) == text


@pytest.mark.parametrize(
    ("text", "count"),
    [
        ("plain English words", 0),
        ("café crème naïve", 0),
        ("שלום עולם", 0),
        ("cafי", 1),  # Latin and Hebrew in one word
        ("÷åáõ ÷öø", 2),  # Hebrew bytes read as cp1252: accented letters only
    ],
)
def test_implausible_words(text: str, count: int) -> None:
    assert implausible_words(text) == count


def test_any_bytes_give_text_or_an_extraction_error() -> None:
    data = bytes(range(256)) * 20
    try:
        result = decode(data)
    except ExtractionError:
        return
    assert isinstance(result, str)


# ---------------------------------------------------------------- paragraphs and locators


def test_paragraphs_have_their_line_numbers() -> None:
    text = "Title\n\nfirst line\nsecond line\n\n\n\nlast\n"
    assert paragraphs(text) == [
        Segment("Title", Locator("line", 1, 1)),
        Segment("first line\nsecond line", Locator("line", 3, 4)),
        Segment("last", Locator("line", 8, 8)),
    ]


def test_windows_line_endings_give_the_same_result(tmp_path: Path) -> None:
    (tmp_path / "unix.txt").write_bytes(b"a\nb\n\nc\n")
    (tmp_path / "windows.txt").write_bytes(b"a\r\nb\r\n\r\nc\r\n")
    assert extract(tmp_path / "unix.txt") == extract(tmp_path / "windows.txt")


def test_whitespace_lines_separate_paragraphs_and_indentation_is_kept() -> None:
    assert [s.text for s in paragraphs("a  \n   \n    code\n\tmore")] == ["a", "    code\n\tmore"]


@pytest.mark.parametrize("content", [b"", b"\n\n  \n\t\n"])
def test_a_file_without_text_gives_no_segments(tmp_path: Path, content: bytes) -> None:
    (tmp_path / "empty.txt").write_bytes(content)
    assert extract(tmp_path / "empty.txt") == []


@given(st.text())
def test_no_visible_character_is_lost(text: str) -> None:
    cleaned = clean_text(text)
    segments = paragraphs(cleaned)
    assert "".join("".join(s.text.split()) for s in segments) == "".join(cleaned.split())
    starts = [s.locator.start for s in segments]
    assert starts == sorted(starts)
    assert all(s.locator.start <= s.locator.end for s in segments)


# ---------------------------------------------------------------- clean_text


def test_clean_text_unifies_line_breaks_and_drops_control_characters() -> None:
    assert clean_text("a\r\nb\rc\x0cd\N{LINE SEPARATOR}e") == "a\nb\nc\nd\ne"
    assert clean_text("tab\tkept\x00\x07\x1b gone") == "tab\tkept gone"


def test_clean_text_keeps_every_script_and_accent() -> None:
    text = 'שָׁלוֹם צה"ל — Café 東京 ﬁ'
    assert clean_text(text) == text


# ---------------------------------------------------------------- errors and paths


def test_an_unknown_file_type_is_an_extraction_error(tmp_path: Path) -> None:
    (tmp_path / "photo.heic").write_bytes(b"\xff\xd8")
    with pytest.raises(ExtractionError, match=r"No extractor for \.heic"):
        extract(tmp_path / "photo.heic")


def test_a_missing_file_is_an_extraction_error(tmp_path: Path) -> None:
    with pytest.raises(ExtractionError, match="Can't read the file"):
        extract(tmp_path / "gone.txt")


def test_upper_case_extensions_and_long_paths_work(tmp_path: Path) -> None:
    folder = tmp_path.joinpath(*["a-folder-with-a-long-name-" + "x" * 24] * 6)
    Path(fs.fs_path(folder)).mkdir(parents=True)
    file = folder / "NOTES.TXT"
    assert len(str(file)) > 260
    Path(fs.fs_path(file)).write_text("deep text", encoding="utf-8")
    assert [s.text for s in extract(file)] == ["deep text"]


@pytest.mark.parametrize(
    "doc", [doc for doc in HEBREW if isinstance(doc, TextDoc)], ids=lambda doc: doc.name
)
def test_hebrew_corpus_files_come_back_as_their_paragraphs(doc: TextDoc) -> None:
    """Including the one saved in windows-1255."""
    segments = extract(CORPUS.parent / "he" / doc.name)
    assert [s.text for s in segments] == expected_paragraphs(doc.text)
