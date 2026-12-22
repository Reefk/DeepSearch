"""Run the evaluation queries against one configuration and score the results (ROADMAP Phase 2).

1. The corpus folder is indexed with the given model and settings, into the index folder the
   caller chose (``settings.storage``). Indexing is incremental, so a second run with the same
   settings only checks the files.
2. Every query is searched once, top 50, and timed: the time covers what a user waits for,
   embedding the query and searching. One untimed search first loads what loads lazily.
3. Each result's path is made relative to the corpus folder, with ``/``, to compare it with the
   query's relevant files, and the metrics (``metrics.py``) are computed per query.
   A query with a file type or a date in it is answered as in the app (Phase 11,
   ``search/filtered.py``): the files asked for, related types, then good matches outside the
   filter. ``today`` is the day the dates in the queries are relative to.
4. The averages are reported overall and split by language, query type and author.

``no_answer`` queries get no quality score, but the signs of "no answer" are kept for every query
(:mod:`deepsearch.search.trust`: raw meaning and keyword scores, not the fused one): comparing them
between queries with and without an answer shows where a threshold could go (``no_answer.py``).
"""

import logging
import sqlite3
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from pathlib import Path

from deepsearch.core.config import Settings
from deepsearch.eval.metrics import ndcg_at, percentile, recall_at, reciprocal_rank_at
from deepsearch.eval.queries import EvalQuery
from deepsearch.ingest.pipeline import index_folders
from deepsearch.models.embedder import Embedder
from deepsearch.models.image_model import ImageEmbedder
from deepsearch.models.reranker import Reranker
from deepsearch.search import factory, trust
from deepsearch.search.filtered import search_filtered
from deepsearch.search.hybrid import Ranked, Searcher
from deepsearch.search.photos import Translate
from deepsearch.search.query_parser import parse
from deepsearch.search.query_words import CATEGORY_EXTENSIONS
from deepsearch.store import catalog
from deepsearch.store.db import connect

log = logging.getLogger(__name__)

TOP = 50
"""Files kept per query. The project's metrics are cut at 10 (Recall@5 at 5); nDCG@20 is there to
compare with public benchmarks that publish it (Kol-Zchut, ``kolzchut.py``). Recall@50 looks at
all of them: the pool a reranker re-orders (Phase 8), so it says how often the answer is there to
be moved up at all."""


FILTERED_TOP = 10
"""The list's length for a query with filters: related types and matches outside the filter are
placed for a list as long as the app's, so a longer one would score them lower than users see."""

Answer = Callable[[str], tuple[Ranked, Ranked | None]]
"""A query's results as shown, and the lists "no answer" is judged on (None: not judged)."""


@dataclass(frozen=True, slots=True)
class QueryResult:
    id: str
    query: str
    lang: str
    type: str
    author: str
    relevant: dict[str, int]
    found: list[str]
    """The top 50 files, best first, as paths under the corpus folder (the top 20 in reports
    written before Phase 8)."""
    top_score: float | None
    """Similarity of the best result (None when nothing was found)."""
    recall_5: float | None
    recall_10: float | None
    mrr_10: float | None
    ndcg_10: float | None
    latency_ms: float
    ndcg_20: float | None = None
    """None in reports written before it was added."""
    top_meaning: float | None = None
    """The raw "no answer" signs (:mod:`deepsearch.search.trust`): the best cosine in meaning
    search, the best BM25 in keyword search, the gap between the best cosine and the next ten, and
    whether both searches put the same file first. None when that search found nothing, and in
    reports written before Phase 7."""
    top_words: float | None = None
    gap_meaning: float | None = None
    agree: bool | None = None
    coverage: float | None = None
    """The share of the query's words found anywhere in the index."""
    hidden: bool | None = None
    """The "No results found" rule (ADR-024) hid every result: ``found`` is then empty, as in the
    app, and an answerable query scores 0. None when the run had no rule."""
    route: str | None = None
    """How the query was weighed (``code`` or ``plain``, :mod:`deepsearch.search.routing`); None
    when the run didn't route queries, and in reports written before routing."""
    recall_50: float | None = None
    """The share of the relevant files in the top 50, the reranker's pool. None in reports
    written before Phase 8."""


@dataclass(frozen=True, slots=True)
class Summary:
    """Averages over a group of queries. Quality metrics average the scored queries only (those
    with a relevant file); they are None when the group has none."""

    queries: int
    scored: int
    recall_5: float | None
    recall_10: float | None
    mrr_10: float | None
    ndcg_10: float | None
    latency_p50_ms: float
    latency_p95_ms: float
    ndcg_20: float | None = None
    recall_50: float | None = None


