"""Semantic search (search/semantic.py): files ranked by their best chunk.

Most tests place vectors by hand, so every chunk's score is known: in 8 dimensions the query is
the first axis, and a chunk with score ``s`` is ``s`` along it plus the rest on another axis.
"""

import logging
import math
import sqlite3
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any, Literal

import numpy as np
import numpy.typing as npt
import pytest
from usearch_check import require_usearch

from deepsearch.core.config import Settings, StorageSettings, VectorIndexSettings
from deepsearch.ingest.pipeline import index_folders
from deepsearch.models.embedder import Passage, Vectors
from deepsearch.models.fake import FakeEmbedder
from deepsearch.models.registry import ModelSpec
from deepsearch.search import semantic
from deepsearch.search.results import FileHit
from deepsearch.search.semantic import SearchError, SemanticSearch
from deepsearch.store import catalog, delta
from deepsearch.store.catalog import FileFacts, NewChunk
from deepsearch.store.db import connect
from deepsearch.store.vectors import VectorIndex, load_index, new_index

DIMS = 8
QUERY = "where is the answer"


def at(score: float, axis: int = 1) -> npt.NDArray[np.float32]:
    """A vector of length 1 whose similarity with the query (the first axis) is ``score``."""
    vector = np.zeros(DIMS, dtype=np.float32)
    vector[0] = score
    vector[axis] = math.sqrt(1 - score**2)
    return vector


class StubEmbedder:
    """Embeds every query as the first axis, and remembers what it was asked to embed."""

    def __init__(self) -> None:
        self._fake = FakeEmbedder(DIMS)
        self.queries: list[str] = []
        self.documents = 0

    @property
    def spec(self) -> ModelSpec:
        return self._fake.spec

    @property
    def dims(self) -> int:
        return DIMS

    def count_tokens(self, text: str) -> int:
        return self._fake.count_tokens(text)

    def embed_queries(self, queries: Sequence[str]) -> Vectors:
        self.queries.extend(queries)
        return np.stack([at(1.0) for _ in queries])

    def embed_documents(self, passages: Sequence[Passage]) -> Vectors:
        self.documents += len(passages)
        return self._fake.embed_documents(passages)


