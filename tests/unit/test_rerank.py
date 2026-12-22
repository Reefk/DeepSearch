"""The rerank step (search/rerank.py) with hand-made results and a stand-in reranker: which files
move, which passages are read, what the result points at."""

from collections.abc import Sequence

import pytest

from deepsearch.models.reranker import FakeReranker, RerankerSpec
from deepsearch.search.hybrid import MEANING, NAME, WORDS, Ranked, Searcher
from deepsearch.search.rerank import RerankedSearch, candidates_of, rerank
from deepsearch.search.results import NAME_LOCATOR, FileHit
from deepsearch.store.filters import Scope


def hit(path: str, text: str, chunk: int, score: float = 1.0) -> FileHit:
    return FileHit(path, score, chunk, "paragraph", chunk, chunk, text)


def name_only(path: str) -> FileHit:
    return FileHit(path, 1.0, 0, NAME_LOCATOR, 0, 0, "")


class Recording(FakeReranker):
    """The fake's scores, and every text it was given."""

    def __init__(self) -> None:
        super().__init__()
        self.texts: list[str] = []

    def score(self, query: str, passages: Sequence[str]) -> list[float]:
        self.texts.extend(passages)
        return super().score(query, passages)


class Base:
    """A search with fixed results, recording how many it was asked for."""

    def __init__(self, found: Ranked) -> None:
        self.found = found
        self.asked: list[int] = []

    @property
    def words(self) -> Searcher | None:
        return None

    def ranked(self, query: str, top: int = 10, *, scope: Scope | None = None) -> Ranked:
        self.asked.append(top)
        return Ranked(hits=self.found.hits[:top], lists=self.found.lists, coverage=0.5)


# The fast order puts the weak match first; "tomato soup" is in c.txt.
HITS = [
    hit("a.txt", "budget review", 1),
    hit("b.txt", "tomato plants", 2),
    hit("c.txt", "tomato soup recipe", 3),
    hit("d.txt", "tomato soup again", 4),
]


def test_the_top_candidates_are_reordered_and_the_rest_stay() -> None:
    found = Ranked(hits=HITS, lists={})

    order = rerank("tomato soup", HITS, found, FakeReranker(), candidates=3)

    # c (1.0) > b (0.5) > a (0.0) among the top 3; d is below the candidates and stays 4th,
    # though the reranker would have liked it.
    assert [h.path for h in order] == ["c.txt", "b.txt", "a.txt", "d.txt"]


def test_a_tie_keeps_the_fast_order() -> None:
    found = Ranked(hits=HITS, lists={})
    order = rerank("soup", HITS, found, FakeReranker(), candidates=4)
    assert [h.path for h in order] == ["c.txt", "d.txt", "a.txt", "b.txt"]  # c before d: tie


def test_a_file_found_by_name_only_keeps_its_place() -> None:
    hits = [HITS[0], name_only("photo.jpg"), HITS[2]]
    reranker = FakeReranker()

    order = rerank("tomato soup", hits, Ranked(hits=hits, lists={}), reranker, candidates=3)

    assert [h.path for h in order] == ["c.txt", "photo.jpg", "a.txt"]
    assert reranker.calls == [("tomato soup", 2)]  # nothing to read for the photo


def test_each_file_brings_its_other_searchs_best_chunk() -> None:
    fused = hit("a.txt", "budget review", 1)  # keyword search liked chunk 1...
    meaning = hit("a.txt", "tomato soup recipe", 7)  # ...meaning search liked chunk 7
    other = hit("b.txt", "tomato plants", 2)
    found = Ranked(hits=[other, fused], lists={MEANING: [meaning, other], WORDS: [fused]})
    reranker = Recording()

    order = rerank("tomato soup", found.hits, found, reranker, candidates=2)

    assert reranker.texts == ["tomato plants", "budget review", "tomato soup recipe"]
    assert [h.path for h in order] == ["a.txt", "b.txt"]  # a's best passage scores 1.0
    assert (order[0].chunk_id, order[0].text) == (7, "tomato soup recipe")  # points at it
    assert order[0].score == fused.score  # the fast score and the rest of the hit are kept


def test_per_file_limits_the_passages_read() -> None:
    fused = hit("a.txt", "budget review", 1)
    found = Ranked(hits=[fused], lists={MEANING: [hit("a.txt", "x", 7)], WORDS: [fused]})
    (candidate,) = candidates_of(found.hits, found, candidates=5, per_file=1)
    assert candidate.passages == (fused,)