@dataclass(frozen=True, slots=True)
class IndexFacts:
    files: int
    chunks: int
    embedded: int
    """Files embedded by this run (0 when the index was already up to date)."""
    seconds: float


@dataclass(frozen=True, slots=True)
class EvalResult:
    name: str
    created: str
    """When the run finished (ISO 8601, UTC)."""
    model: str
    model_revision: str
    vector_index: str
    """``exact``, ``hnsw``, or ``none`` for keyword search alone."""
    search: str
    """Which search ran: ``semantic``, ``lexical`` or ``hybrid (...)``."""
    chunking: str
    queries_file: str
    corpus: str
    index: IndexFacts
    overall: Summary
    by_lang: dict[str, Summary]
    by_type: dict[str, Summary]
    by_author: dict[str, Summary]
    queries: list[QueryResult] = field(default_factory=list[QueryResult])
    no_answer: str = ""
    """The "No results found" rule of the run (``missing word and cosine < 0.33``), ``off``, or
    empty in reports written before Phase 7."""


def run_eval(
    queries: Sequence[EvalQuery],
    *,
    corpus: Path,
    embedder: Embedder,
    settings: Settings,
    name: str,
    queries_file: str,
    clock: Callable[[], float] = time.perf_counter,
    reranker: Reranker | None = None,
    image_model: ImageEmbedder | None = None,
    translate: Translate | None = None,
    today: date | None = None,
) -> EvalResult:
    """Index ``corpus`` into ``settings.storage``, search every query and score the results.
    With ``reranker`` (and ``rerank.enabled``), the timing includes reranking. With
    ``image_model``, photos get vectors and are found by what they show (``translate``: Hebrew
    queries to English for that part, Phase 10). ``today``: default, the real date."""
    if not queries:
        raise ValueError("there are no queries to run")
    corpus = corpus.expanduser().resolve()
    if not corpus.is_dir():
        raise ValueError(f"the corpus folder doesn't exist: {corpus}")
    conn = connect(settings.storage.db_path, hebrew_prefixes=settings.search.hebrew_prefixes)
    try:
        start = clock()
        report = index_folders(
            [corpus], conn=conn, embedder=embedder, settings=settings, image_model=image_model
        )
        seconds = clock() - start
        summary = catalog.summary(conn)
        index = IndexFacts(
            files=summary.files[catalog.FileStatus.INDEXED],
            chunks=summary.chunks,
            embedded=report.embedded,
            seconds=round(seconds, 2),
        )
        search = factory.open_search(
            conn,
            settings,
            embedder,
            reranker=reranker,
            image_model=image_model,
            translate=translate,
        )
        rule = factory.no_answer_rule(settings, embedder)
        answer = _answer_as_shown(
            conn,
            search,
            settings,
            trust.sure_for(embedder.spec.name, embedder.dims),
            today or date.today(),
        )
        search.search(queries[0].query, TOP)  # untimed: the first search loads what loads lazily
        results = _search_all(answer, queries, corpus, clock, rule)
    finally:
        conn.close()
    log.info("Evaluated %d queries on %d indexed files", len(results), index.files)
    return EvalResult(
        name=name,
        created=datetime.now(UTC).isoformat(timespec="seconds"),
        model=embedder.spec.name,
        model_revision=embedder.spec.revision,
        vector_index=factory.vector_index_kind(search),
        search=factory.describe(settings.search) + factory.describe_rerank(settings.rerank),
        chunking=(
            f"{settings.chunking.max_tokens} tokens, {settings.chunking.overlap_tokens} overlap"
        ),
        queries_file=queries_file,
        corpus=corpus.name,
        index=index,
        overall=summarize(results),
        by_lang=_grouped(results, lambda result: result.lang),
        by_type=_grouped(results, lambda result: result.type),
        by_author=_grouped(results, lambda result: result.author),
        queries=results,
        no_answer=(
            rule.describe()
            if rule is not None
            else "off"
            if not settings.search.no_answer
            else "no cut-off for this model"
        ),
    )


def rescored(result: QueryResult, *, found: list[str], relevant: Mapping[str, int]) -> QueryResult:
    """``result`` with other files found or other answers, and the metrics that follow."""
    answers = dict(relevant)
    return replace(
        result,
        found=found,
        relevant=answers,
        recall_5=_rounded(recall_at(5, found, answers)),
        recall_10=_rounded(recall_at(10, found, answers)),
        mrr_10=_rounded(reciprocal_rank_at(10, found, answers)),
        ndcg_10=_rounded(ndcg_at(10, found, answers)),
        ndcg_20=_rounded(ndcg_at(20, found, answers)),
        recall_50=_rounded(recall_at(50, found, answers)),
    )