@pytest.fixture
def conn(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    connection = connect(tmp_path / "index.db")
    yield connection
    connection.close()  # Windows can't delete the temp folder while the file is open


@pytest.fixture(params=["exact", "hnsw"])
def kind(request: pytest.FixtureRequest) -> Literal["exact", "hnsw"]:
    """Every test here runs on both kinds of vector index (HNSW is skipped where usearch is
    blocked, see usearch_check)."""
    if request.param == "hnsw":
        require_usearch()
    return request.param


@pytest.fixture
def index(kind: Literal["exact", "hnsw"]) -> VectorIndex:
    return new_index(DIMS, VectorIndexSettings(kind=kind))


@pytest.fixture
def embedder() -> StubEmbedder:
    return StubEmbedder()


@pytest.fixture
def search(conn: sqlite3.Connection, index: VectorIndex, embedder: StubEmbedder) -> SemanticSearch:
    return SemanticSearch(conn, index, embedder)


def add_file(
    conn: sqlite3.Connection,
    index: VectorIndex,
    name: str,
    scores: Sequence[float],
    *,
    indexed: bool = True,
) -> list[int]:
    """A file whose n-th chunk (on page n + 1) has similarity ``scores[n]`` with the query."""
    chunks = [
        NewChunk(f"chunk {n} of {name}", "page", n + 1, n + 1, "en") for n in range(len(scores))
    ]
    written = catalog.write_file(conn, facts(name), chunks)
    vectors = np.stack([at(score, 1 + n % (DIMS - 1)) for n, score in enumerate(scores)])
    index.add(written.chunk_ids, vectors)
    if indexed:
        catalog.mark_indexed(conn, [written.file_id], "fake-embedder")
    return written.chunk_ids


def facts(name: str, *, content: str | None = None) -> FileFacts:
    """The file ``C:/docs/<name>``; its content is its own unless it is a copy of ``content``."""
    return FileFacts(f"C:/docs/{name}", "txt", 1, 1, f"hash of {content or name}")


def add_copy(conn: sqlite3.Connection, name: str, *, of: str) -> None:
    """``name``: a file with the same bytes as the file ``of`` (ADR-016)."""
    stored = catalog.find_content(conn, f"hash of {of}", other_than=f"C:/docs/{name}")
    assert stored is not None
    catalog.link_file(conn, facts(name, content=of), stored.id)


def names(hits: Sequence[FileHit]) -> list[str]:
    return [Path(hit.path).name for hit in hits]


def test_a_file_scores_as_its_best_chunk(
    conn: sqlite3.Connection, index: VectorIndex, search: SemanticSearch
) -> None:
    add_file(conn, index, "one-great-page.txt", [0.9, 0.1])
    add_file(conn, index, "many-good-pages.txt", [0.8, 0.8, 0.8])

    hits = search.search(QUERY)

    assert names(hits) == ["one-great-page.txt", "many-good-pages.txt"]  # not the sum, not the mean
    assert [hit.score for hit in hits] == pytest.approx([0.9, 0.8], abs=2e-3)


def test_equal_scores_are_ordered_by_path_whatever_the_order_added(
    conn: sqlite3.Connection, index: VectorIndex, search: SemanticSearch
) -> None:
    """Two runs of the same evaluation must give the same numbers (Phase 2)."""
    for name in ("c.txt", "a.txt", "best.txt", "b.txt"):
        add_file(conn, index, name, [0.9 if name == "best.txt" else 0.7])

    assert names(search.search(QUERY)) == ["best.txt", "a.txt", "b.txt", "c.txt"]
    assert names(search.search(QUERY, top=2)) == ["best.txt", "a.txt"]


def test_between_equal_chunks_the_result_points_at_the_first(
    conn: sqlite3.Connection, index: VectorIndex, search: SemanticSearch
) -> None:
    ids = add_file(conn, index, "repeats.txt", [0.4, 0.8, 0.8])

    (hit,) = search.search(QUERY)

    assert (hit.chunk_id, hit.locator_start) == (ids[1], 2)


def test_the_result_points_at_the_best_chunk(
    conn: sqlite3.Connection, index: VectorIndex, search: SemanticSearch
) -> None:
    ids = add_file(conn, index, "report.txt", [0.2, 0.95, 0.3])

    (hit,) = search.search(QUERY)

    assert (hit.chunk_id, hit.locator_kind, hit.locator_start, hit.locator_end) == (
        ids[1],
        "page",
        2,
        2,
    )
    assert hit.text == "chunk 1 of report.txt"
    assert hit.path == "C:/docs/report.txt"


def test_top_keeps_the_best_files_in_order(
    conn: sqlite3.Connection, index: VectorIndex, search: SemanticSearch
) -> None:
    for n, score in enumerate([0.3, 0.9, 0.5, 0.7, 0.1]):
        add_file(conn, index, f"file{n}.txt", [score])

    hits = search.search(QUERY, top=3)

    assert names(hits) == ["file1.txt", "file3.txt", "file2.txt"]


def test_more_chunks_are_fetched_when_the_closest_come_from_few_files(
    conn: sqlite3.Connection, index: VectorIndex, search: SemanticSearch
) -> None:
    # The 40 closest chunks are all in one file; the second file is found only after them.
    add_file(conn, index, "long.txt", [0.99 - n * 0.002 for n in range(40)])
    add_file(conn, index, "short.txt", [0.5])

    assert names(search.search(QUERY, top=2)) == ["long.txt", "short.txt"]


def test_fewer_files_than_top_are_all_returned(
    conn: sqlite3.Connection, index: VectorIndex, search: SemanticSearch
) -> None:
    add_file(conn, index, "a.txt", [0.5, 0.4])
    add_file(conn, index, "b.txt", [0.6])

    assert names(search.search(QUERY, top=10)) == ["b.txt", "a.txt"]


def test_an_empty_index_or_a_blank_query_finds_nothing(
    conn: sqlite3.Connection, index: VectorIndex, search: SemanticSearch, embedder: StubEmbedder
) -> None:
    assert search.search(QUERY) == []

    add_file(conn, index, "a.txt", [0.5])

    assert search.search("   ") == []
    assert embedder.queries == []  # neither search embedded anything


def test_top_must_be_at_least_1(search: SemanticSearch) -> None:
    with pytest.raises(ValueError, match="top must be at least 1"):
        search.search(QUERY, top=0)


def test_leftover_vectors_are_skipped(
    conn: sqlite3.Connection, index: VectorIndex, search: SemanticSearch
) -> None:
    index.add([999], np.stack([at(0.98)]))  # a leftover: no such chunk in the database
    add_file(conn, index, "done.txt", [0.5])

    assert names(search.search(QUERY)) == ["done.txt"]


def test_a_saved_vector_of_a_file_not_marked_yet_is_used(
    conn: sqlite3.Connection, index: VectorIndex, search: SemanticSearch
) -> None:
    """A crash between the save and the marking leaves a pending file with saved vectors: they
    are its chunks' own (chunk ids are never reused), so the file is found (ADR-023)."""
    add_file(conn, index, "saved-not-marked.txt", [0.99], indexed=False)
    add_file(conn, index, "done.txt", [0.5])

    assert names(search.search(QUERY)) == ["saved-not-marked.txt", "done.txt"]


def test_the_query_is_embedded_with_the_query_prompt(
    conn: sqlite3.Connection, index: VectorIndex, search: SemanticSearch, embedder: StubEmbedder
) -> None:
    add_file(conn, index, "a.txt", [0.5])

    search.search(QUERY)

    assert (embedder.queries, embedder.documents) == ([QUERY], 0)


# --- Opening the saved index, after a real indexing run with the fake model ---


@pytest.fixture
def settings(tmp_path: Path, kind: Literal["exact", "hnsw"]) -> Settings:
    return Settings(
        storage=StorageSettings(
            db_path=tmp_path / "data" / "index.db", vectors_path=tmp_path / "data" / "v.usearch"
        ),
        vector_index=VectorIndexSettings(kind=kind),
    )


@pytest.fixture
def indexed(tmp_path: Path, settings: Settings) -> Iterator[sqlite3.Connection]:
    root = tmp_path / "מסמכים"
    (root / "home").mkdir(parents=True)
    (root / "home" / "tomato_soup.md").write_text(
        "# Tomato soup\n\nSimmer tomatoes with basil and garlic.", encoding="utf-8"
    )
    (root / "notes.txt").write_text("The budget review moved to Thursday.", encoding="utf-8")
    connection = connect(settings.storage.db_path)
    index_folders([root], conn=connection, embedder=FakeEmbedder(256), settings=settings)
    yield connection
    connection.close()


def test_open_searches_the_saved_index(indexed: sqlite3.Connection, settings: Settings) -> None:
    search = SemanticSearch.open(indexed, FakeEmbedder(256), settings)

    hits = search.search("tomato basil garlic")

    assert names(hits) == ["tomato_soup.md", "notes.txt"]
    assert (hits[0].locator_kind, hits[0].locator_start) == ("line", 1)
    assert hits[0].score > hits[1].score


def test_open_refuses_an_index_made_with_another_model(
    indexed: sqlite3.Connection, settings: Settings
) -> None:
    with pytest.raises(SearchError, match=r"size 256.*size 128.*deepsearch index"):
        SemanticSearch.open(indexed, FakeEmbedder(128), settings)


def test_open_not_strict_waits_for_vectors_of_the_configured_model(
    indexed: sqlite3.Connection, settings: Settings
) -> None:
    other = FakeEmbedder(256, name="another-model")  # same size, other vectors

    search = SemanticSearch.open(indexed, other, settings, strict=False)

    assert search.waiting_for_model
    assert search.search("tomato basil garlic") == []


def test_open_not_strict_without_the_index_file_finds_nothing_until_it_is_saved(
    indexed: sqlite3.Connection, settings: Settings
) -> None:
    settings.storage.vectors_path.unlink()

    search = SemanticSearch.open(indexed, FakeEmbedder(256), settings, strict=False)

    assert search.search("tomato basil garlic") == []


def test_a_model_changed_by_another_run_is_never_searched(
    indexed: sqlite3.Connection, settings: Settings, tmp_path: Path
) -> None:
    search = SemanticSearch.open(indexed, FakeEmbedder(256), settings)
    assert search.search("tomato basil garlic")
    other = FakeEmbedder(256, name="another-model")

    index_folders([tmp_path / "מסמכים"], conn=indexed, embedder=other, settings=settings)

    assert search.search("tomato basil garlic") == []  # the new vectors aren't this model's
    assert search.waiting_for_model


def test_open_before_anything_is_indexed_finds_nothing(
    conn: sqlite3.Connection, settings: Settings
) -> None:
    search = SemanticSearch.open(conn, FakeEmbedder(256), settings)

    assert search.search("anything") == []


def test_open_with_the_index_file_missing_says_to_index_again(
    indexed: sqlite3.Connection, settings: Settings
) -> None:
    settings.storage.vectors_path.unlink()

    with pytest.raises(SearchError, match=r"no vector index.*deepsearch index"):
        SemanticSearch.open(indexed, FakeEmbedder(256), settings)


def test_copies_are_one_result_that_lists_every_location(
    conn: sqlite3.Connection, index: VectorIndex, search: SemanticSearch
) -> None:
    add_file(conn, index, "report.txt", [0.9])
    add_copy(conn, "backup of report.txt", of="report.txt")
    add_copy(conn, "a copy of report.txt", of="report.txt")
    add_file(conn, index, "other.txt", [0.5])

    hits = search.search(QUERY)

    assert names(hits) == ["a copy of report.txt", "other.txt"]  # the first path stands for all
    assert hits[0].also_at == ("C:/docs/backup of report.txt", "C:/docs/report.txt")
    assert hits[0].paths == (hits[0].path, *hits[0].also_at)
    assert hits[1].also_at == ()


def test_a_pending_copy_is_listed_with_its_content(
    conn: sqlite3.Connection, index: VectorIndex, search: SemanticSearch
) -> None:
    add_file(conn, index, "report.txt", [0.9], indexed=False)
    add_copy(conn, "backup.txt", of="report.txt")  # pending, like its content

    hits = search.search(QUERY)

    assert len(hits) == 1  # one result: copies share their chunks (ADR-016)


# --- Keeping up with the indexer's saved changes (store/delta.py, ADR-023 step 7) ---


def merging(settings: Settings, percent: float) -> Settings:
    """``settings`` with this merge share. The test index is tiny: one new file is already more
    than the default 5% of it."""
    rules = settings.vector_index.model_copy(update={"delta_merge_percent": percent})
    return settings.model_copy(update={"vector_index": rules})


class CountingLoads:
    """Stands in for ``load_index`` in the search module and counts the whole-index loads."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.count = 0
        self._real = load_index
        monkeypatch.setattr(semantic, "load_index", self)

    def __call__(self, *args: Any, **kwargs: Any) -> VectorIndex:
        self.count += 1
        return self._real(*args, **kwargs)


def index_again(tmp_path: Path, conn: sqlite3.Connection, settings: Settings) -> None:
    index_folders([tmp_path / "מסמכים"], conn=conn, embedder=FakeEmbedder(256), settings=settings)


def test_search_reads_only_the_changes_saved_after_it_opened(
    tmp_path: Path, indexed: sqlite3.Connection, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    search = SemanticSearch.open(indexed, FakeEmbedder(256), settings)
    loads = CountingLoads(monkeypatch)
    settings = merging(settings, percent=1000)
    (tmp_path / "מסמכים" / "lentils.txt").write_text("Red lentils with cumin.", encoding="utf-8")
    index_again(tmp_path, indexed, settings)

    assert names(search.search("red lentils with cumin"))[0] == "lentils.txt"

    (tmp_path / "מסמכים" / "notes.txt").unlink()
    index_again(tmp_path, indexed, settings)

    assert "notes.txt" not in names(search.search("the budget review moved to thursday"))
    assert loads.count == 0  # only the changes file was read
    assert delta.delta_path(settings.storage.vectors_path).exists()


def test_after_a_merge_search_loads_the_whole_index_again(
    tmp_path: Path, indexed: sqlite3.Connection, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    search = SemanticSearch.open(indexed, FakeEmbedder(256), settings)
    (tmp_path / "מסמכים" / "lentils.txt").write_text("Red lentils with cumin.", encoding="utf-8")
    index_again(tmp_path, indexed, merging(settings, percent=1000))
    search.search("anything")  # caught up with the changes file
    loads = CountingLoads(monkeypatch)
    (tmp_path / "מסמכים" / "jam.txt").write_text("Apricot jam on toast.", encoding="utf-8")

    index_again(tmp_path, indexed, merging(settings, percent=1e-6))  # this save is a merge

    assert not delta.delta_path(settings.storage.vectors_path).exists()
    assert names(search.search("apricot jam on toast"))[0] == "jam.txt"
    assert names(search.search("red lentils with cumin"))[0] == "lentils.txt"
    assert loads.count == 1


def test_after_a_merge_search_returns_exactly_what_it_returned_before(
    tmp_path: Path, indexed: sqlite3.Connection, settings: Settings
) -> None:
    (tmp_path / "מסמכים" / "lentils.txt").write_text("Red lentils with cumin.", encoding="utf-8")
    (tmp_path / "מסמכים" / "notes.txt").unlink()
    index_again(tmp_path, indexed, merging(settings, percent=1000))
    search = SemanticSearch.open(indexed, FakeEmbedder(256), settings)
    queries = ["red lentils with cumin", "tomato basil garlic", "budget review"]
    before = [search.search(query) for query in queries]
    path = settings.storage.vectors_path

    merged, _ = delta.open_index(path, dims=256, settings=settings.vector_index)
    merged.save(path)  # what a merge does: the whole index, with the changes in it ...
    delta.discard(delta.delta_path(path))  # ... then the changes file goes

    assert [search.search(query) for query in queries] == before
    fresh = SemanticSearch.open(indexed, FakeEmbedder(256), settings)
    assert [fresh.search(query) for query in queries] == before


def test_before_anything_is_saved_search_waits_quietly(
    conn: sqlite3.Connection, settings: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    search = SemanticSearch.open(conn, FakeEmbedder(256), settings)

    assert search.search("anything") == []
    assert search.search("anything else") == []
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]
