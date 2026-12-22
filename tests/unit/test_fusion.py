"""Fusion (search/fusion.py) and hybrid search (search/hybrid.py), on small hand-computed
examples."""

import math
from collections.abc import Sequence

import pytest

from deepsearch.search.fusion import RRF, Fusion, Linear, ZScore
from deepsearch.search.hybrid import HybridSearch
from deepsearch.search.results import NAME_LOCATOR, FileHit
from deepsearch.search.routing import Router
from deepsearch.store.filters import Scope


def hit(path: str, score: float, chunk_id: int = 0) -> FileHit:
    return FileHit(path, score, chunk_id, "page", 1, 1, f"text of {path}")


def paths(hits: Sequence[FileHit]) -> list[str]:
    return [h.path for h in hits]


MEANING = [hit("a", 0.9, 1), hit("b", 0.8, 2), hit("c", 0.7, 3)]
WORDS = [hit("c", 12.0, 30), hit("d", 6.0, 40)]
LISTS = {"meaning": MEANING, "words": WORDS}


# ---------------------------------------------------------------- RRF


def test_rrf_adds_one_over_k_plus_rank_from_each_list() -> None:
    fused = {h.path: h.score for h in RRF(k=60).fuse(LISTS)}

    assert fused["a"] == pytest.approx(1 / 61)
    assert fused["b"] == pytest.approx(1 / 62)
    assert fused["c"] == pytest.approx(1 / 63 + 1 / 61)  # 3rd by meaning, 1st by words
    assert fused["d"] == pytest.approx(1 / 62)


def test_rrf_ranks_a_file_found_by_both_first_and_breaks_ties_by_path() -> None:
    assert paths(RRF().fuse(LISTS)) == ["c", "a", "b", "d"]  # b and d tie at 1/62: by path


def test_rrf_weights_scale_each_list() -> None:
    fused = {h.path: h.score for h in RRF(k=60, weights={"words": 0.5}).fuse(LISTS)}

    assert fused["c"] == pytest.approx(1 / 63 + 0.5 / 61)
    assert fused["d"] == pytest.approx(0.5 / 62)


# ---------------------------------------------------------------- z-score


def test_z_score_standardizes_each_list_and_fills_misses_with_its_lowest() -> None:
    fused = {h.path: h.score for h in ZScore().fuse(LISTS)}

    spread = math.sqrt(2 / 3) * 0.1  # population std of 0.9, 0.8, 0.7
    z_meaning = {"a": 0.1 / spread, "b": 0.0, "c": -0.1 / spread}
    z_words = {"c": 1.0, "d": -1.0}  # two values: always +1 and -1
    assert fused["a"] == pytest.approx(z_meaning["a"] + z_words["d"])  # missed by words: lowest
    assert fused["c"] == pytest.approx(z_meaning["c"] + z_words["c"])
    assert fused["d"] == pytest.approx(z_meaning["c"] + z_words["d"])  # missed by meaning: lowest


def test_z_score_weights_favour_a_list() -> None:
    meaning_heavy = paths(ZScore(weights={"meaning": 0.85, "words": 0.15}).fuse(LISTS))
    words_heavy = paths(ZScore(weights={"meaning": 0.15, "words": 0.85}).fuse(LISTS))

    assert meaning_heavy[0] == "a"
    assert words_heavy[0] == "c"


def test_equal_scores_in_a_list_give_z_scores_of_zero() -> None:
    fused = ZScore().fuse({"meaning": [hit("a", 0.5), hit("b", 0.5)]})

    assert [h.score for h in fused] == [0.0, 0.0]
    assert paths(fused) == ["a", "b"]


# ---------------------------------------------------------------- linear (min-max)


def test_linear_scales_each_list_to_zero_one_and_adds_with_weights() -> None:
    fused = {h.path: h.score for h in Linear(weights={"meaning": 0.85, "words": 0.15}).fuse(LISTS)}

    assert fused["a"] == pytest.approx(0.85 * 1.0 + 0.15 * 0.0)
    assert fused["b"] == pytest.approx(0.85 * 0.5 + 0.15 * 0.0)
    assert fused["c"] == pytest.approx(0.85 * 0.0 + 0.15 * 1.0)
    assert fused["d"] == pytest.approx(0.85 * 0.0 + 0.15 * 0.0)


