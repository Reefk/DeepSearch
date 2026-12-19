"""The chunk-cache benchmark's own logic (the real runs are by hand, on built indexes)."""

from collections.abc import Sequence

from bench_chunk_cache import (
    NEW_PARAGRAPH,
    append_paragraph,
    cached_tokens,
    change_one_word,
    count_repeats,
    delete_middle_paragraph,
    insert_near_start,
    measure_edits,
)

from deepsearch.ingest.extract import Locator, Segment
from deepsearch.text.chunker import Chunk

LOC = Locator("paragraph", 1, 1)


def _chunk(text: str, tokens: int = 10) -> Chunk:
    return Chunk(text, LOC, tokens)


def _segments(*texts: str) -> list[Segment]:
    return [Segment(text, LOC) for text in texts]


def test_a_chunk_seen_in_another_content_is_a_hit() -> None:
    result = count_repeats([["title a", "shared", "own a"], ["title b", "shared", "own b"]])

    assert (result.contents, result.chunks, result.repeated_chunks) == (2, 6, 1)
    assert result.contents_with_repeats == 1
    assert result.repeated_chars == len("shared")


def test_a_first_chunk_never_gives_or_takes_a_vector() -> None:
    # The first chunk is embedded with its file's title, which no other file has.
    result = count_repeats([["same start", "x"], ["same start", "y"], ["z", "same start"]])

    assert result.repeated_chunks == 0


def test_a_chunk_repeated_inside_one_content_is_embedded_once() -> None:
    result = count_repeats([["title", "table header", "table header"]])

    assert result.repeated_chunks == 1


def test_no_chunks_means_no_share() -> None:
    result = count_repeats([[]])

    assert (result.contents, result.chunk_share, result.char_share) == (0, 0.0, 0.0)


def test_cached_tokens_counts_unchanged_chunks() -> None:
    old = [_chunk("a", 5), _chunk("b", 7), _chunk("c", 9)]
    new = [_chunk("a", 5), _chunk("b", 7), _chunk("c changed", 9), _chunk("d", 4)]

    assert cached_tokens(old, new) == 5 + 7


def test_the_first_chunk_reuses_only_the_old_first_chunk() -> None:
    old = [_chunk("intro"), _chunk("body")]

    assert cached_tokens(old, [_chunk("body"), _chunk("intro")]) == 0
    assert cached_tokens(old, []) == 0


def test_the_edits_change_what_they_say() -> None:
    segments = _segments("first one", "second paragraph here", "third")

    assert append_paragraph(segments) == [*segments, Segment(NEW_PARAGRAPH, LOC)]
    assert insert_near_start(segments) == [segments[0], Segment(NEW_PARAGRAPH, LOC), *segments[1:]]
    assert change_one_word(segments) == _segments("first one", "second edited here", "third")
    assert delete_middle_paragraph(segments) == [segments[0], segments[2]]


def test_edits_that_dont_fit_a_short_file_are_skipped() -> None:
    assert change_one_word(_segments("one", "word")) is None
    assert delete_middle_paragraph(_segments("one", "two")) is None


def test_measure_edits_adds_up_per_edit() -> None:
    def chunk(segments: Sequence[Segment]) -> list[Chunk]:
        return [_chunk(segment.text) for segment in segments]  # one chunk per paragraph

    files = [_segments(*(f"paragraph {n} of the file" for n in range(6)))]

    results = measure_edits(files, chunk)

    append = results["append"]
    assert (append.files, append.tokens, append.cached) == (1, 70, 60)
    assert append.big_files == 1 and append.big_share == append.share
    assert results["change_one_word"].cached == 50  # one paragraph of six changed
