"""The steps around the page reader's two models (Phase 12): finding words in the first model's
answer, turning the second one's into text, and the reading order. The models themselves are tested
in tests/integration/test_page_reader_model.py."""

import numpy as np
import pytest
from PIL import Image

from deepsearch.models.page_reader import (
    PAGE_READERS,
    Word,
    ctc_text,
    detector_input,
    fix_abbreviation,
    get_page_reader,
    reading_order,
    recognizer_input,
    straight_quotes,
    word_boxes,
)
from deepsearch.models.registry import ModelError


def mask(*boxes: tuple[int, int, int, int]) -> np.ndarray:
    """A page with these (left, top, right, bottom) blocks of text pixels."""
    page = np.zeros((100, 200), dtype=bool)
    for left, top, right, bottom in boxes:
        page[top:bottom, left:right] = True
    return page


def line(*words: tuple[str, int], top: int = 0) -> list[Word]:
    """Words at these left edges, all on one line."""
    return [Word(text, (left, top, left + 40, top + 20)) for text, left in words]


def read(words: list[Word]) -> list[str]:
    return [" ".join(word.text for word in found) for found in reading_order(words)]


# --- finding the words ---------------------------------------------------------------------------


def test_each_separate_block_is_a_word_with_a_wider_box() -> None:
    boxes = word_boxes(mask((20, 10, 60, 20), (80, 10, 120, 20), (20, 50, 60, 60)), widen=1.3)

    # A 39 x 9 rectangle through the pixels' middles: 351 * 1.3 / 96 = 4.75 pixels wider all around.
    assert sorted(boxes) == [(15, 5, 65, 25), (15, 45, 65, 65), (75, 5, 125, 25)]


def test_pixels_that_touch_by_a_corner_are_one_word() -> None:
    assert len(word_boxes(mask((20, 10, 40, 20), (40, 20, 60, 30)), widen=1.0)) == 1


def test_a_shape_whose_arms_meet_further_down_is_one_word() -> None:
    """Two runs in every row, joined only by the last one: a U."""
    shape = mask((20, 10, 30, 40), (60, 10, 70, 40), (20, 40, 70, 50))

    assert len(word_boxes(shape, widen=0.5)) == 1


def test_specks_are_not_words() -> None:
    assert word_boxes(mask((20, 10, 22, 11), (50, 50, 51, 51)), widen=1.3) == []


def test_an_empty_page_has_no_words() -> None:
    assert word_boxes(mask(), widen=1.3) == []


# --- the models' input and output ----------------------------------------------------------------


def test_the_detector_gets_sides_that_are_multiples_of_32() -> None:
    assert detector_input(Image.new("RGB", (100, 33))).shape == (1, 3, 64, 128)


def test_a_word_picture_is_48_high_and_white_at_the_right() -> None:
    values = recognizer_input(Image.new("RGB", (20, 10), "black"), 128)

    assert values.shape == (3, 48, 128)
    assert values[:, :, :96].max() == -1  # the word: 20 x 10 becomes 96 x 48
    assert values[:, :, 96:].min() == 1


def test_repeated_steps_are_one_letter_and_a_blank_keeps_doubles() -> None:
    charset = ["", "a", "b", " "]
    classes = [1, 1, 0, 1, 2, 2, 3, 0, 1]
    steps = np.full((len(classes), 4), 0.1, dtype=np.float32)
    steps[np.arange(len(classes)), classes] = 0.7

    text, sure = ctc_text(steps, charset)

    assert text == "aab a"
    assert sure == pytest.approx([0.7] * 5)


def test_quote_marks_have_one_form() -> None:
    assert straight_quotes("צה\u05f4ל") == 'צה"ל'
    assert straight_quotes("צה''ל") == 'צה"ל'
    assert straight_quotes("ג\u05f3ירפה") == "ג'ירפה"


@pytest.mark.parametrize(
    ("read_as", "meant"),
    [("דויח", 'דו"ח'), ("(עויד)", '(עו"ד)'), ("וכוי.", "וכו'."), ("סיפור", "סיפור"), ("", "")],
)
def test_common_abbreviations_get_their_quote_mark_back(read_as: str, meant: str) -> None:
    assert fix_abbreviation(read_as) == meant


# --- reading order -------------------------------------------------------------------------------


def test_an_english_line_reads_from_the_left() -> None:
    assert read(line(("files", 100), ("Search", 0), ("fast", 200))) == ["Search files fast"]


def test_a_hebrew_line_reads_from_the_right() -> None:
    assert read(line(("עולם", 0), ("שלום", 100))) == ["שלום עולם"]


def test_an_english_phrase_in_a_hebrew_line_keeps_its_order() -> None:
    words = line(("היום", 0), ("New", 100), ("York", 200), ("העיר", 300))

    assert read(words) == ["העיר New York היום"]


def test_a_number_inside_the_phrase_stays_in_it_and_one_after_it_does_not() -> None:
    words = line(("2025", 0), ("Windows", 100), ("11", 200), ("Pro", 300), ("גרסת", 400))

    assert read(words) == ["גרסת Windows 11 Pro 2025"]


def test_a_hebrew_word_in_an_english_line() -> None:
    assert read(line(("The", 0), ("word", 100), ("שלום", 200), ("means", 300), ("peace", 400))) == [
        "The word שלום means peace"
    ]


def test_lines_go_from_top_to_bottom_also_when_a_little_crooked() -> None:
    first = [Word("one", (0, 0, 40, 20)), Word("two", (100, 6, 140, 26))]

    assert read([*line(("three", 0), top=40), *first]) == ["one two", "three"]


def test_an_empty_page_has_no_lines() -> None:
    assert reading_order([]) == []


# --- the registry --------------------------------------------------------------------------------


def test_an_unknown_reader_names_the_known_ones() -> None:
    with pytest.raises(ModelError, match="paddleocr-hebrew"):
        get_page_reader("nothing")


def test_the_readers_may_be_used_commercially_and_are_pinned() -> None:
    for spec in PAGE_READERS.values():
        assert spec.commercial_use and spec.revision in spec.key