def test_the_same_chunk_is_read_once_and_name_lists_bring_no_passage() -> None:
    fused = hit("a.txt", "tomato soup", 1)
    found = Ranked(
        hits=[fused], lists={MEANING: [fused], WORDS: [fused], NAME: [hit("a.txt", "q", 9)]}
    )
    (candidate,) = candidates_of(found.hits, found, candidates=5, per_file=3)
    assert candidate.passages == (fused,)


def test_passages_can_be_cut_around_the_query_words() -> None:
    long_text = "filler words here. " * 30 + "The tomato soup recipe is below. " + "x " * 100
    found = Ranked(hits=[hit("a.txt", long_text, 1)], lists={})
    reranker = Recording()

    rerank("tomato soup", found.hits, found, reranker, passage_chars=80)

    (text,) = reranker.texts
    assert "tomato soup" in text and len(text) <= 82  # 80 characters + the "…" marks
    assert len(text) < len(long_text)


def test_nothing_to_rerank_returns_the_hits_as_they_are() -> None:
    hits = [name_only("photo.jpg")]
    reranker = FakeReranker()
    assert rerank("q", hits, Ranked(hits=hits, lists={}), reranker) == hits
    assert reranker.calls == []


# --- RerankedSearch ---------------------------------------------------------------------------


def test_the_search_asks_for_enough_candidates_and_keeps_the_signs() -> None:
    lists = {MEANING: HITS}
    base = Base(Ranked(hits=HITS, lists=lists))
    search = RerankedSearch(base, FakeReranker(), candidates=3)

    found = search.ranked("tomato soup", top=2)

    assert base.asked == [3]  # top 2 but 3 candidates
    assert [h.path for h in found.hits] == ["c.txt", "b.txt"]
    assert found.lists is lists and found.coverage == 0.5  # the "no answer" signs are kept
    assert [h.path for h in search.search("tomato soup", top=1)] == ["c.txt"]
    assert search.words is None and search.base is base


def test_bad_settings_are_refused() -> None:
    base = Base(Ranked(hits=[], lists={}))
    with pytest.raises(ValueError, match="at least 1"):
        RerankedSearch(base, FakeReranker(), candidates=0)
    with pytest.raises(ValueError, match="at least 50"):
        RerankedSearch(base, FakeReranker(), passage_chars=10)


def test_the_reranker_is_reachable_for_reports() -> None:
    search = RerankedSearch(Base(Ranked(hits=[], lists={})), FakeReranker("named"))
    assert isinstance(search.reranker.spec, RerankerSpec)
    assert search.reranker.spec.name == "named"


# --- blending with the fast score -------------------------------------------------------------


def scored_hits() -> list[FileHit]:
    """Fast scores 1.0, 0.9, 0.0: the first two are close, the third far behind."""
    return [
        hit("a.txt", "budget review", 1, score=1.0),
        hit("b.txt", "tomato plants", 2, score=0.9),
        hit("c.txt", "tomato soup recipe", 3, score=0.0),
    ]


@pytest.mark.parametrize(
    ("weight", "order"),
    [
        (1.0, ["c.txt", "b.txt", "a.txt"]),  # the reranker alone
        (0.5, ["b.txt", "a.txt", "c.txt"]),  # b 0.70; a and c tie at 0.5: fast order
        (0.0, ["a.txt", "b.txt", "c.txt"]),  # the fast order, untouched
    ],
)
def test_the_weight_blends_the_reranker_with_the_fast_score(
    weight: float, order: list[str]
) -> None:
    hits = scored_hits()
    reordered = rerank(
        "tomato soup", hits, Ranked(hits=hits, lists={}), FakeReranker(), weight=weight
    )
    assert [h.path for h in reordered] == order


def test_a_weight_outside_0_to_1_is_refused() -> None:
    hits = scored_hits()
    with pytest.raises(ValueError, match="between 0 and 1"):
        rerank("q", hits, Ranked(hits=hits, lists={}), FakeReranker(), weight=1.5)
    with pytest.raises(ValueError, match="between 0 and 1"):
        RerankedSearch(Base(Ranked(hits=[], lists={})), FakeReranker(), weight=-0.1)
