"""Chunking: paragraph first, size limit, overlap, locators, any language (ADR-004)."""

import itertools
import unicodedata
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from deepsearch.ingest.extract import Locator, Segment, extract
from deepsearch.text.chunker import Chunk, chunk_segments

CORPUS = Path(__file__).parents[1] / "fixtures" / "corpus" / "en"


def words(text: str) -> int:
    """Fake tokenizer: one token per word (the real one comes with the model, task 6)."""
    return len(text.split())


def characters(text: str) -> int:
    """Fake tokenizer for text without spaces: one token per character."""
    return len(text)


def block(text: str, number: int) -> Segment:
    return Segment(text, Locator("paragraph", number, number))


def sentence(name: str, length: int = 10) -> str:
    return " ".join(f"{name}_{n}" for n in range(length)) + "."


def test_short_paragraphs_are_merged_up_to_the_limit() -> None:
    segments = [block("one two three", 1), block("four five", 2), block("six", 3)]
    assert chunk_segments(segments, words, max_tokens=10, overlap_tokens=2) == [
        Chunk("one two three\n\nfour five\n\nsix", Locator("paragraph", 1, 3), tokens=6)
    ]


def test_a_paragraph_that_fits_is_never_split() -> None:
    first, second = sentence("a", 30), sentence("b", 30)
    chunks = chunk_segments(
        [block(first, 1), block(second, 2)], words, max_tokens=50, overlap_tokens=10
    )
    # The second paragraph doesn't fit next to the first, so it starts a new chunk. The first one is
    # longer than the overlap, so nothing is repeated.
    assert [c.text for c in chunks] == [first, second]
    assert [c.locator for c in chunks] == [Locator("paragraph", 1, 1), Locator("paragraph", 2, 2)]


def test_a_short_paragraph_at_a_cut_is_repeated_as_overlap() -> None:
    body, heading, next_body = sentence("a", 30), "Section two", sentence("b", 40)
    segments = [block(body, 1), block(heading, 2), block(next_body, 3)]
    chunks = chunk_segments(segments, words, max_tokens=50, overlap_tokens=10)
    assert [c.text for c in chunks] == [f"{body}\n\n{heading}", f"{heading}\n\n{next_body}"]
    assert [c.locator for c in chunks] == [Locator("paragraph", 1, 2), Locator("paragraph", 2, 3)]


def test_keeping_a_paragraph_whole_wins_over_overlap() -> None:
    segments = [block(sentence("a", 30), 1), block("Section two", 2), block(sentence("b", 49), 3)]
    chunks = chunk_segments(segments, words, max_tokens=50, overlap_tokens=10)
    assert chunks[-1].text == sentence("b", 49)  # no room for the heading next to it


def test_a_long_paragraph_is_cut_at_sentence_ends_with_overlap() -> None:
    sentences = [sentence(f"s{n}") for n in range(10)]  # 10 words each
    chunks = chunk_segments(
        [block(" ".join(sentences), 1)], words, max_tokens=35, overlap_tokens=10
    )
    # 3 sentences fit in 35 tokens; each next chunk repeats the last sentence of the one before.
    groups = [(0, 3), (2, 5), (4, 7), (6, 9), (8, 10)]
    assert [c.text for c in chunks] == [" ".join(sentences[a:b]) for a, b in groups]


def test_a_long_paragraph_continues_after_a_heading() -> None:
    long_paragraph = " ".join(sentence(f"s{n}") for n in range(10))
    chunks = chunk_segments(
        [block("Chapter three", 1), block(long_paragraph, 2)],
        words,
        max_tokens=35,
        overlap_tokens=0,
    )
    assert chunks[0].text == "Chapter three\n\n" + " ".join(sentence(f"s{n}") for n in range(3))
    assert chunks[0].locator == Locator("paragraph", 1, 2)


