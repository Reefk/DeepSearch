"""The configured search, built in one place for the CLI and the evaluation (``search:`` in
config.yaml): meaning, words, or both combined."""

import sqlite3

from deepsearch.core.config import SearchSettings, Settings
from deepsearch.models.embedder import Embedder
from deepsearch.search.fusion import RRF, Fusion, Linear, ZScore
from deepsearch.search.hybrid import MEANING, WORDS, HybridSearch, Searcher
from deepsearch.search.lexical import LexicalSearch
from deepsearch.search.semantic import SemanticSearch


def needs_model(search: SearchSettings) -> bool:
    """Keyword search alone works without the model, so the seconds it takes to load are saved."""
    return search.mode != "lexical"


def make_fusion(search: SearchSettings) -> Fusion:
    weights = {MEANING: 1 - search.lexical_weight, WORDS: search.lexical_weight}
    if search.fusion == "zscore":
        return ZScore(weights=weights)
    if search.fusion == "linear":
        return Linear(weights=weights)
    return RRF()


def describe(search: SearchSettings) -> str:
    """For reports: ``semantic``, ``lexical``, ``hybrid (rrf)`` or ``hybrid (zscore, words
    0.15)``."""
    if search.mode != "hybrid":
        return search.mode
    if search.fusion == "rrf":
        return "hybrid (rrf)"
    return f"hybrid ({search.fusion}, words {search.lexical_weight:g})"


def vector_index_kind(searcher: Searcher) -> str:
    """Which vector index the search opened: ``exact``, ``hnsw``, or ``none`` for keyword search."""
    if isinstance(searcher, HybridSearch):
        searcher = searcher.meaning
    return searcher.vector_index_kind if isinstance(searcher, SemanticSearch) else "none"


def open_search(
    conn: sqlite3.Connection, settings: Settings, embedder: Embedder | None
) -> Searcher:
    """The search ``settings.search`` asks for. ``embedder`` may be None only for keyword search.

    Raises ``SearchError`` like :meth:`SemanticSearch.open` when the index can't be searched by
    meaning.
    """
    search = settings.search
    if search.mode == "lexical":
        return LexicalSearch(conn)
    if embedder is None:
        raise ValueError(f"{search.mode} search needs the embedding model")
    meaning = SemanticSearch.open(conn, embedder, settings)
    if search.mode == "semantic":
        return meaning
    return HybridSearch(meaning, LexicalSearch(conn), make_fusion(search), depth=search.depth)
