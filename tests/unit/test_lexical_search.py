"""Keyword search (search/lexical.py): files ranked by their best-matching chunk, with the same
result rules as meaning search."""

import sqlite3
from collections.abc import Iterator, Sequence
from pathlib import Path

import pytest

from deepsearch.search.lexical import LexicalSearch
from deepsearch.search.results import FileHit
from deepsearch.store import catalog
from deepsearch.store.catalog import FileFacts, NewChunk
from deepsearch.store.db import connect


@pytest.fixture
def db(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    conn = connect(tmp_path / "index.db")
    yield conn
    conn.close()  # Windows can't delete the temp folder while the file is open


def store(
    conn: sqlite3.Connection, path: str, *texts: str, content: str = "", indexed: bool = True
) -> list[int]:
    """Store a file with one chunk per text (one page each); returns the chunk ids."""
    content_hash = (content or path.encode().hex() * 64)[:64]
    facts = FileFacts(path, "txt", 10, 1, content_hash)
    chunks = [NewChunk(text, "page", page, page, "en") for page, text in enumerate(texts, 1)]
    written = catalog.write_file(conn, facts, chunks)
    if indexed:
        catalog.mark_indexed(conn, [written.file_id], "model")
    return written.chunk_ids


def paths(hits: Sequence[FileHit]) -> list[str]:
    return [hit.path for hit in hits]


def test_an_exact_identifier_finds_its_file_first(db: sqlite3.Connection) -> None:
    store(db, "C:/work/invoice.docx", "Invoice INV-2024-11 for the November order")
    store(db, "C:/work/report.txt", "In 2024 we sent 11 invoices")
    store(db, "C:/work/notes.txt", "Garden notes")

    hits = LexicalSearch(db).search("INV-2024-11")

    assert paths(hits) == ["C:/work/invoice.docx", "C:/work/report.txt"]


def test_a_file_scores_as_its_best_chunk_and_points_at_it(db: sqlite3.Connection) -> None:
    ids = store(db, "C:/a.txt", "nothing here", "solar inverter fault", "solar panels")

    (hit,) = LexicalSearch(db).search("solar inverter")

    assert hit.chunk_id == ids[1]
    assert (hit.locator_kind, hit.locator_start, hit.locator_end) == ("page", 2, 2)
    assert hit.text == "solar inverter fault"
    assert hit.score > 0


def test_copies_are_one_result_with_every_location(db: sqlite3.Connection) -> None:
    store(db, "C:/a/budget.txt", "budget plan", content="1" * 64)
    store(db, "C:/b/budget.txt", "budget plan", content="1" * 64)

    (hit,) = LexicalSearch(db).search("budget")

    assert hit.paths == ("C:/a/budget.txt", "C:/b/budget.txt")


def test_files_waiting_for_their_vectors_are_found_by_keyword(db: sqlite3.Connection) -> None:
    """A pending file's text is stored: keyword search finds it at once (ADR-023)."""
    store(db, "C:/done.txt", "harbour map")
    store(db, "C:/pending.txt", "harbour map again", indexed=False)

    assert sorted(paths(LexicalSearch(db).search("harbour"))) == ["C:/done.txt", "C:/pending.txt"]


def test_equal_scores_are_ordered_by_path_and_top_is_kept(db: sqlite3.Connection) -> None:
    for name in ["c", "a", "b"]:
        store(db, f"C:/{name}.txt", "same words", content=name * 64)

    assert paths(LexicalSearch(db).search("same")) == ["C:/a.txt", "C:/b.txt", "C:/c.txt"]
    assert paths(LexicalSearch(db).search("same", top=2)) == ["C:/a.txt", "C:/b.txt"]


def test_a_query_without_matching_words_finds_nothing(db: sqlite3.Connection) -> None:
    store(db, "C:/a.txt", "some text")

    assert LexicalSearch(db).search("volcano") == []
    assert LexicalSearch(db).search("   ") == []


def test_bad_arguments_are_refused(db: sqlite3.Connection) -> None:
    with pytest.raises(ValueError, match="top"):
        LexicalSearch(db).search("x", top=0)
    with pytest.raises(ValueError, match="candidates"):
        LexicalSearch(db, candidates=0)
