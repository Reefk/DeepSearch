"""Tests for the Normalizer lookup."""

import pytest

from deepsearch.text.english import EnglishNormalizer
from deepsearch.text.normalize import Normalizer, get_normalizer


@pytest.mark.parametrize("lang", ["en", None, "xx", "he", ""])
def test_unknown_or_missing_language_gets_english(lang: str | None) -> None:
    normalizer = get_normalizer(lang)
    assert normalizer.lang == "en"
    assert isinstance(normalizer, EnglishNormalizer)


def test_normalizer_satisfies_protocol() -> None:
    normalizer: Normalizer = get_normalizer("en")
    assert normalizer.normalize("  Café  ") == "cafe"
    assert normalizer.terms("Café") == ["cafe"]
