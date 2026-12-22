"""Filters before ranking (Phase 11): every search ranks only the files in its ``scope``."""

import hashlib
import sqlite3
from collections.abc import Iterator
from datetime import date, datetime
from pathlib import Path

import numpy as np
import pytest
from usearch_check import require_usearch

from deepsearch.core.config import VectorIndexSettings
from deepsearch.models.fake import FakeEmbedder
from deepsearch.search.by_name import NameSearch
from deepsearch.search.fusion import RRF
from deepsearch.search.hybrid import HybridSearch
from deepsearch.search.lexical import LexicalSearch
from deepsearch.search.semantic import SemanticSearch
from deepsearch.store.catalog import FileFacts, NewChunk, write_file
from deepsearch.store.db import connect
from deepsearch.store.filters import FileFilter, Scope, chunks_in, scope_of
from deepsearch.store.vectors import VectorIndex, new_index

DIMS = 64
PDF = FileFilter(ext=("pdf",))
TEXT = "the yearly budget of the house"


class Index:
    """A small index: files with one chunk each, searchable by meaning, words and name."""

    def __init__(self, conn: sqlite3.Connection, vectors: VectorIndex) -> None:
        self.conn = conn
        self.vectors = vectors
        self.embedder = FakeEmbedder(DIMS)
        self.known: set[int] = set()

    def add(self, path: str, text: str = TEXT, when: datetime | None = None) -> None:
        when = when or datetime(2026, 6, 1, 12)
        facts = FileFacts(
            path=path,
            ext=path.rsplit(".", 1)[-1],
            size=len(text),
            mtime_ns=int(when.timestamp()) * 1_000_000_000,
            content_hash=hashlib.sha256(text.encode("utf-8")).hexdigest(),
        )
        write_file(self.conn, facts, [NewChunk(text, "page", 1, 1, "en")])
        ids = [int(r[0]) for r in self.conn.execute("SELECT id FROM chunks ORDER BY id")]
        new = [i for i in ids if i not in self.known]
        if new:
            self.vectors.add(new, self.embedder.embed_queries([text]))
            self.known.update(new)

    def scope(self, file_filter: FileFilter) -> Scope | None:
        return scope_of(self.conn, file_filter)

    def searches(self) -> dict[str, SemanticSearch | LexicalSearch | NameSearch | HybridSearch]:
        meaning = SemanticSearch(self.conn, self.vectors, self.embedder)
        words, name = LexicalSearch(self.conn), NameSearch(self.conn)
        both = HybridSearch({"meaning": meaning, "words": words, "name": name}, RRF())
        return {"meaning": meaning, "words": words, "name": name, "hybrid": both}


@pytest.fixture(params=["exact", "hnsw"])
def index(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Index]:
    if request.param == "hnsw":
        require_usearch()
    conn = connect(tmp_path / "index.db")
    made = Index(conn, new_index(DIMS, VectorIndexSettings(kind=request.param)))
    yield made
    conn.close()


KINDS = ["meaning", "words", "name", "hybrid"]


@pytest.mark.parametrize("kind", KINDS)
def test_only_files_in_the_scope_are_found(index: Index, kind: str) -> None:
    index.add("C:/docs/budget house.docx", TEXT + " one")
    index.add("C:/docs/budget house.pdf", TEXT + " two")
    search = index.searches()[kind]

    assert len(search.search("budget house", 10)) == 2
    found = search.search("budget house", 10, scope=index.scope(PDF))
    assert [hit.path for hit in found] == ["C:/docs/budget house.pdf"]


@pytest.mark.parametrize("kind", KINDS)
def test_a_match_below_many_others_is_still_found(index: Index, kind: str) -> None:
    """The reason to filter first: dropping results afterwards would lose the only PDF, which
    ranks below every Word file."""
    for number in range(60):
        index.add(f"C:/docs/budget house {number}.docx", f"budget house {number}")
    index.add("C:/docs/old papers of the budget.pdf", "budget, and many other words about trees")

    found = index.searches()[kind].search("budget house", 1, scope=index.scope(PDF))
    assert [hit.path for hit in found] == ["C:/docs/old papers of the budget.pdf"]


@pytest.mark.parametrize("kind", KINDS)
def test_a_copy_outside_the_scope_is_not_named(index: Index, kind: str) -> None:
    index.add("C:/a/budget.pdf", TEXT, datetime(2025, 1, 5))
    index.add("C:/b/budget.pdf", TEXT, datetime(2026, 6, 5))
    june = index.scope(FileFilter(date_from=date(2026, 6, 1), date_to=date(2026, 6, 30)))

    (hit,) = index.searches()[kind].search("budget", 10, scope=june)
    assert hit.paths == ("C:/b/budget.pdf",)


@pytest.mark.parametrize("kind", KINDS)
def test_a_scope_with_no_file_finds_nothing(index: Index, kind: str) -> None:
    index.add("C:/docs/budget.docx")
    assert index.searches()[kind].search("budget", 10, scope=index.scope(PDF)) == []


def test_among_ranks_like_a_full_search_and_ignores_unknown_ids(index: Index) -> None:
    rng = np.random.default_rng(3)
    rows = rng.normal(size=(200, DIMS)).astype(np.float32)
    rows /= np.linalg.norm(rows, axis=1, keepdims=True)
    index.vectors.add(list(range(1, 201)), rows)
    query = rows[0]
    everything = index.vectors.search(query, 200, among=list(range(1, 201)))
    evens = list(range(2, 201, 2))

    found = index.vectors.search(query, 10, among=[*evens, 9999])

    assert [n.chunk_id for n in found] == [n.chunk_id for n in everything if n.chunk_id % 2 == 0][
        :10
    ]
    assert index.vectors.search(query, 10, among=[]) == []
    assert index.vectors.search(query, 10, among=[9999]) == []


def test_an_empty_filter_has_no_scope(index: Index) -> None:
    index.add("C:/docs/budget.docx")
    assert index.scope(FileFilter()) is None
    pdf = index.scope(PDF)
    assert pdf is not None
    assert chunks_in(index.conn, pdf) == []


def test_the_words_are_matched_once_not_once_per_file(index: Index) -> None:
    """FTS5 can look up each allowed id with its own word search: 1.2 s instead of 10 ms on 2,000
    files. In SQLite's plan, "=" after the table's index marks that lookup."""
    index.add("C:/docs/budget.pdf")
    scope = index.scope(PDF)
    ran: list[str] = []
    index.conn.set_trace_callback(ran.append)
    LexicalSearch(index.conn).search("budget", scope=scope)
    NameSearch(index.conn).search("budget", scope=scope)
    index.conn.set_trace_callback(None)

    matches = [sql for sql in ran if " MATCH " in sql and "json_each" in sql]
    assert len(matches) == 3  # the words, the names, the pieces of names
    for sql in matches:
        plan = [str(row[3]) for row in index.conn.execute(f"EXPLAIN QUERY PLAN {sql}")]
        (scan,) = [step for step in plan if "VIRTUAL TABLE" in step and "json_each" not in step]
        assert "=" not in scan.split("INDEX", 1)[1], scan