def test_text_file_line_numbers_are_narrowed_to_the_chunk() -> None:
    lines = [" ".join(f"l{line}_{n}" for n in range(10)) for line in range(10)]  # no sentence ends
    segment = Segment("\n".join(lines), Locator("line", 10, 19))
    chunks = chunk_segments([segment], words, max_tokens=30, overlap_tokens=0)
    assert [c.text for c in chunks] == [
        "\n".join(lines[0:3]),
        "\n".join(lines[3:6]),
        "\n".join(lines[6:9]),
        lines[9],
    ]
    assert [(c.locator.start, c.locator.end) for c in chunks] == [
        (10, 12),
        (13, 15),
        (16, 18),
        (19, 19),
    ]


def test_line_numbers_stay_right_after_blank_lines_inside_a_segment() -> None:
    text = sentence("a", 20) + "\n\n\n" + sentence("b", 20)  # e.g. a PDF-like segment with a gap
    chunks = chunk_segments(
        [Segment(text, Locator("line", 5, 8))], words, max_tokens=25, overlap_tokens=0
    )
    assert [(c.locator.start, c.locator.end) for c in chunks] == [(5, 5), (8, 8)]


def test_pages_are_merged_into_a_page_range() -> None:
    pages = [
        Segment("short page one", Locator("page", 1, 1)),
        Segment("page two", Locator("page", 2, 2)),
    ]
    [chunk] = chunk_segments(pages, words, max_tokens=50, overlap_tokens=5)
    assert chunk.locator == Locator("page", 1, 2)


def test_a_cut_word_block_keeps_its_block_number() -> None:
    long_block = " ".join(sentence(f"s{n}") for n in range(10))
    chunks = chunk_segments([block(long_block, 7)], words, max_tokens=35, overlap_tokens=5)
    assert len(chunks) > 1
    assert {c.locator for c in chunks} == {Locator("paragraph", 7, 7)}


def test_formatting_inside_a_segment_is_kept() -> None:
    table = "Item | Price\nTea | 4.50\nCake | 12.00"
    code = "    indented code\n        more indented"
    [chunk] = chunk_segments(
        [block(table, 1), block(code, 2)], words, max_tokens=50, overlap_tokens=0
    )
    assert chunk.text == f"{table}\n\n{code}"


def test_text_without_spaces_is_cut_into_slices() -> None:
    text = "字" * 100
    chunks = chunk_segments([block(text, 1)], characters, max_tokens=32, overlap_tokens=0)
    assert all(c.tokens <= 32 for c in chunks)
    assert "".join(c.text for c in chunks) == text


def test_chinese_sentence_ends_are_cut_points() -> None:
    text = "今天天气很好。" * 20  # no spaces after 。
    chunks = chunk_segments([block(text, 1)], characters, max_tokens=30, overlap_tokens=0)
    assert all(c.text.endswith("。") and c.tokens <= 30 for c in chunks)
    assert "".join(c.text for c in chunks) == text


def test_a_letter_keeps_its_niqqud_when_text_without_spaces_is_cut() -> None:
    text = "שָׁלוֹם" * 30  # letters with combining vowel marks, no spaces
    chunks = chunk_segments([block(text, 1)], characters, max_tokens=32, overlap_tokens=0)
    assert len(chunks) > 1
    assert not any(unicodedata.combining(c.text[0]) for c in chunks)
    assert "".join(c.text for c in chunks) == text


def test_hebrew_and_mixed_text_is_kept_exactly() -> None:
    text = "סיכום הפגישה: התקציב של Q3 אושר ב-15%. שָׁלוֹם"
    [chunk] = chunk_segments([block(text, 1)], words, max_tokens=50, overlap_tokens=5)
    assert chunk.text == text


@pytest.mark.parametrize(
    "segments",
    [[], [block("   \n  ", 1)], [block("", 1), block("\n", 2)]],
    ids=["none", "blank", "empty"],
)
def test_no_text_gives_no_chunks(segments: list[Segment]) -> None:
    assert chunk_segments(segments, words, max_tokens=10, overlap_tokens=0) == []


