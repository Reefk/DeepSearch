"""Tests for the Normalizer lookup."""

import pytest

from deepsearch.text.hebrew import HebrewNormalizer
from deepsearch.text.normalize import Normalizer, get_normalizer


@pytest.mark.parametrize("lang", ["en", None, "xx", "he", ""])
def test_every_language_gets_the_same_word_by_word_normalizer(lang: str | None) -> None:
    # The rules follow each word's script, not the chunk's language tag, so a chunk tagged "en"
    # and a Hebrew query still turn the same text into the same words.
    normalizer = get_normalizer(lang)
    assert isinstance(normalizer, HebrewNormalizer)
    assert normalizer is get_normalizer(None)


def test_normalizer_satisfies_protocol() -> None:
    normalizer: Normalizer = get_normalizer("en")
    assert normalizer.normalize("  Café  ") == "cafe"
    assert normalizer.terms("Café") == ["cafe"]


def test_each_prefix_mode_has_its_own_normalizer() -> None:
    assert get_normalizer(None, "none").terms("ובבית") == ["ובבית"]
    assert get_normalizer(None, "rules").terms("ובבית") == ["ובבית", "בבית", "בית"]


def test_an_unknown_prefix_mode_is_refused() -> None:
    with pytest.raises(ValueError, match="prefix mode"):
        HebrewNormalizer("stem")  # type: ignore[arg-type]  # the wrong value is the point
