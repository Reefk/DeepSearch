"""The "no answer" signs (search/trust.py) and the raw lists hybrid search keeps for them."""

from collections.abc import Sequence

import pytest

from deepsearch.search.fusion import Linear
from deepsearch.search.hybrid import HybridSearch
from deepsearch.search.results import FileHit
from deepsearch.search.trust import NoAnswerRule, Signals, rule_for, signals
from deepsearch.store.filters import Scope


def hit(path: str, score: float) -> FileHit:
    return FileHit(path, score, 0, "page", 1, 1, f"text of {path}")


class Fixed:
    """A search that always returns the same list."""

    def __init__(self, hits: Sequence[FileHit]) -> None:
        self._hits = list(hits)

    def search(self, query: str, top: int = 10, *, scope: Scope | None = None) -> list[FileHit]:
        return self._hits[:top]


def test_signals_come_from_each_lists_own_scores() -> None:
    meaning = [hit("a", 0.9), hit("b", 0.5), hit("c", 0.3)]
    words = [hit("a", 12.0), hit("d", 4.0)]

    found = signals({"meaning": meaning, "words": words})

    assert found.top_meaning == 0.9
    assert found.top_words == 12.0
    assert found.gap_meaning == pytest.approx(0.9 - (0.5 + 0.3) / 2)
    assert found.agree is True


def test_the_gap_compares_with_the_next_ten_only() -> None:
    meaning = [hit("top", 1.0)] + [hit(f"f{i}", 0.5) for i in range(10)] + [hit("far", 0.0)]
    assert signals({"meaning": meaning}).gap_meaning == pytest.approx(0.5)  # "far" not counted


def test_a_missing_or_empty_list_gives_none() -> None:
    assert signals({}) == Signals(None, None, None, None)
    only_one = signals({"meaning": [hit("a", 0.7)], "words": []})
    assert only_one == Signals(top_meaning=0.7, top_words=None, gap_meaning=None, agree=None)


def test_different_top_files_disagree() -> None:
    found = signals({"meaning": [hit("a", 0.8)], "words": [hit("b", 3.0)]})
    assert found.agree is False


def test_name_search_gives_only_the_name_sign() -> None:
    found = signals({"name": [hit("a", 1.0), hit("b", 0.5)]})
    assert found == Signals(None, None, None, None, top_name=1.0)


RULE = NoAnswerRule(max_meaning=0.33)


def signs(coverage: float | None, meaning: float | None) -> Signals:
    return Signals(meaning, 5.0, 0.1, False, coverage)


@pytest.mark.parametrize(
    ("coverage", "meaning", "hidden"),
    [
        (0.5, 0.25, True),  # a word in no file and a weak match: nothing answers it
        (1.0, 0.25, False),  # every word is in the files: a code, found by its words
        (0.5, 0.40, False),  # a paraphrase: other words than the files, but close in meaning
        (0.5, 0.33, False),  # the cut-off itself is not below it
        (None, 0.25, False),  # no keyword search: one sign is not enough
        (0.5, None, False),  # no meaning search
    ],
)
def test_the_rule_needs_both_signs(
    coverage: float | None, meaning: float | None, hidden: bool
) -> None:
    assert RULE.hides(signs(coverage, meaning)) is hidden


@pytest.mark.parametrize(
    ("name", "hidden"),
    [(None, True), (0.5, True), (1.0, False), (1.5, False)],
)
def test_a_name_with_every_word_is_an_answer(name: float | None, hidden: bool) -> None:
    """ "recipe" is in the name of recipe-tomato-soup.md, but in no file's text."""
    lists = {"meaning": [hit("a", 0.21)]}
    if name is not None:
        lists["name"] = [hit("a", name)]

    assert RULE.hides(signals(lists, coverage=0.0)) is hidden


def test_each_model_and_vector_size_has_its_own_cutoff() -> None:
    assert rule_for("Snowflake/snowflake-arctic-embed-l-v2.0", 512) == RULE
    assert rule_for("Snowflake/snowflake-arctic-embed-l-v2.0", 256) is None  # other cosines
    assert rule_for("some/new-model", 768) is None  # not measured: results shown as before
    assert RULE.describe() == "missing word and cosine < 0.33"


def test_fused_top_is_high_while_the_raw_scores_stay_low() -> None:
    """The reason the threshold uses raw scores (ROADMAP Phase 7): min-max fusion scales each
    query's lists to 0..1, so even a weak best match scores near the top of the fused scale."""
    meaning = [hit("weak", 0.21), hit("weaker", 0.19), hit("weakest", 0.18)]
    words = [hit("weak", 0.4)]
    search = HybridSearch(
        {"meaning": Fixed(meaning), "words": Fixed(words)},
        Linear(weights={"meaning": 0.7, "words": 0.3}),
    )

    ranked = search.ranked("anything", top=3)

    assert ranked.hits[0].path == "weak"
    assert ranked.hits[0].score == pytest.approx(1.0)  # fused: looks like a perfect match
    found = signals(ranked.lists, coverage=0.5)  # half the query's words are in no file
    assert found.top_meaning == 0.21  # raw: the weak match it really is
    assert RULE.hides(found)  # so: "No results found", whatever the fused score says
    assert ranked.hits == search.search("anything", top=3)  # search() is ranked().hits