def test_a_single_hit_list_scales_to_one() -> None:
    (fused,) = Linear().fuse({"words": [hit("only", 3.0)]})

    assert fused.score == 1.0


# ---------------------------------------------------------------- shared rules


@pytest.mark.parametrize("fusion", [RRF(), ZScore(), Linear()])
def test_the_chunk_comes_from_the_list_where_the_file_ranked_best(
    fusion: RRF | ZScore | Linear,
) -> None:
    fused = {h.path: h for h in fusion.fuse(LISTS)}

    assert fused["c"].chunk_id == 30  # 1st by words, 3rd by meaning
    assert fused["a"].chunk_id == 1


@pytest.mark.parametrize("fusion", [RRF(), ZScore(), Linear()])
def test_each_result_says_which_lists_found_it(fusion: RRF | ZScore | Linear) -> None:
    fused = {h.path: h.matched_by for h in fusion.fuse(LISTS)}

    assert fused == {
        "a": ("meaning",),
        "b": ("meaning",),
        "c": ("meaning", "words"),
        "d": ("words",),
    }


@pytest.mark.parametrize("fusion", [RRF(), ZScore(), Linear()])
def test_empty_lists_give_nothing_and_one_empty_list_is_ignored(
    fusion: RRF | ZScore | Linear,
) -> None:
    assert fusion.fuse({"meaning": [], "words": []}) == []
    assert paths(fusion.fuse({"meaning": MEANING, "words": []})) == ["a", "b", "c"]


# ---------------------------------------------------------------- hybrid search


class Fixed:
    """A searcher that returns a fixed list, and remembers how many files it was asked for."""

    def __init__(self, hits: list[FileHit]) -> None:
        self.hits = hits
        self.asked: list[int] = []

    def search(self, query: str, top: int = 10, *, scope: Scope | None = None) -> list[FileHit]:
        self.asked.append(top)
        return self.hits[:top]


def test_hybrid_search_fuses_both_lists_and_keeps_top() -> None:
    meaning, words = Fixed(MEANING), Fixed(WORDS)

    hits = HybridSearch({"meaning": meaning, "words": words}, RRF(), depth=50).search(
        "query", top=2
    )

    assert paths(hits) == ["c", "a"]
    assert meaning.asked == words.asked == [50]


def test_hybrid_search_asks_for_at_least_top_files() -> None:
    meaning, words = Fixed(MEANING), Fixed(WORDS)

    HybridSearch({"meaning": meaning, "words": words}, RRF(), depth=5).search("query", top=20)

    assert meaning.asked == words.asked == [20]


def test_a_router_picks_the_fusion_for_each_query() -> None:
    by_words = Linear(weights={"meaning": 0.0, "words": 1.0})
    by_meaning = Linear(weights={"meaning": 1.0, "words": 0.0})
    search = HybridSearch(
        {"meaning": Fixed(MEANING), "words": Fixed(WORDS)},
        by_meaning,
        router=Router({"plain": by_meaning, "code": by_words}),
    )

    code, plain = search.ranked("error E35"), search.ranked("an error")

    assert (code.route, plain.route) == ("code", "plain")
    assert paths(code.hits)[0] == "c"  # first by words
    assert paths(plain.hits)[0] == "a"  # first by meaning


def test_the_router_reads_the_best_meaning_passage() -> None:
    hebrew = FileHit("b", 0.8, 2, "page", 1, 1, "תקנון הספרייה")
    nameless = FileHit("x.zip", 0.9, 0, NAME_LOCATOR, 0, 0, "")
    by_words = Linear(weights={"meaning": 0.0, "words": 1.0})
    by_meaning = Linear(weights={"meaning": 1.0, "words": 0.0})
    search = HybridSearch(
        {"meaning": Fixed([nameless, hebrew]), "words": Fixed(WORDS)},
        by_words,
        router=Router({"plain": by_words, "cross": by_meaning}),
    )

    english, hebrew_query = search.ranked("library rules"), search.ranked("ספרייה")

    assert (english.route, hebrew_query.route) == ("cross", "plain")
    assert paths(english.hits)[0] == "x.zip"  # fused by meaning
    assert paths(hebrew_query.hits)[0] == "c"  # fused by words


