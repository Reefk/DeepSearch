"""The configured search, built in one place for the CLI and the evaluation (``search:`` in
config.yaml): meaning, words, or both combined."""

import sqlite3
from dataclasses import replace

from deepsearch.core.config import RerankSettings, SearchSettings, Settings
from deepsearch.models.embedder import Embedder
from deepsearch.models.image_model import ImageEmbedder
from deepsearch.models.reranker import Reranker, load_reranker
from deepsearch.search import trust
from deepsearch.search.by_name import NameSearch
from deepsearch.search.fusion import RRF, Fusion, Linear, ZScore
from deepsearch.search.hybrid import (
    DEPTH,
    MEANING,
    NAME,
    PHOTO,
    PHOTO_TEXT,
    WORDS,
    HybridSearch,
    Ranked,
    Searcher,
)
from deepsearch.search.lexical import LexicalSearch
from deepsearch.search.photo_text import Enough, PhotoTextSearch, merged
from deepsearch.search.photos import PhotoHits, PhotoSearch, Translate, blend
from deepsearch.search.rerank import RerankedSearch
from deepsearch.search.results import FileHit
from deepsearch.search.routing import CODE, CROSS, PLAIN, Router
from deepsearch.search.semantic import SemanticSearch
from deepsearch.search.trust import NoAnswerRule
from deepsearch.store.filters import Scope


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
            CROSS: make_fusion(search, search.cross_lexical_weight),
        }
    )


def describe(search: SearchSettings) -> str:
    """For reports: ``semantic``, ``lexical``, ``hybrid (rrf)`` or ``hybrid (zscore, words
    0.15, codes 0.7, cross 0.15, name 0.15)``; ``, no names`` when name search is off."""
    if search.mode == "semantic":
        return "semantic"
    if search.mode == "lexical":
        text = "lexical"
    elif search.fusion == "rrf":
        text = "hybrid (rrf)"
    else:
        names = f", name {search.name_weight:g}" if search.names else ""
        codes = (
            f", codes {search.code_lexical_weight:g}, cross {search.cross_lexical_weight:g}"
            if routes(search)
            else ""
        )
        text = f"hybrid ({search.fusion}, words {search.lexical_weight:g}{codes}{names})"
    return text if search.names else f"{text}, no names"


def describe_rerank(rerank: RerankSettings) -> str:
    """For reports: nothing when reranking is off, else ``, reranked by <model> (top 20, 2 per
    file)``, with the passage cut when there is one."""
    if not rerank.enabled:
        return ""
    cut = f", {rerank.passage_chars} chars" if rerank.passage_chars is not None else ""
    cut += f", {rerank.max_tokens} tokens" if rerank.max_tokens is not None else ""
    cut += f", weight {rerank.weight:g}" if rerank.weight != 1 else ""
    return (
        f", reranked by {rerank.model} (top {rerank.candidates}, {rerank.per_file} per file{cut})"
    )


def load_configured_reranker(settings: Settings) -> Reranker | None:
    """The reranker ``settings.rerank`` asks for, from the local cache; None when it is off.
    Raises ``ModelError`` if it can't be loaded."""
    rerank = settings.rerank
    if not rerank.enabled:
        return None
    return load_reranker(
        rerank.model,
        backend=rerank.backend,
        onnx_file=rerank.onnx_file,
        threads=settings.models.cpu_threads,
        max_tokens=rerank.max_tokens,
    )


