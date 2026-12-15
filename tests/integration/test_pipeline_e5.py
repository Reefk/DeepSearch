"""The indexing pipeline and semantic search with the real default model on the 100-file corpus.

The model loads from the local cache only (``HF_HUB_OFFLINE=1`` in CI, see test_e5_model.py).
Indexing the corpus takes ~15 s on a laptop CPU.
"""

import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest

from deepsearch.core.config import Settings, StorageSettings
from deepsearch.ingest.pipeline import IndexReport, index_folders
from deepsearch.models.registry import get_model
from deepsearch.models.sentence_transformer import SentenceTransformerEmbedder
from deepsearch.search.semantic import SemanticSearch
from deepsearch.store import catalog, delta
from deepsearch.store.db import connect
from deepsearch.store.vectors import VectorIndex

CORPUS = Path(__file__).parents[1] / "fixtures" / "corpus" / "en"


@dataclass(frozen=True)
class Indexed:
    e5: SentenceTransformerEmbedder
    settings: Settings
    conn: sqlite3.Connection
    report: IndexReport

    def index(self) -> VectorIndex:
        return delta.open_index(self.settings.storage.vectors_path, dims=self.e5.dims)[0]


@pytest.fixture(scope="module")
def indexed(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Indexed]:
    e5 = SentenceTransformerEmbedder.load(get_model("intfloat/multilingual-e5-small"), device="cpu")
    data = tmp_path_factory.mktemp("index")
    settings = Settings(
        storage=StorageSettings(db_path=data / "index.db", vectors_path=data / "vectors.usearch")
    )
    conn = connect(settings.storage.db_path)
    report = index_folders([CORPUS], conn=conn, embedder=e5, settings=settings)
    yield Indexed(e5, settings, conn, report)
    conn.close()


def test_every_file_of_the_corpus_is_indexed(indexed: Indexed) -> None:
    report = indexed.report
    assert (report.found, report.embedded, report.failed, report.empty) == (100, 100, 0, 0)
    rows = indexed.conn.execute("SELECT DISTINCT status FROM files").fetchall()
    assert {row[0] for row in rows} == {"indexed"}
    assert sorted(indexed.index().chunk_ids()) == catalog.chunk_ids(indexed.conn).tolist()


@pytest.mark.parametrize(
    ("query", "answer"),
    [
        (
            "lessons from the outage when a domain name record vanished during the provider switch",
            "work/incidents/postmortem-dns-outage.md",
        ),
        (
            "is the high-speed rail ticket for tourists valid on the fastest trains",
            "travel/japan-rail-pass-notes.md",
        ),
        ("apartment lease summary", "home/apartment/apartment-lease-summary.docx"),
        ("home insurance", "home/insurance/home-insurance-policy.pdf"),
        ("INV-2024-11", "work/invoices/invoice-INV-2024-11.docx"),
        ("policy HI-4410-2025", "home/insurance/home-insurance-policy.pdf"),
    ],
)
def test_a_query_finds_its_file_in_the_top_3(indexed: Indexed, query: str, answer: str) -> None:
    """Queries from the evaluation set (eval/queries/fixture-en.jsonl)."""
    search = SemanticSearch.open(indexed.conn, indexed.e5, indexed.settings)

    hits = search.search(query, top=3)

    files = [Path(hit.path).relative_to(CORPUS).as_posix() for hit in hits]
    assert answer in files, files


def test_a_result_points_at_the_page_with_the_answer(indexed: Indexed) -> None:
    search = SemanticSearch.open(indexed.conn, indexed.e5, indexed.settings)

    (best,) = search.search("policy HI-4410-2025", top=1)

    assert (best.locator_kind, best.locator_start) == ("page", 1)
    assert "HI-4410-2025" in best.text


def test_a_second_run_embeds_nothing_and_writes_nothing(indexed: Indexed) -> None:
    path = indexed.settings.storage.vectors_path
    written_at = path.stat().st_mtime_ns

    report = index_folders(
        [CORPUS], conn=indexed.conn, embedder=indexed.e5, settings=indexed.settings
    )

    assert (report.unchanged, report.embedded, report.saves) == (100, 0, 0)
    assert path.stat().st_mtime_ns == written_at