def with_queries(run: EvalResult, queries: list[QueryResult]) -> EvalResult:
    """``run`` with these query results, and the averages that follow."""
    return replace(
        run,
        overall=summarize(queries),
        by_lang=_grouped(queries, lambda result: result.lang),
        by_type=_grouped(queries, lambda result: result.type),
        by_author=_grouped(queries, lambda result: result.author),
        queries=queries,
    )


def summarize(results: Sequence[QueryResult]) -> Summary:
    scored = [result for result in results if result.ndcg_10 is not None]
    latencies = [result.latency_ms for result in results]
    return Summary(
        queries=len(results),
        scored=len(scored),
        recall_5=_mean([result.recall_5 for result in scored]),
        recall_10=_mean([result.recall_10 for result in scored]),
        mrr_10=_mean([result.mrr_10 for result in scored]),
        ndcg_10=_mean([result.ndcg_10 for result in scored]),
        latency_p50_ms=round(percentile(latencies, 50), 2),
        latency_p95_ms=round(percentile(latencies, 95), 2),
        ndcg_20=_mean([result.ndcg_20 for result in scored]),
        recall_50=_mean([result.recall_50 for result in scored]),
    )


def _answer_as_shown(
    conn: sqlite3.Connection,
    search: Searcher,
    settings: Settings,
    sure: float | None,
    today: date,
) -> Answer:
    """How the app answers a query: with its filters, if it has any (``search.understand``)."""

    def answer(query: str) -> tuple[Ranked, Ranked | None]:
        parsed = parse(query, today) if settings.search.understand else None
        if parsed is None or parsed.file_filter().is_empty:
            ranked = factory.ranked(search, query, TOP)
            return ranked, ranked
        photos = not set(parsed.ext).isdisjoint(CATEGORY_EXTENSIONS["image"])
        shown = search_filtered(conn, search, parsed, FILTERED_TOP, sure=sure, photos_wanted=photos)
        return replace(shown.found, hits=shown.found.hits + shown.outside), shown.everything

    return answer


def _search_all(
    answer: Answer,
    queries: Sequence[EvalQuery],
    corpus: Path,
    clock: Callable[[], float],
    rule: trust.NoAnswerRule | None = None,
) -> list[QueryResult]:
    results: list[QueryResult] = []
    for query in queries:
        start = clock()
        ranked, judged = answer(query.query)
        latency_ms = (clock() - start) * 1000
        judged_on = judged or ranked
        signs = trust.signals(judged_on.lists, judged_on.coverage)
        hidden = None if rule is None else judged is not None and rule.hides(signs)
        hits = [] if hidden else ranked.hits
        # Copies count as separate files, next to each other, as before they were merged
        # (ADR-016): the numbers stay comparable with earlier runs.
        found = [under_corpus(corpus, path) for hit in hits for path in hit.paths]
        relevant = dict(query.relevant)
        results.append(
            QueryResult(
                id=query.id,
                query=query.query,
                lang=query.lang,
                type=query.type,
                author=query.author,
                relevant=relevant,
                found=found,
                top_score=round(hits[0].score, 4) if hits else None,
                recall_5=_rounded(recall_at(5, found, relevant)),
                recall_10=_rounded(recall_at(10, found, relevant)),
                mrr_10=_rounded(reciprocal_rank_at(10, found, relevant)),
                ndcg_10=_rounded(ndcg_at(10, found, relevant)),
                latency_ms=round(latency_ms, 2),
                ndcg_20=_rounded(ndcg_at(20, found, relevant)),
                top_meaning=_rounded(signs.top_meaning),
                top_words=_rounded(signs.top_words),
                gap_meaning=_rounded(signs.gap_meaning),
                agree=signs.agree,
                coverage=_rounded(signs.coverage),
                hidden=hidden,
                route=ranked.route,
                recall_50=_rounded(recall_at(50, found, relevant)),
            )
        )
    return results


def under_corpus(corpus: Path, path: str) -> str:
    """``path`` as the queries file writes it: under the corpus folder, with ``/``."""
    try:
        return Path(path).relative_to(corpus).as_posix()
    except ValueError:  # not under the corpus: can't be relevant, kept as it is
        return path


def _grouped(
    results: Sequence[QueryResult], key: Callable[[QueryResult], str]
) -> dict[str, Summary]:
    groups: dict[str, list[QueryResult]] = {}
    for result in results:
        groups.setdefault(key(result), []).append(result)
    return {name: summarize(groups[name]) for name in sorted(groups)}


def _mean(values: Sequence[float | None]) -> float | None:
    present = [value for value in values if value is not None]
    return round(sum(present) / len(present), 4) if present else None


def _rounded(value: float | None) -> float | None:
    return None if value is None else round(value, 4)
