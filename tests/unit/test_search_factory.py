"""The configured search (search/factory.py): the ``search:`` settings pick the searcher."""

import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from deepsearch.core.config import RerankSettings, SearchSettings, Settings, StorageSettings
from deepsearch.ingest.pipeline import index_folders
from deepsearch.models.fake import FakeEmbedder
from deepsearch.models.reranker import FakeReranker
from deepsearch.search import factory, trust
from deepsearch.search.fusion import RRF, Linear, ZScore
from deepsearch.search.hybrid import HybridSearch, Searcher
from deepsearch.search.lexical import LexicalSearch
from deepsearch.search.rerank import RerankedSearch
from deepsearch.search.semantic import SemanticSearch
from deepsearch.search.trust import NoAnswerRule
from deepsearch.store.db import connect


def with_search(settings: Settings, **search: object) -> Settings:
    return settings.model_copy(update={"search": SearchSettings.model_validate(search)})


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    storage = StorageSettings(
        db_path=tmp_path / "index.db", vectors_path=tmp_path / "vectors.usearch"
    )
    return Settings(storage=storage)


@pytest.fixture
def conn(settings: Settings, tmp_path: Path) -> Iterator[sqlite3.Connection]:
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "soup.txt").write_text("Tomato soup with basil.", encoding="utf-8")
    (docs / "budget.txt").write_text("The budget review moved to Thursday.", encoding="utf-8")
    db = connect(settings.storage.db_path)
    index_folders([docs], conn=db, embedder=FakeEmbedder(256), settings=settings)
    yield db
    db.close()


def test_only_keyword_search_works_without_the_model() -> None:
    assert not factory.needs_model(SearchSettings(mode="lexical"))
    assert factory.needs_model(SearchSettings(mode="semantic"))
    assert factory.needs_model(SearchSettings(mode="hybrid"))


@pytest.mark.parametrize(("fusion", "kind"), [("rrf", RRF), ("zscore", ZScore), ("linear", Linear)])
def test_the_fusion_comes_from_the_settings(fusion: str, kind: type) -> None:
    made = factory.make_fusion(SearchSettings.model_validate({"fusion": fusion}))

    assert isinstance(made, kind)


def test_score_fusions_split_the_weight_between_words_and_meaning() -> None:
    made = factory.make_fusion(
        SearchSettings(fusion="zscore", lexical_weight=0.25, name_weight=0.15)
    )

    assert isinstance(made, ZScore)
    assert dict(made.weights) == {"meaning": 0.75, "words": 0.25, "name": 0.15}


def test_a_query_with_a_code_weighs_keywords_more() -> None:
    router = factory.make_router(SearchSettings(lexical_weight=0.3, code_lexical_weight=0.7))

    assert router is not None
    code, plain = router.route("invoice INV-2024-11"), router.route("the November invoice")
    assert (code.kind, plain.kind) == ("code", "plain")
    assert isinstance(code.fusion, Linear)
    assert isinstance(plain.fusion, Linear)
    assert dict(code.fusion.weights) == pytest.approx({"meaning": 0.3, "words": 0.7, "name": 0.3})
    assert dict(plain.fusion.weights) == pytest.approx({"meaning": 0.7, "words": 0.3, "name": 0.3})


def test_a_cross_language_query_weighs_keywords_less() -> None:
    router = factory.make_router(SearchSettings(lexical_weight=0.3, cross_lexical_weight=0.15))

    assert router is not None
    cross = router.route("תקנון הספרייה", "Library rules and fines")
    assert cross.kind == "cross"
    assert isinstance(cross.fusion, Linear)
    weights = {"meaning": 0.85, "words": 0.15, "name": 0.3}
    assert dict(cross.fusion.weights) == pytest.approx(weights)


