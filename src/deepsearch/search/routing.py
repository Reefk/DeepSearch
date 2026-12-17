"""Query routing (Phase 7): the keyword list's weight, chosen per query.

Hybrid search weighs keywords 0.3 and meaning 0.7 (ADR-006). That suits most questions, but not
codes: ``INV-2024-11``, ``E35`` or ``--dry-run`` mean nothing to the model, and only an exact
word match finds them. A query that holds a code gets a heavier keyword list (0.7 by default,
``search.code_lexical_weight``).

Measured on the four test sets (ADR-006, Phase 7 amendment): with keywords at 0.7, identifier
queries went from 0.809 to about 0.93 nDCG@10 and nothing else fell much; at 0.3, paraphrases
and cross-lingual questions stay where they do best. Rules for quoted phrases and questions were
tried too and left out: too few quoted queries to measure, and no gain for questions.

Phase 8 adds a second route, **cross-language**: a Hebrew query whose best match by meaning is an
English passage, or the other way round. Its words can't match the file's words, so the keyword
list only adds noise there: such a query weighs keywords less (0.15 by default,
``search.cross_lexical_weight``). It is told by the script of the top *meaning* passage, a list
the keyword weight doesn't change; the top fused result (tried in Phase 7) caught 7 of the 28
cross-language test questions, this rule 20, and flags 14 of the other 305 (ADR-009).
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass

from deepsearch.search.fusion import Fusion
from deepsearch.text.lang import detect

CODE = "code"
"""A query that holds a code: an invoice number, an error code, a version, a command flag."""
CROSS = "cross"
"""A query in one language whose best match by meaning is in the other (Hebrew / English)."""
PLAIN = "plain"
"""Any other query."""

_PUNCTUATION = "\"'()[],;?!"
_CODE_CHARACTERS = re.compile(r"[A-Za-z0-9\-_./:]+")
_LETTER = re.compile(r"[A-Za-z]")
_DIGIT = re.compile(r"\d")
_SNAKE_CASE = re.compile(r"\w+", re.ASCII)
_VERSION = re.compile(r"\d+(?:\.\d+){2,}")


def looks_like_code(query: str) -> bool:
    """Whether a word of ``query`` looks like a code: Latin letters and digits together
    (``INV-2024-11``, ``P60``, ``WPA3``), a command flag (``--dry-run``), a snake_case name
    (``order_not_found``) or a version or address (``2.18.3``, ``192.168.1.1``).

    A plain number (``2024``) or a word with a hyphen (``e-mail``) is not a code.
    """
    for token in query.split():
        word = token.strip(_PUNCTUATION)
        if word.startswith("--") and len(word) > 3:
            return True
        if _CODE_CHARACTERS.fullmatch(word) and _LETTER.search(word) and _DIGIT.search(word):
            return True
        if "_" in word.strip("_") and _SNAKE_CASE.fullmatch(word):
            return True
        if _VERSION.fullmatch(word):
            return True
    return False


def crosses_languages(query: str, top_passage: str | None) -> bool:
    """Whether ``query`` and ``top_passage`` (the best match by meaning) are in different
    languages: one Hebrew, the other English (:func:`deepsearch.text.lang.detect`). Mixed text,
    or a query or passage without letters, never crosses."""
    if top_passage is None or not _has_letters(query) or not _has_letters(top_passage):
        return False
    languages = {detect(query), detect(top_passage)}
    return languages == {"he", "en"}


def _has_letters(text: str) -> bool:
    return any(char.isalpha() for char in text)


def kind(query: str, top_passage: str | None = None) -> str:
    """The query's kind: :data:`CODE`, else :data:`CROSS` when it and ``top_passage`` (the best
    match by meaning, if known) are in different languages, else :data:`PLAIN`."""
    if looks_like_code(query):
        return CODE
    return CROSS if crosses_languages(query, top_passage) else PLAIN


@dataclass(frozen=True, slots=True)
class Route:
    """How one query is searched."""

    kind: str
    """:data:`CODE`, :data:`CROSS` or :data:`PLAIN`."""
    fusion: Fusion
    """The fusion, weighted for that kind."""


class Router:
    """Picks the fusion for each query by its kind (:func:`kind`)."""

    def __init__(self, fusions: Mapping[str, Fusion]) -> None:
        """``fusions`` by kind; :data:`PLAIN` is required, a kind not given uses it."""
        if PLAIN not in fusions:
            raise ValueError("the router needs a fusion for plain queries")
        self._fusions = dict(fusions)

    def route(self, query: str, top_passage: str | None = None) -> Route:
        """The route for ``query``; ``top_passage`` is the text of its best match by meaning,
        which tells a cross-language query (None: not known, never cross-language)."""
        found = kind(query, top_passage)
        return Route(kind=found, fusion=self._fusions.get(found, self._fusions[PLAIN]))
