"""The configured search, built in one place for the CLI and the evaluation (``search:`` in
config.yaml): meaning, words, or both combined."""

import sqlite3
from dataclasses import replace

from deepsearch.core.config import SearchSettings, Settings
from deepsearch.models.embedder import Embedder
from deepsearch.search import trust
from deepsearch.search.by_name import NameSearch
from deepsearch.search.fusion import RRF, Fusion, Linear, ZScore
from deepsearch.search.hybrid import MEANING, NAME, WORDS, HybridSearch, Ranked, Searcher
from deepsearch.search.lexical import LexicalSearch
from deepsearch.search.routing import CODE, PLAIN, Router
from deepsearch.search.semantic import SemanticSearch
from deepsearch.search.trust import NoAnswerRule


def needs_model(search: SearchSettings) -> bool:
    """Keyword search alone works without the model, so the seconds it takes to load are saved."""
    return search.mode != "lexical"


def make_fusion(search: SearchSettings, lexical_weight: float | None = None) -> Fusion:
    """The configured fusion; ``lexical_weight`` replaces the configured keyword weight (a
    routed query's, :func:`make_router`)."""
    words = search.lexical_weight if lexical_weight is None else lexical_weight
    weights = {MEANING: 1 - words, WORDS: words, NAME: search.name_weight}
    if search.fusion == "zscore":
        return ZScore(weights=weights)
    if search.fusion == "linear":
        return Linear(weights=weights)
    return RRF()


def routes(search: SearchSettings) -> bool:
    """Whether hybrid search weighs keywords per query (``search.routing``): only with a
    weighted fusion, since RRF has no keyword weight."""
    return search.routing and search.mode == "hybrid" and search.fusion != "rrf"


def make_router(search: SearchSettings) -> Router | None:
    """The per-query fusions (:mod:`deepsearch.search.routing`), or None when routing is off."""
    if not routes(search):
        return None
    return Router(
        {
            PLAIN: make_fusion(search),
            CODE: make_fusion(search, search.code_lexical_weight),
        }
    )


def describe(search: SearchSettings) -> str:
    """For reports: ``semantic``, ``lexical``, ``hybrid (rrf)`` or ``hybrid (zscore, words
    0.15, codes 0.7, name 0.15)``; ``, no names`` when name search is off."""
    if search.mode == "semantic":
        return "semantic"
    if search.mode == "lexical":
        text = "lexical"
    elif search.fusion == "rrf":
        text = "hybrid (rrf)"
    else:
        names = f", name {search.name_weight:g}" if search.names else ""
        codes = f", codes {search.code_lexical_weight:g}" if routes(search) else ""
        text = f"hybrid ({search.fusion}, words {search.lexical_weight:g}{codes}{names})"
    return text if search.names else f"{text}, no names"


def vector_index_kind(searcher: Searcher) -> str:
    """Which vector index the search opened: ``exact``, ``hnsw``, or ``none`` for keyword search."""
    if isinstance(searcher, HybridSearch):
        meaning = searcher.meaning
        return meaning.vector_index_kind if isinstance(meaning, SemanticSearch) else "none"
    return searcher.vector_index_kind if isinstance(searcher, SemanticSearch) else "none"


def ranked(searcher: Searcher, query: str, top: int = 10) -> Ranked:
    """``searcher``'s results with the lists behind them, for any search the factory builds (a
    single search is its own only list), and the query's word coverage when keyword search is
    part of it (:mod:`deepsearch.search.trust`)."""
    if isinstance(searcher, HybridSearch):
        found = searcher.ranked(query, top)
        words = searcher.words
    else:
        hits = searcher.search(query, top)
        if isinstance(searcher, SemanticSearch):
            found = Ranked(hits=hits, lists={MEANING: hits})
        elif isinstance(searcher, LexicalSearch):
            found = Ranked(hits=hits, lists={WORDS: hits})
        else:
            found = Ranked(hits=hits, lists={})
        words = searcher
    if isinstance(words, LexicalSearch):
        found = replace(found, coverage=words.coverage(query))
    return found


def no_answer_rule(settings: Settings, embedder: Embedder | None) -> NoAnswerRule | None:
    """The "No results found" rule for this model (ADR-024); None when it is off
    (``search.no_answer``), without the model, or when no cut-off was measured for it."""
    if not settings.search.no_answer or embedder is None:
        return None
    return trust.rule_for(embedder.spec.name, embedder.dims)


def open_search(
    conn: sqlite3.Connection,
    settings: Settings,
    embedder: Embedder | None,
    *,
    strict: bool = True,
) -> Searcher:
    """The search ``settings.search`` asks for. ``embedder`` may be None only for keyword search.

    Raises ``SearchError`` like :meth:`SemanticSearch.open` when the index can't be searched by
    meaning; with ``strict=False`` the meaning part finds nothing instead, until vectors of the
    configured model are saved (the app's service, ADR-023 step 9).
    """
    search = settings.search
    searchers: dict[str, Searcher] = {}
    if search.mode != "lexical":
        if embedder is None:
            raise ValueError(f"{search.mode} search needs the embedding model")
        searchers[MEANING] = SemanticSearch.open(conn, embedder, settings, strict=strict)
        if search.mode == "semantic":
            return searchers[MEANING]
    searchers[WORDS] = LexicalSearch(conn)
    if search.names:
        searchers[NAME] = NameSearch(conn)
    if len(searchers) == 1:
        return searchers[WORDS]
    return HybridSearch(
        searchers, make_fusion(search), depth=search.depth, router=make_router(search)
    )
