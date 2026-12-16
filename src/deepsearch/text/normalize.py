"""Text normalization for keyword search: the `Normalizer` interface and its lookup.

Why this exists, in simple words: the keyword index and the user's query must
turn text into the SAME words. If the index stores "cafe" but the query keeps
"Café", the search finds nothing. So both sides call the same normalizer
(symmetric normalization). Never write a second, slightly different version of
this logic for queries.

Since Phase 5 one normalizer serves every language, word by word by script
(:class:`~deepsearch.text.hebrew.HebrewNormalizer`): a chunk's language can be wrong or mixed, and
the query's language is not known, so choosing the rules per word is what keeps both sides equal.
"""

from typing import Protocol

from deepsearch.text.hebrew import DEFAULT_PREFIX_MODE, HebrewNormalizer, PrefixMode


class Normalizer(Protocol):
    """What every language implementation must offer."""

    lang: str  # language code, e.g. "en"

    def normalize(self, text: str) -> str:
        """Cleaned text with the same words (used for snippets and highlighting)."""
        ...

    def terms(self, text: str) -> list[str]:
        """The words for the keyword index, in order, duplicates kept."""
        ...

    def term_groups(self, text: str) -> list[list[str]]:
        """Each word of ``text`` once, with every form the keyword index may hold for it."""
        ...


_NORMALIZERS: dict[PrefixMode, HebrewNormalizer] = {}


def get_normalizer(lang: str | None, prefixes: PrefixMode = DEFAULT_PREFIX_MODE) -> Normalizer:
    """Return the normalizer for text in any language.

    ``lang`` is accepted for the callers' sake but does not choose the rules: every word is
    handled by its script, so a chunk tagged "en" and a query in Hebrew still get the same words.
    ``prefixes`` says how Hebrew prefixes are handled (:data:`~deepsearch.text.hebrew.PrefixMode`);
    the keyword index records the mode it was built with, and searches it with the same one.
    """
    if prefixes not in _NORMALIZERS:
        if prefixes == "model":
            # Option B: a model, loaded (and on first use downloaded) only when asked for.
            from deepsearch.models.hebrew_lemmas import DictaLemmatizer

            _NORMALIZERS[prefixes] = HebrewNormalizer(prefixes, DictaLemmatizer.load())
        else:
            _NORMALIZERS[prefixes] = HebrewNormalizer(prefixes)
    return _NORMALIZERS[prefixes]
