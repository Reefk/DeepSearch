"""Trust: signs that a query has no real answer in the index (Phase 7).

Fusion ranks files, but its scores can't tell a good match from the least-bad one: min-max scaling
is relative to each query, so the top fused result always scores near 1. The signs of "nothing
really matches" come from each search's own, raw scores instead (ROADMAP Phase 7):

* ``top_meaning``: the best cosine similarity in meaning search. Model-specific: each model has
  its own range, so a threshold on it is measured per model.
* ``top_words``: the best BM25 score in keyword search (None when no indexed word of the query is
  found at all, a strong sign by itself).
* ``gap_meaning``: how far the best cosine stands above the mean of the next ten. A query with no
  answer tends to give a *flat* list, where the top result is no better than the rest (research
  radar 2026-12-16: the top score alone is a weak sign in recent papers).
* ``agree``: whether meaning and keyword search put the same file first.
* ``coverage``: the share of the query's words found anywhere in the index. A word that is in
  none of the files (a code that doesn't exist, "motorcycle" among car and home insurance) is a
  sign that nothing answers the query.

**The rule** (:class:`NoAnswerRule`, ADR-024), chosen from the numbers on four query sets: say
"No results found" when **a word of the query is in none of the files and the best meaning match
is weak** (cosine below the model's cut-off). Both are needed: a code is found by its words even
when its cosine is low, and a paraphrase uses words the files don't have but scores well by
meaning. It catches the clearly unrelated queries; a near miss ("kitten care" next to a puppy
file) stays, since it really is close in meaning.

A file whose **name** has every word of the query is an answer too, so nothing is hidden then
(amendment of 2026-12-22): ``recipe`` is in the name of ``recipe-tomato-soup.md`` but in no text,
and one word alone is always weak by meaning.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from deepsearch.search.hybrid import MEANING, NAME, PHOTO, PHOTO_TEXT, WORDS
from deepsearch.search.results import FileHit

ALL_WORDS = 1.0
"""Name search's score when every word of the query is in the file's name."""
GAP_DEPTH = 10
"""How many results after the first make up the "rest" that ``gap_meaning`` compares against."""


@dataclass(frozen=True, slots=True)
class Signals:
    """The raw-score signs for one query. None where a search didn't run or found nothing."""

    top_meaning: float | None
    top_words: float | None
    gap_meaning: float | None
    agree: bool | None
    """None unless both searches found something."""
    coverage: float | None = None
    """The share of the query's words found anywhere in the index; None without keyword search
    or for a query without words."""
    top_photo: float | None = None
    """The best photo's similarity to the query (Phase 10); None when no photo joined the
    results (``images.list_min_similarity``; ``images.min_similarity`` for the Images filter)."""
    top_name: float | None = None
    """The best name match: :data:`ALL_WORDS` or more when a name has every word of the query."""


def signals(lists: Mapping[str, Sequence[FileHit]], coverage: float | None = None) -> Signals:
    """The signals from each search's own list, by source name (raw scores, best first), and the
    query's word ``coverage`` (:func:`deepsearch.store.keywords.coverage`)."""
    meaning = list(lists.get(MEANING, ()))
    words = list(lists.get(WORDS, ()))
    photos = [*lists.get(PHOTO, ()), *lists.get(PHOTO_TEXT, ())]
    names = list(lists.get(NAME, ()))
    return Signals(
        top_photo=photos[0].score if photos else None,
        top_meaning=meaning[0].score if meaning else None,
        top_words=words[0].score if words else None,
        gap_meaning=_gap(meaning),
        agree=meaning[0].path == words[0].path if meaning and words else None,
        coverage=coverage,
        top_name=names[0].score if names else None,
    )