@pytest.mark.parametrize(
    "search",
    [
        {"routing": False},
        {"fusion": "rrf"},  # RRF has no keyword weight to change
        {"mode": "lexical"},  # no meaning list to weigh keywords against
        {"mode": "semantic"},
    ],
)
def test_no_router_when_routing_cannot_apply(search: dict[str, object]) -> None:
    assert factory.make_router(SearchSettings.model_validate(search)) is None


@pytest.mark.parametrize(
    ("search", "text"),
    [
        ({"mode": "semantic"}, "semantic"),
        ({"mode": "lexical"}, "lexical"),
        (
            {"mode": "hybrid"},
            "hybrid (linear, words 0.3, codes 0.7, cross 0.15, name 0.3)",
        ),  # ADR-006
        ({"mode": "hybrid", "routing": False}, "hybrid (linear, words 0.3, name 0.3)"),
        ({"mode": "hybrid", "fusion": "rrf"}, "hybrid (rrf)"),
        (
            {"mode": "hybrid", "fusion": "zscore", "lexical_weight": 0.15, "name_weight": 0.15},
            "hybrid (zscore, words 0.15, codes 0.7, cross 0.15, name 0.15)",
        ),
        ({"mode": "lexical", "names": False}, "lexical, no names"),
        (
            {"mode": "hybrid", "fusion": "linear", "names": False, "lexical_weight": 0.15},
            "hybrid (linear, words 0.15, codes 0.7, cross 0.15), no names",
        ),
    ],
)
def test_reports_describe_the_search(search: dict[str, object], text: str) -> None:
    assert factory.describe(SearchSettings.model_validate(search)) == text


def inside(searcher: Searcher) -> Searcher:
    """The search that ``open_search`` puts photo text around (Phase 12)."""
    assert isinstance(searcher, factory.WithPhotoText)
    return searcher.base


def test_each_mode_opens_its_searcher(conn: sqlite3.Connection, settings: Settings) -> None:
    embedder = FakeEmbedder(256)

    semantic = factory.open_search(conn, with_search(settings, mode="semantic"), embedder)
    lexical = factory.open_search(conn, with_search(settings, mode="lexical"), None)
    hybrid = factory.open_search(conn, with_search(settings, mode="hybrid"), embedder)

    assert isinstance(inside(semantic), SemanticSearch)
    assert isinstance(inside(lexical), HybridSearch)  # words and names, fused
    assert isinstance(inside(hybrid), HybridSearch)
    assert [factory.vector_index_kind(s) for s in (semantic, lexical, hybrid)] == [
        "exact",
        "none",
        "exact",
    ]
    (hit,) = lexical.search("basil")
    assert hit.path.endswith("soup.txt")
    assert lexical.search("soup")[0].matched_by == ("words", "name")
    assert hybrid.search("basil")[0].matched_by == ("meaning", "words")


def test_every_search_gives_its_raw_lists(conn: sqlite3.Connection, settings: Settings) -> None:
    """The "no answer" signs need each search's own scores, whatever the mode."""
    embedder = FakeEmbedder(256)
    semantic = factory.open_search(conn, with_search(settings, mode="semantic"), embedder)
    words = factory.open_search(conn, with_search(settings, mode="lexical", names=False), None)
    hybrid = factory.open_search(conn, with_search(settings, mode="hybrid"), embedder)

    alone = factory.ranked(semantic, "basil")
    assert list(alone.lists) == ["meaning"]
    assert alone.lists["meaning"] == alone.hits
    assert list(factory.ranked(words, "basil").lists) == ["words"]
    both = factory.ranked(hybrid, "basil")
    assert list(both.lists) == ["meaning", "words", "name"]
    assert both.hits == hybrid.search("basil")


def test_keyword_search_tells_the_share_of_query_words_in_the_index(
    conn: sqlite3.Connection, settings: Settings
) -> None:
    embedder = FakeEmbedder(256)
    hybrid = factory.open_search(conn, with_search(settings, mode="hybrid"), embedder)
    semantic = factory.open_search(conn, with_search(settings, mode="semantic"), embedder)
    words = factory.open_search(conn, with_search(settings, mode="lexical", names=False), None)

    assert factory.ranked(hybrid, "tomato soup").coverage == 1.0
    assert factory.ranked(hybrid, "tomato lasagna").coverage == 0.5
    assert factory.ranked(words, "lasagna").coverage == 0.0
    assert factory.ranked(semantic, "tomato").coverage is None  # no keyword search


