"""Reversed Hebrew from PDFs: the final-letter signs, the per-line decision and the repair."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from deepsearch.text.reversed_hebrew import (
    Signs,
    fix_reversed_hebrew,
    signs,
    to_reading_order,
)

BODY = [
    "על כל יום איחור בהחזרה משלמים קנס של שקל אחד לספר",
    "מנויים יכולים לשאול עד חמישה ספרים בבת אחת",
    "באולם הקריאה שומרים על שקט ואין להכניס אוכל",
]


def visual(line: str) -> str:
    """A line as a PDF in visual order stores it (the repair is its own inverse)."""
    return to_reading_order(line)


# ---------------------------------------------------------------- signs


def test_normal_hebrew_has_only_normal_signs() -> None:
    # שלום: final ם last; מנויים: plain מ first, final ם last; ספר, כל, על: no sign.
    assert signs("שלום מנויים ספר") == Signs(normal=3, reversed=0)


def test_reversed_hebrew_has_only_reversed_signs() -> None:
    assert signs("רפס םייונמ םולש") == Signs(normal=0, reversed=3)


@pytest.mark.parametrize("text", ['מנכ"ל', "פרופ'", "צה״ל", "פרופ׳ כהן", 'תשפ"ה'])
def test_acronyms_and_abbreviations_give_no_reversed_sign(text: str) -> None:
    assert signs(text).reversed == 0


def test_one_letter_words_and_other_scripts_give_no_sign() -> None:
    assert signs("ו ם report 2026 café") == Signs()


def test_niqqud_doesnt_hide_a_final_letter() -> None:
    assert signs("שָׁלוֹם") == Signs(normal=1, reversed=0)


# ---------------------------------------------------------------- the repair of one line


def test_a_reversed_hebrew_line_is_put_in_reading_order() -> None:
    assert to_reading_order("םלוע םולש") == "שלום עולם"


def test_english_words_and_numbers_keep_their_order_in_a_hebrew_line() -> None:
    # On the page: "פגישה עם Dan Cohen בשעה 10:30", stored left to right.
    assert to_reading_order("10:30 העשב Dan Cohen םע השיגפ") == "פגישה עם Dan Cohen בשעה 10:30"


def test_brackets_are_mirrored() -> None:
    assert to_reading_order("(3 רדח) השיגפ") == "פגישה (חדר 3)"


def test_a_hebrew_phrase_in_an_english_line_turns_on_its_own() -> None:
    assert to_reading_order("the class constructor (הקלחמה יאנב) is called") == (
        "the class constructor (בנאי המחלקה) is called"
    )


def test_niqqud_stays_on_its_letter() -> None:
    assert to_reading_order(visual("שָׁלוֹם עוֹלָם")) == "שָׁלוֹם עוֹלָם"


# ---------------------------------------------------------------- the page


def test_normal_text_is_unchanged() -> None:
    page = "\n".join(BODY)
    assert fix_reversed_hebrew(page) == page


def test_a_reversed_page_is_repaired_line_by_line() -> None:
    page = "\n".join(visual(line) for line in BODY)
    assert fix_reversed_hebrew(page) == "\n".join(BODY)


def test_a_reversed_line_on_a_normal_page_is_repaired_alone() -> None:
    page = [*BODY, visual("שלום לכל המנויים החדשים")]
    assert fix_reversed_hebrew("\n".join(page)).split("\n") == [*BODY, "שלום לכל המנויים החדשים"]


def test_a_line_without_signs_follows_its_page() -> None:
    no_signs = "ספר אחד"  # no final or plain form at either end of a word
    assert signs(no_signs) == Signs()
    reversed_page = [visual(line) for line in BODY] + [visual(no_signs)]
    assert fix_reversed_hebrew("\n".join(reversed_page)).split("\n")[-1] == no_signs
    normal_page = [*BODY, no_signs]
    assert fix_reversed_hebrew("\n".join(normal_page)).split("\n")[-1] == no_signs


def test_one_odd_word_doesnt_flip_a_normal_line() -> None:
    page = "\n".join([*BODY, "הצעה קצרה מאת יב"])  # "יב" ends in a plain form: one reversed sign
    assert fix_reversed_hebrew(page) == page


def test_a_short_page_with_too_few_signs_is_left_alone() -> None:
    assert fix_reversed_hebrew("םע") == "םע"  # one sign: not enough to judge


@pytest.mark.parametrize(
    "text", ["Hello, world!", "Invoice INV-2024-11 (paid)", "", "\n\n", "1.9.2026 - 31.8.2027"]
)
def test_text_without_hebrew_is_unchanged(text: str) -> None:
    assert fix_reversed_hebrew(text) == text


# ---------------------------------------------------------------- properties

_HEBREW_LETTER = st.characters(min_codepoint=0x05D0, max_codepoint=0x05EA)
_NIQQUD = st.sampled_from(["\u05b0", "\u05b4", "\u05b8", "\u05bc", "\u05c1", "\u05c2"])
_HEBREW_WORD = st.lists(
    st.tuples(_HEBREW_LETTER, st.lists(_NIQQUD, max_size=2)), min_size=1, max_size=8
).map(lambda letters: "".join(letter + "".join(marks) for letter, marks in letters))
_LATIN_WORD = st.text("abcdefXYZé", min_size=1, max_size=6)
_NUMBER = st.from_regex(r"\d{1,4}([.,:/-]\d{1,4})?", fullmatch=True)
_PUNCTUATION = st.sampled_from(list(" ,.;:-()[]\"'?!״׳־"))
_LINE = st.lists(st.one_of(_HEBREW_WORD, _LATIN_WORD, _NUMBER, _PUNCTUATION), max_size=12).map(
    " ".join
)


@given(_LINE)
def test_the_repair_is_its_own_inverse(line: str) -> None:
    assert to_reading_order(to_reading_order(line)) == line


@given(st.lists(st.one_of(_HEBREW_WORD, _PUNCTUATION), max_size=12).map(" ".join))
def test_reversing_hebrew_swaps_its_signs(text: str) -> None:
    before, after = signs(text), signs(to_reading_order(text))
    assert (after.normal, after.reversed) == (before.reversed, before.normal)


@given(st.text())
def test_any_text_gives_text_of_the_same_length(text: str) -> None:
    assert len(fix_reversed_hebrew(text)) == len(text)