class WithPhotos:
    """Another search, with photos found by what they show merged in by rank (Phase 10,
    :mod:`deepsearch.search.photos`). Its lists are the other search's, plus :data:`PHOTO`: the
    photos that joined the results.

    In the list of all types, a photo joins only from ``floor`` up, and when the documents
    clearly match (meaning search's best score at least ``sure``; None: never, for a model
    without a measured value), the other search's first ``keep`` files stay first. Without this,
    a photo came first for most questions about documents (ADR-008 amendment of 2026-12-21).
    With ``photos_wanted`` (the Images filter), every photo found joins, by rank.

    When the query names a photo folder and something to see ("שוויץ שלג"), that folder's photos
    showing it come before the other photos (:mod:`deepsearch.search.photo_folders`). In the list
    of all types this needs one of them to reach ``floor``: a question about documents can hold a
    folder's name too."""

    def __init__(
        self,
        base: Searcher,
        photos: PhotoSearch,
        *,
        depth: int = DEPTH,
        floor: float = 0.0,
        keep: int = 0,
        sure: float | None = None,
    ) -> None:
        self.base = base
        self.photos = photos
        self._depth = depth
        self._floor = floor
        self._keep = keep
        self._sure = sure

    def search(self, query: str, top: int = 10, *, scope: Scope | None = None) -> list[FileHit]:
        return ranked(self, query, top, scope=scope).hits

    def ranked(
        self,
        query: str,
        top: int = 10,
        *,
        photos_wanted: bool = False,
        scope: Scope | None = None,
    ) -> Ranked:
        depth = max(self._depth, top)
        found = ranked(self.base, query, depth, photos_wanted=photos_wanted, scope=scope)
        photo_hits = self.photos.find(query, depth, scope=scope)
        photos = photo_hits.hits
        in_folder = self.photos.find_in_folder(query, depth, scope=scope)
        if in_folder is not None:
            shown, folder = in_folder
            if shown.hits and (photos_wanted or shown.hits[0].score >= self._floor):
                return self._folder_first(found, photos, shown, folder, top, photos_wanted)
        if photos_wanted:
            hits = blend(found.hits, photos, top)
        else:
            photos = [photo for photo in photos if photo.score >= self._floor]
            keep = self._keep if self._documents_sure(found) else 0
            hits = blend(found.hits, photos, top, keep=keep)
        return replace(
            found,
            hits=hits,
            lists={**found.lists, PHOTO: photos},
            photo_query=photo_hits.searched_as,
        )

    def _folder_first(
        self,
        found: Ranked,
        photos: list[FileHit],
        shown: PhotoHits,
        paths: frozenset[str],
        top: int,
        photos_wanted: bool,
    ) -> Ranked:
        """The results with ``shown``, a folder's photos (``paths``) that show what was asked,
        before the other photos. The folder's other photos match by name only: they come last."""
        elsewhere = [photo for photo in photos if paths.isdisjoint(photo.paths)]
        if not photos_wanted:
            elsewhere = [photo for photo in elsewhere if photo.score >= self._floor]
        # A photo from elsewhere keeps its place among the photos only: found by both searches, its
        # two scores would lift it over the folder's.
        placed = paths.union(*(photo.paths for photo in elsewhere))
        others = [hit for hit in found.hits if placed.isdisjoint(hit.paths)]
        why = {hit.path: hit.matched_by for hit in found.hits}  # their name matched too
        joined = [
            replace(hit, matched_by=tuple(dict.fromkeys((*why.get(hit.path, ()), PHOTO))))
            for hit in [*shown.hits, *elsewhere]
        ]
        keep = 0 if photos_wanted or not self._documents_sure(found) else self._keep
        hits = blend(others, joined, top, keep=keep)
        if keep == 0:  # rank 1, like the best of the others: the photo goes first
            lead = replace(joined[0], score=hits[0].score)
            hits = [lead, *(hit for hit in hits if hit.path != lead.path)]
        got = {path for hit in shown.hits for path in hit.paths}
        by_name = [
            replace(hit, score=0.0)
            for hit in found.hits
            if not paths.isdisjoint(hit.paths) and got.isdisjoint(hit.paths)
        ]
        return replace(
            found,
            hits=[*hits, *by_name][:top],
            lists={**found.lists, PHOTO: joined},
            photo_query=shown.searched_as,
        )

    def _documents_sure(self, found: Ranked) -> bool:
        meaning = found.lists.get(MEANING)
        return self._sure is not None and bool(meaning) and meaning[0].score >= self._sure


class WithPhotoText:
    """Another search, with the photos found by the text in them (Phase 12,
    :mod:`deepsearch.search.photo_text`). ``keep`` and ``sure``: as for :class:`WithPhotos`."""

    def __init__(
        self,
        base: Searcher,
        texts: PhotoTextSearch,
        *,
        keep: int = 0,
        sure: float | None = None,
    ) -> None:
        self.base = base
        self._texts = texts
        self._keep = keep
        self._sure = sure

    def search(self, query: str, top: int = 10, *, scope: Scope | None = None) -> list[FileHit]:
        return ranked(self, query, top, scope=scope).hits

    def ranked(
        self,
        query: str,
        top: int = 10,
        *,
        photos_wanted: bool = False,
        scope: Scope | None = None,
    ) -> Ranked:
        found = ranked(self.base, query, top, scope=scope)
        meaning = found.lists.get(MEANING)
        best = meaning[0].score if meaning else None
        photos = self._texts.find(query, scope=scope, best_document=best, every=photos_wanted)
        if not photos:
            return found
        clear = best is not None and self._sure is not None and best >= self._sure
        keep = self._keep if clear and not photos_wanted else 0
        return replace(
            found,
            hits=merged(found.hits, photos, keep)[:top],
            lists={**found.lists, PHOTO_TEXT: photos},
        )


