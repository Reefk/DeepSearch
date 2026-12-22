"""Name search (search/by_name.py): files ranked by how well their name matches, typos included."""

import sqlite3
from collections.abc import Iterator, Sequence
from pathlib import Path

import pytest

from deepsearch.search.by_name import (
    EXACT_BONUS,
    NameSearch,
    typo_distance,
    word_matches,
)
from deepsearch.search.results import NAME_LOCATOR, FileHit
from deepsearch.store import catalog
from deepsearch.store.catalog import FileFacts, NewChunk
from deepsearch.store.db import connect


@pytest.fixture
def db(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    conn = connect(tmp_path / "index.db")
    yield conn
    conn.close()  # Windows can't delete the temp folder while the file is open


def facts(path: str, content: str = "") -> FileFacts:
    content_hash = (content or path.encode().hex()).ljust(64, "0")[:64]
    return FileFacts(path, path.rsplit(".", 1)[-1], 10, 1, content_hash)


def indexed(conn: sqlite3.Connection, path: str, *texts: str, content: str = "") -> list[int]:
    chunks = [NewChunk(text, "page", page, page, "en") for page, text in enumerate(texts, 1)]
    written = catalog.write_file(conn, facts(path, content), chunks)
    catalog.mark_indexed(conn, [written.file_id], "model")
    return written.chunk_ids


def paths(hits: Sequence[FileHit]) -> list[str]:
    return [hit.path for hit in hits]


def test_an_exact_name_comes_first_then_one_that_starts_with_it(db: sqlite3.Connection) -> None:
    indexed(db, "C:/a/budget.xlsx", "numbers")
    indexed(db, "C:/a/budget_2024.xlsx", "more numbers")
    indexed(db, "C:/a/old_budget_notes.txt", "notes")

    hits = NameSearch(db).search("budget")

    assert paths(hits) == ["C:/a/budget.xlsx", "C:/a/budget_2024.xlsx", "C:/a/old_budget_notes.txt"]
    assert hits[0].score == 1 + EXACT_BONUS


def test_a_typo_still_finds_the_file(db: sqlite3.Connection) -> None:
    indexed(db, "C:/a/budget_2024.xlsx", "numbers")
    indexed(db, "C:/a/recipes.txt", "soup")

    assert paths(NameSearch(db).search("budgt")) == ["C:/a/budget_2024.xlsx"]


def test_one_shared_piece_is_not_a_match(db: sqlite3.Connection) -> None:
    indexed(db, "C:/a/budget.xlsx", "numbers")

    assert NameSearch(db).search("abudxyzqw") == []


def test_a_folder_word_finds_the_files_in_it(db: sqlite3.Connection) -> None:
    indexed(db, "C:/Taxes/2023/form.pdf", "form")
    indexed(db, "C:/Home/form.pdf", "form", content="2")

    assert paths(NameSearch(db).search("taxes")) == ["C:/Taxes/2023/form.pdf"]


@pytest.mark.parametrize(
    ("query", "folder"),
    [
        ("יוון", "יוון 2024"),
        ("שלג בשוויץ", "שוויץ 2023"),  # ב glued on in the query
        ("ביוון", "יוון 2024"),
        ("תמונות משוויץ", "שוויץ 2023"),
        ("מהטיול", "טיול"),  # two prefixes
        ("שוויץ", "טיול בשוויץ"),  # and glued on in the folder's name
        ("יוון", "חופשה ביוון"),
    ],
)
def test_a_hebrew_word_finds_the_folder_with_or_without_its_prefix(
    db: sqlite3.Connection, query: str, folder: str
) -> None:
    """v0.11.1: "שלג בשוויץ" found nothing although a folder is called "שוויץ 2023"."""
    catalog.write_name_only(db, facts(f"C:/Photos/{folder}/IMG_0001.heic"))
    catalog.write_name_only(db, facts("C:/Photos/איטליה/IMG_0002.heic"))

    assert paths(NameSearch(db).search(query)) == [f"C:/Photos/{folder}/IMG_0001.heic"]


def test_a_hebrew_word_with_a_prefix_counts_as_one_word(db: sqlite3.Connection) -> None:
    """Its forms are one word of the query: not three, of which one matches."""
    catalog.write_name_only(db, facts("C:/Photos/שוויץ/IMG_0001.heic"))

    (hit,) = NameSearch(db).search("שלג בשוויץ")

    assert hit.score == 0.5


def test_a_name_only_file_is_found_without_a_chunk(db: sqlite3.Connection) -> None:
    catalog.write_name_only(db, facts("C:/photos/beach_trip.jpg"))

    (hit,) = NameSearch(db).search("beach trip")

    assert hit.path == "C:/photos/beach_trip.jpg"
    assert (hit.chunk_id, hit.locator_kind, hit.text) == (0, NAME_LOCATOR, "")


def test_an_indexed_file_points_at_its_first_chunk_and_copies_are_one_result(
    db: sqlite3.Connection,
) -> None:
    ids = indexed(db, "C:/a/plan.txt", "first page", "second page", content="7")
    content = catalog.find_content(
        db, facts("C:/b/plan.txt", "7").content_hash or "", other_than=""
    )
    assert content is not None
    catalog.link_file(db, facts("C:/b/plan.txt", "7"), content.id)  # a copy (ADR-016)

    (hit,) = NameSearch(db).search("plan")

    assert hit.chunk_id == ids[0]
    assert hit.paths == ("C:/a/plan.txt", "C:/b/plan.txt")


def test_files_waiting_for_their_vectors_are_found_by_name(db: sqlite3.Connection) -> None:
    """A pending file's text is stored: its result points at its first chunk (ADR-023)."""
    written = catalog.write_file(db, facts("C:/a/draft.txt"), [NewChunk("x", "page", 1, 1, "en")])

    hits = NameSearch(db).search("draft")

    assert [(hit.path, hit.chunk_id) for hit in hits] == [("C:/a/draft.txt", written.chunk_ids[0])]


def test_top_is_kept_and_checked(db: sqlite3.Connection) -> None:
    for n in range(3):
        indexed(db, f"C:/a/report_{n}.txt", "text", content=str(n))

    assert len(NameSearch(db).search("report", top=2)) == 2
    with pytest.raises(ValueError, match="top"):
        NameSearch(db).search("report", top=0)


def test_words_that_only_share_pieces_are_not_a_match(db: sqlite3.Connection) -> None:
    """Found on the owner's real files: "resume" matched backtest_result_example.png."""
    catalog.write_name_only(db, facts("C:/a/backtest_result_example.png"))

    assert NameSearch(db).search("resume") == []


@pytest.mark.parametrize(
    ("term", "word", "matches"),
    [
        ("budget", "budget", True),
        ("budg", "budget", True),  # the start of a word
        ("bu", "budget", False),  # too short to be a start
        ("budgt", "budget", True),  # a letter missing
        ("invoce", "invoice", True),
        ("invocie", "invoice", True),  # two letters swapped count as one typo
        ("resume", "result", False),  # two letters apart
        ("cv", "cd", False),  # too short for a typo
        ("presentatoin", "presentation", True),  # long: two typos allowed
        ("תקציב", "תקציב", True),
        ("תקצב", "תקציב", True),
    ],
)
def test_a_query_word_matches_a_name_word(term: str, word: str, matches: bool) -> None:
    assert word_matches(term, word) is matches


def test_typo_distance() -> None:
    assert typo_distance("kitten", "sitting") == 3
    assert typo_distance("abcd", "abdc") == 1
    assert typo_distance("", "abc") == 3
    assert typo_distance("same", "same") == 0
