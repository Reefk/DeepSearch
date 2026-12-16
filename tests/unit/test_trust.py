"""The "no answer" signs (search/trust.py) and the raw lists hybrid search keeps for them."""

from collections.abc import Sequence

import pytest

from deepsearch.search.fusion import Linear
from deepsearch.search.hybrid import HybridSearch
from deepsearch.search.results import FileHit
from deepsearch.search.trust import Signals, signals


def hit(path: str, score: float) -> FileHit:
    return FileHit(path, score, 0, "page", 1, 1, f"text of {path}")


class Fixed:
    """A search that always returns the same list."""

    def __init__(self, hits: Sequence[FileHit]) -> None:
        self._hits = list(hits)

    def search(self, query: str, top: int = 10) -> list[FileHit]:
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


def test_name_search_is_not_a_signal() -> None:
    assert signals({"name": [hit("a", 1.0)]}) == Signals(None, None, None, None)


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
    assert signals(ranked.lists).top_meaning == 0.21  # raw: the weak match it really is
    assert ranked.hits == search.search("anything", top=3)  # search() is ranked().hits