@dataclass(frozen=True, slots=True)
class NoAnswerRule:
    """Hides every result of a query that nothing in the index answers (see the module text)."""

    max_meaning: float
    """The model's cut-off: below it, the best meaning match counts as weak."""

    def hides(self, found: Signals) -> bool:
        """True when a word of the query is in none of the files and the best meaning match is
        weak. Never without both signs: no keyword search, or no meaning search, hides nothing.
        Never when photo search found a photo: it has its own cut-off, and a photo's text (its
        name and "Photo") is too short for the meaning cut-off (Phase 10). Never when a file's
        name has every word of the query."""
        return (
            found.top_photo is None
            and (found.top_name is None or found.top_name < ALL_WORDS)
            and found.coverage is not None
            and found.coverage < 1
            and found.top_meaning is not None
            and found.top_meaning < self.max_meaning
        )

    def describe(self) -> str:
        """For reports: ``missing word and cosine < 0.33``."""
        return f"missing word and cosine < {self.max_meaning:g}"


CUTOFFS: dict[tuple[str, int], float] = {
    # ADR-024, 2026-12-16: the end of the safe range on 4 sets (65 queries without an answer,
    # 229 with): catches 37%, hides 3 cross-language questions (nDCG@10 -0.0035 over all
    # answerable queries), 0.015 below the point where real paraphrases start being hidden.
    ("Snowflake/snowflake-arctic-embed-l-v2.0", 512): 0.33,
    # The CI model (tests and the quality gate only), on the 2 public sets (32 + 76 queries). Its
    # cosines sit in a narrow band (0.80-0.92): safe up to 0.8315, a paraphrase is hidden from
    # 0.8325. Kept low on purpose: catches 3 of 32 and hides one question that scored 0, enough
    # for CI to run the "No results found" path on every push.
    ("intfloat/multilingual-e5-small", 384): 0.82,
}
"""The meaning cut-off per model and vector size, measured with ``eval``. Cosines change with
the model and with shorter vectors, so a pair without a measured value has no rule: a new model
shows results as before until it is calibrated (ROADMAP Phase 7: re-calibrate on every model
change)."""


SURE: dict[tuple[str, int], float] = {
    # ADR-008 amendment, 2026-12-21: English test files + 58 and + 3,658 photos, 70 questions
    # about documents and 58 about photos. Under it: 76% of photo questions, 20% of document
    # questions (whose photo must still pass images.list_min_similarity to join).
    ("Snowflake/snowflake-arctic-embed-l-v2.0", 512): 0.28,
    # The CI model, on the quality gate's sets (test files + 58 photos): documents within 0.006
    # (English) and 0.002 (Hebrew) of their scores without photos; 0.83 kept them whole but cost
    # photo questions 0.03-0.04, and no value at all cost documents 0.016 and 0.025.
    ("intfloat/multilingual-e5-small", 384): 0.84,
}
"""Per model and vector size, the meaning score from which the documents clearly match the query,
so the first ``images.keep_documents`` results stay documents (``factory.WithPhotos``). Measured
like :data:`CUTOFFS`; a pair without a value keeps no document first."""


PHOTO_TEXT_MARGIN: dict[tuple[str, int], float] = {
    # ADR-012 amendment, 2026-12-23: 600 made-up screenshots beside the test files, 253 questions
    # with an answer in a document or a picture and 24 with one in a screenshot. At 0.03 the
    # Hebrew documents still lost 0.009, at 0.06 nothing lost anything, and all 24 were found.
    ("Snowflake/snowflake-arctic-embed-l-v2.0", 512): 0.06,
}
"""How much closer in meaning than the best document (and than :data:`SURE`) the text in a photo
must be to join the results when it doesn't have every word of the query. Not measured: no
margin."""


def sure_for(model: str, dims: int) -> float | None:
    """:data:`SURE` for this model at this vector size; None when none was measured."""
    return SURE.get((model, dims))


def rule_for(model: str, dims: int) -> NoAnswerRule | None:
    """The rule for this model at this vector size; None when none was measured."""
    cutoff = CUTOFFS.get((model, dims))
    return None if cutoff is None else NoAnswerRule(max_meaning=cutoff)


def _gap(hits: Sequence[FileHit]) -> float | None:
    """The best score minus the mean of the next :data:`GAP_DEPTH`; None with fewer than two."""
    rest = [hit.score for hit in hits[1 : GAP_DEPTH + 1]]
    if not rest:
        return None
    return hits[0].score - sum(rest) / len(rest)


def photo_text_margin(model: str, dims: int) -> float:
    return PHOTO_TEXT_MARGIN.get((model, dims), 0.0)