def test_the_no_answer_rule_needs_a_measured_model(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeEmbedder(256)
    assert factory.no_answer_rule(settings, fake) is None  # no cut-off measured for it

    monkeypatch.setitem(trust.CUTOFFS, (fake.spec.name, 256), 0.5)
    assert factory.no_answer_rule(settings, fake) == NoAnswerRule(0.5)
    assert factory.no_answer_rule(with_search(settings, no_answer=False), fake) is None
    assert factory.no_answer_rule(settings, None) is None  # keyword search alone


def test_without_names_lexical_search_is_keyword_search_alone(
    conn: sqlite3.Connection, settings: Settings
) -> None:
    lexical = factory.open_search(conn, with_search(settings, mode="lexical", names=False), None)

    assert isinstance(inside(lexical), LexicalSearch)


def test_meaning_search_without_the_model_is_refused(
    conn: sqlite3.Connection, settings: Settings
) -> None:
    with pytest.raises(ValueError, match="needs the embedding model"):
        factory.open_search(conn, with_search(settings, mode="hybrid"), None)


# --- Phase 8: the reranker ---------------------------------------------------------------------


def with_rerank(settings: Settings, **rerank: object) -> Settings:
    return settings.model_copy(update={"rerank": RerankSettings.model_validate(rerank)})


def test_hybrid_search_is_reranked_only_when_asked(
    conn: sqlite3.Connection, settings: Settings
) -> None:
    fake = FakeEmbedder(256)
    on = with_rerank(settings, enabled=True, candidates=5)

    plain = factory.open_search(conn, on, fake)  # no reranker given: nothing to rerank with
    off = factory.open_search(conn, settings, fake, reranker=FakeReranker())
    reranked = factory.open_search(conn, on, fake, reranker=FakeReranker())

    assert isinstance(inside(plain), HybridSearch) and isinstance(inside(off), HybridSearch)
    second = inside(reranked)
    assert isinstance(second, RerankedSearch) and isinstance(second.base, HybridSearch)
    # Reports see through it: the vector index, the raw lists and the word coverage.
    assert factory.vector_index_kind(reranked) == "exact"
    found = factory.ranked(reranked, "tomato soup", 2)
    assert found.hits[0].path.endswith("soup.txt")
    assert set(found.lists) == {"meaning", "words", "name"}
    assert found.coverage == 1.0


def test_only_hybrid_search_is_reranked(conn: sqlite3.Connection, settings: Settings) -> None:
    on = with_rerank(with_search(settings, mode="semantic"), enabled=True)
    semantic = factory.open_search(conn, on, FakeEmbedder(256), reranker=FakeReranker())
    assert isinstance(inside(semantic), SemanticSearch)


def test_reports_name_the_reranker() -> None:
    assert factory.describe_rerank(RerankSettings()) == ""
    assert factory.describe_rerank(RerankSettings(enabled=True, model="m", passage_chars=600)) == (
        ", reranked by m (top 20, 2 per file, 600 chars)"
    )
    short = RerankSettings(enabled=True, model="m", candidates=10, per_file=1, max_tokens=128)
    assert factory.describe_rerank(short) == ", reranked by m (top 10, 1 per file, 128 tokens)"


def test_no_reranker_is_loaded_when_it_is_off(settings: Settings) -> None:
    assert factory.load_configured_reranker(settings) is None


def test_bad_rerank_settings_are_refused() -> None:
    with pytest.raises(ValueError, match="candidates"):
        RerankSettings(candidates=0)
    with pytest.raises(ValueError, match="passage_chars"):
        RerankSettings(passage_chars=10)