def test_without_a_router_no_route_is_given() -> None:
    search = HybridSearch({"meaning": Fixed(MEANING), "words": Fixed(WORDS)}, RRF())
    assert search.ranked("error E35").route is None


def test_hybrid_search_refuses_bad_arguments() -> None:
    with pytest.raises(ValueError, match="depth"):
        HybridSearch({"words": Fixed([])}, RRF(), depth=0)
    with pytest.raises(ValueError, match="at least one"):
        HybridSearch({}, RRF())
    with pytest.raises(ValueError, match="top"):
        HybridSearch({"words": Fixed([])}, RRF()).search("q", top=0)


# ---------------------------------------------------------------- files without text


def name_only(path: str, score: float) -> FileHit:
    return FileHit(path, score, 0, NAME_LOCATOR, 0, 0, "")


# "photo" is a picture kept by name only: meaning and keyword search can never return it.
TEXT_AND_NAMES = {
    "meaning": [hit("notes", 0.9, 1), hit("other", 0.5, 2)],
    "words": [hit("notes", 8.0, 1), hit("other", 2.0, 2)],
    "name": [name_only("photo", 2.0), hit("notes", 1.0, 1)],
}


def test_rrf_scores_a_file_without_text_over_every_list() -> None:
    fused = {h.path: h.score for h in RRF(k=60).fuse(TEXT_AND_NAMES)}

    assert fused["photo"] == pytest.approx(3 / 61)  # 1st by name, as if 1st everywhere
    assert fused["notes"] == pytest.approx(2 / 61 + 1 / 62)
    assert fused["other"] == pytest.approx(2 / 62)  # a text file missing from a list: no help


@pytest.mark.parametrize("fusion", [ZScore(), Linear()], ids=["zscore", "linear"])
def test_score_fusions_rank_an_exact_name_match_without_text_first(
    fusion: ZScore | Linear,
) -> None:
    fused = fusion.fuse(TEXT_AND_NAMES)

    assert paths(fused)[0] == "photo"
    assert next(h for h in fused if h.path == "photo").matched_by == ("name",)


def test_a_weak_name_match_without_text_stays_low() -> None:
    lists = {**TEXT_AND_NAMES, "name": [hit("notes", 2.0, 1), name_only("photo", 0.6)]}

    assert paths(Linear().fuse(lists))[-1] == "photo"


def test_a_text_file_missing_from_a_list_still_gets_its_lowest_value() -> None:
    """Only files without text are spared: a text file not in the keyword list wasn't good
    enough to be in it."""
    lists = {"meaning": [hit("a", 0.9, 1), hit("b", 0.1, 2)], "words": [hit("b", 5.0, 2)]}

    fused = {h.path: h.score for h in Linear().fuse(lists)}

    assert fused["a"] == pytest.approx(1.0 + 0.0)  # words found only b: a counts below it
    assert fused["b"] == pytest.approx(0.0 + 1.0)


@pytest.mark.parametrize("fusion", [Linear(), ZScore()], ids=["linear", "zscore"])
def test_a_list_with_one_result_lifts_it_above_the_files_it_missed(fusion: Fusion) -> None:
    """A photo found by its exact name, the name list's only result. Before the fix, every file
    missing from a one-item (or flat) list got the same full credit as the match, so the photo
    only tied with the top of meaning search, and the path order decided."""
    photo = FileHit("zz-holiday.jpg", 2.0, 0, NAME_LOCATOR, 0, 0, "")  # sorts last on a tie
    lists = {"meaning": [hit("notes", 0.5, 1), hit("soup", 0.5, 2)], "name": [photo]}

    fused = paths(fusion.fuse(lists))

    assert fused[0] == "zz-holiday.jpg"