@pytest.mark.parametrize(("max_tokens", "overlap_tokens"), [(0, 0), (10, 6), (10, -1)])
def test_impossible_sizes_are_refused(max_tokens: int, overlap_tokens: int) -> None:
    with pytest.raises(ValueError, match="max_tokens"):
        chunk_segments(
            [block("text", 1)], words, max_tokens=max_tokens, overlap_tokens=overlap_tokens
        )


def test_one_file_uses_one_kind_of_locator() -> None:
    segments = [block("a", 1), Segment("b", Locator("page", 1, 1))]
    with pytest.raises(ValueError, match="same kind"):
        chunk_segments(segments, words, max_tokens=10, overlap_tokens=0)


def test_a_huge_paragraph_is_not_counted_over_and_over() -> None:
    """The tokenizer is the slow part: a long text must be counted a few times at most, not once
    per piece (which would make a big log file take minutes)."""
    text = "\n".join(f"line {n} of a long log file" for n in range(5000))
    counted = 0

    def counting_words(piece: str) -> int:
        nonlocal counted
        counted += len(piece)
        return words(piece)

    chunk_segments(
        [Segment(text, Locator("line", 1, 5000))], counting_words, max_tokens=400, overlap_tokens=50
    )
    assert counted <= 4 * len(text)


@pytest.mark.parametrize(
    "path",
    sorted(path for path in CORPUS.rglob("*") if path.is_file()),
    ids=lambda path: path.relative_to(CORPUS).as_posix(),
)
def test_every_corpus_file_is_chunked_without_losing_words(path: Path) -> None:
    segments = extract(path)
    chunks = chunk_segments(segments, words, max_tokens=64, overlap_tokens=8)
    assert all(c.tokens == words(c.text) <= 64 for c in chunks)
    assert {w for c in chunks for w in c.text.split()} == {
        w for s in segments for w in s.text.split()
    }


@st.composite
def documents(draw: st.DrawFn) -> list[Segment]:
    """Paragraphs of sentences whose words are numbered w0, w1, w2... in reading order."""
    numbers = itertools.count()
    segments: list[Segment] = []
    for index in range(draw(st.integers(1, 6))):
        sentences = [
            " ".join(f"w{next(numbers)}" for _ in range(draw(st.integers(1, 25)))) + "."
            for _ in range(draw(st.integers(1, 5)))
        ]
        separator = draw(st.sampled_from([" ", "\n"]))
        segments.append(block(separator.join(sentences), index + 1))
    return segments


def word_numbers(text: str) -> list[int]:
    return [int(word.rstrip(".")[1:]) for word in text.split()]


@settings(deadline=None)
@given(documents(), st.integers(4, 40), st.data())
def test_chunks_cover_everything_in_order_within_the_limits(
    segments: list[Segment], max_tokens: int, data: st.DataObject
) -> None:
    overlap = data.draw(st.integers(0, max_tokens // 2))
    chunks = chunk_segments(segments, words, max_tokens=max_tokens, overlap_tokens=overlap)
    total = sum(words(s.text) for s in segments)

    ranges: list[tuple[int, int]] = []
    for chunk in chunks:
        numbers = word_numbers(chunk.text)
        assert chunk.tokens == len(numbers) <= max_tokens
        assert numbers == list(range(numbers[0], numbers[-1] + 1))  # one unbroken stretch
        ranges.append((numbers[0], numbers[-1]))

    assert ranges[0][0] == 0
    assert ranges[-1][1] == total - 1
    for (start, end), (next_start, next_end) in itertools.pairwise(ranges):
        assert start < next_start <= end + 1  # moves forward, no gap
        assert next_end > end
        assert end + 1 - next_start <= overlap  # repeated words stay within the overlap
    for a, b in itertools.pairwise(chunks):
        assert a.locator.start <= b.locator.start

    for segment in segments:  # a paragraph that fits is inside one chunk
        numbers = word_numbers(segment.text)
        if len(numbers) <= max_tokens:
            assert any(start <= numbers[0] and numbers[-1] <= end for start, end in ranges)
