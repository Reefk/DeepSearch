"""Tests for the English normalizer: known cases and property-based checks."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from deepsearch.text.english import EnglishNormalizer

N = EnglishNormalizer()


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Invoice", ["invoice"]),
        ("INVOICE invoice", ["invoice", "invoice"]),  # duplicates are kept
        ("cafe", ["cafe"]),
        ("café", ["cafe"]),
        ("Café", ["cafe"]),
        ("CAFÉ", ["cafe"]),
        ("résumé", ["resume"]),
        ("INV-2024-11", ["inv202411", "inv", "2024", "11"]),
        ("3.12", ["312", "3", "12"]),
        ("v2.0.1", ["v201", "v2", "0", "1"]),
        ("a/b", ["ab", "a", "b"]),
        # Each part between slashes is also whole: a code inside a path or link is found alone.
        ("S4/S19-Max", ["s4s19max", "s19max", "s4", "s19", "max"]),
        ("r/f_login1004/x", ["rflogin1004x", "flogin1004", "r", "f", "login1004", "x"]),
        ("12/03/2024", ["12032024", "12", "03", "2024"]),  # one piece per part: nothing new
        ("snake_case", ["snakecase", "snake", "case"]),
        ("10:30", ["1030", "10", "30"]),
        ("don't", ["dont", "don", "t"]),
        ("don\u2019t", ["dont", "don", "t"]),
        ("", []),
        ("   ", []),
        ("...", []),
        ("-- !! ??", []),
        ("end.", ["end"]),
        ("a--b", ["a", "b"]),  # two separators in a row do not join
        ("-abc-", ["abc"]),
        ("Report INV-2024-11 café", ["report", "inv202411", "inv", "2024", "11", "cafe"]),
        ("\uff29\uff2e\uff36", ["inv"]),  # full-width "INV", via NFKC
        ("Straße", ["strasse"]),  # casefold turns ß into ss
        ("שלום עולם", ["שלום", "עולם"]),  # Hebrew passes through as words
    ],
)
def test_known_terms(text: str, expected: list[str]) -> None:
    assert N.terms(text) == expected


def test_accent_variants_give_same_terms() -> None:
    assert N.terms("café") == N.terms("Café") == N.terms("CAFÉ") == N.terms("cafe")


def test_normalize_known_cases() -> None:
    assert N.normalize("  Hello\t\nWORLD  ") == "hello world"
    assert N.normalize("Café Résumé") == "cafe resume"


def test_language_code() -> None:
    assert N.lang == "en"


@given(st.text())
def test_normalize_is_idempotent(text: str) -> None:
    once = N.normalize(text)
    assert N.normalize(once) == once


@given(st.text())
def test_terms_are_symmetric(text: str) -> None:
    # The index sees raw text; a query may arrive already normalized.
    assert N.terms(N.normalize(text)) == N.terms(text)


@given(st.text())
def test_terms_never_crash_and_are_alphanumeric(text: str) -> None:
    for term in N.terms(text):
        assert term
        assert all(ch.isalnum() for ch in term)
