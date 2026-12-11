"""Text normalization for keyword search, one `Normalizer` per language.

Why this exists, in simple words: the keyword index and the user's query must
turn text into the SAME words. If the index stores "cafe" but the query keeps
"Café", the search finds nothing. So both sides call the same normalizer
(symmetric normalization). Never write a second, slightly different version of
this logic for queries.

Phase 5 adds Hebrew as a second implementation. Callers only use
`get_normalizer(lang)`, so they do not change when a new language arrives.
"""

from typing import Protocol


class Normalizer(Protocol):
    """What every language implementation must offer."""

    lang: str  # language code, e.g. "en"

    def normalize(self, text: str) -> str:
        """Cleaned text with the same words (used for snippets and highlighting)."""
        ...

    def terms(self, text: str) -> list[str]:
        """The words for the keyword index, in order, duplicates kept."""
        ...


def get_normalizer(lang: str | None) -> Normalizer:
    """Return the normalizer for a language code.

    Today only English exists. It is also returned for `None` (language not
    detected) and for any language we do not know yet, so callers never have to
    handle a missing normalizer. Phase 5 adds "he" here without changing callers.
    """
    from deepsearch.text.english import EnglishNormalizer

    return EnglishNormalizer()