def vector_index_kind(searcher: Searcher) -> str:
    """Which vector index the search opened: ``exact``, ``hnsw``, or ``none`` for keyword search."""
    if isinstance(searcher, WithPhotos):
        searcher = searcher.base
    if isinstance(searcher, WithPhotoText):
        searcher = searcher.base
    if isinstance(searcher, RerankedSearch) and isinstance(searcher.base, HybridSearch):
        searcher = searcher.base
    if isinstance(searcher, HybridSearch):
        meaning = searcher.meaning
        return meaning.vector_index_kind if isinstance(meaning, SemanticSearch) else "none"
    return searcher.vector_index_kind if isinstance(searcher, SemanticSearch) else "none"


def ranked(
    searcher: Searcher,
    query: str,
    top: int = 10,
    *,
    photos_wanted: bool = False,
    scope: Scope | None = None,
) -> Ranked:
    """``searcher``'s results with the lists behind them, for any search the factory builds (a
    single search is its own only list), and the query's word coverage when keyword search is
    part of it (:mod:`deepsearch.search.trust`). ``photos_wanted``: the search is for photos
    (:class:`WithPhotos`). ``scope``: only these files are ranked."""
    if isinstance(searcher, WithPhotos | WithPhotoText):
        return searcher.ranked(query, top, photos_wanted=photos_wanted, scope=scope)
    if isinstance(searcher, HybridSearch | RerankedSearch):
        found = searcher.ranked(query, top, scope=scope)
        words = searcher.words
    else:
        hits = searcher.search(query, top, scope=scope)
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
    reranker: Reranker | None = None,
    image_model: ImageEmbedder | None = None,
    translate: Translate | None = None,
) -> Searcher:
    """The search ``settings.search`` asks for. ``embedder`` may be None only for keyword search.

    Raises ``SearchError`` like :meth:`SemanticSearch.open` when the index can't be searched by
    meaning; with ``strict=False`` the meaning part finds nothing instead, until vectors of the
    configured model are saved (the app's service, ADR-023 step 9), and photo search finds
    nothing when the image model can't be loaded.

    With ``reranker`` and ``rerank.enabled``, hybrid search's best files are re-ordered by it
    (:mod:`deepsearch.search.rerank`); other modes aren't reranked.

    With ``image_model`` and ``images.search``, photos found by what they show are merged in
    (:class:`WithPhotos`); ``translate`` turns a Hebrew query into English for that part.
    """
    images = settings.images
    model = None if embedder is None else (embedder.spec.name, embedder.dims)
    sure = None if model is None else trust.sure_for(*model)
    found, texts = _open_text_search(conn, settings, embedder, strict=strict, reranker=reranker)
    found = WithPhotoText(found, texts, keep=images.keep_documents, sure=sure)
    if image_model is None or not settings.images.search:
        return found
    return WithPhotos(
        found,
        PhotoSearch(conn, settings, image_model, translate, strict=strict),
        depth=settings.search.depth,
        floor=images.list_min_similarity,
        keep=images.keep_documents,
        sure=sure,
    )


def _open_text_search(
    conn: sqlite3.Connection,
    settings: Settings,
    embedder: Embedder | None,
    *,
    strict: bool,
    reranker: Reranker | None,
) -> tuple[Searcher, PhotoTextSearch]:
    search = settings.search
    searchers: dict[str, Searcher] = {}
    meaning: SemanticSearch | None = None
    enough: Enough | None = None
    if embedder is not None:
        name, dims = embedder.spec.name, embedder.dims
        enough = Enough(trust.sure_for(name, dims), trust.photo_text_margin(name, dims))
    if search.mode != "lexical":
        if embedder is None:
            raise ValueError(f"{search.mode} search needs the embedding model")
        meaning = SemanticSearch.open(conn, embedder, settings, strict=strict)
        searchers[MEANING] = meaning
        if search.mode == "semantic":
            return meaning, PhotoTextSearch(conn, meaning=meaning, words=None, enough=enough)
    words = LexicalSearch(conn)
    searchers[WORDS] = words
    texts = PhotoTextSearch(conn, meaning=meaning, words=words, enough=enough)
    if search.names:
        searchers[NAME] = NameSearch(conn)
    if len(searchers) == 1:
        return words, texts
    hybrid = HybridSearch(
        searchers, make_fusion(search), depth=search.depth, router=make_router(search)
    )
    rerank = settings.rerank
    if reranker is None or not rerank.enabled:
        return hybrid, texts
    reranked = RerankedSearch(
        hybrid,
        reranker,
        candidates=rerank.candidates,
        per_file=rerank.per_file,
        passage_chars=rerank.passage_chars,
        weight=rerank.weight,
    )
    return reranked, texts
