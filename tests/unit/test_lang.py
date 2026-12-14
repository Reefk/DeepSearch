"""Tests for language detection: known cases and property-based checks."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from deepsearch.text.lang import (
    HEBREW_SHARE,
    LATIN_SHARE,
    NO_LETTERS,
    Language,
    detect,
    direction,
)

HEBREW = "אבגדהוזחטיכלמנסעפצקרשת"
NIQQUD = [chr(c) for c in range(0x05B0, 0x05C8)]
ASCII_LETTERS = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("שלום עולם, זה מסמך בעברית", "he"),
        ("שָׁלוֹם עוֹלָם", "he"),
        ("Hello world, this is English", "en"),
        ("café résumé", "en"),
        ("דוח Q3 של INV-2024-11 report summary", "mixed"),
        ("12345 2024-11-05 !?", "en"),
        ("", "en"),
        ("   \n\t", "en"),
        ("日本語 текст", "en"),  # other scripts are ignored
        ("אבגד" * 4 + "abcd", "he"),  # 16 of 20 letters: exactly the Hebrew threshold
        ("אבגד" + "abcd" * 4, "en"),  # 4 of 20 letters: exactly the English threshold
        ("אבגד" * 3 + "abcd" * 2, "mixed"),  # 12 of 20: 0.6
        ("אבגד" * 4 + "abcde", "mixed"),  # 16 of 21 is just under 0.8
        ("אבגד" + "abcd" * 4 + "א", "mixed"),  # 5 of 21 is just over 0.2
    ],
)
def test_known_cases(text: str, expected: Language) -> None:
    assert detect(text) == expected


def test_thresholds() -> None:
    assert HEBREW_SHARE == 0.8
    assert LATIN_SHARE == 0.2
    assert NO_LETTERS == "en"


@given(st.text())
def test_any_text_gives_one_of_three(text: str) -> None:
    assert detect(text) in ("he", "en", "mixed")


@given(
    st.text(alphabet=HEBREW + " 0123456789.,!", min_size=1).filter(
        lambda t: any(c in HEBREW for c in t)
    )
)
def test_hebrew_letters_only_is_hebrew(text: str) -> None:
    assert detect(text) == "he"


@given(st.text(alphabet=ASCII_LETTERS + " 0123456789.,!"))
def test_ascii_letters_only_is_english(text: str) -> None:
    assert detect(text) == "en"


@given(st.text(alphabet=HEBREW + ASCII_LETTERS + " 0123"), st.data())
def test_niqqud_never_changes_the_result(text: str, data: st.DataObject) -> None:
    marked = "".join(
        char + data.draw(st.text(alphabet="".join(NIQQUD), max_size=2)) if char in HEBREW else char
        for char in text
    )
    assert detect(marked) == detect(text)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Acme מבקשים SLA של 99.9% זמינות במקום 99.5%", "rtl"),  # starts in English, mostly Hebrew
        ("# הערה בעברית\ndef total(items):\n    return sum(items)", "ltr"),  # code, Hebrew on top
        ("שלום abcd", "rtl"),  # 4 letters each: a tie reads right to left
        ("12.5.2026 - 31.8.2027", "ltr"),  # no letters
        ("", "ltr"),
    ],
)
def test_direction_goes_by_most_letters_not_the_first(text: str, expected: str) -> None:
    assert direction(text) == expected
