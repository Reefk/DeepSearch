"""SQLite FTS5 is available in this Python build, with the tokenizer options Phase 3 relies on."""

import sqlite3
from collections.abc import Iterator

import pytest


@pytest.fixture
def fts() -> Iterator[sqlite3.Connection]:
    con = sqlite3.connect(":memory:")
    con.execute(
        "CREATE VIRTUAL TABLE docs USING fts5(body, tokenize = 'unicode61 remove_diacritics 2')"
    )
    con.executemany(
        "INSERT INTO docs(body) VALUES (?)",
        [("שלום חברים",), ("שָׁלוֹם עולם",), ("café résumé",), ("invoice INV-2024-11",)],
    )
    yield con
    con.close()


def match(con: sqlite3.Connection, query: str) -> list[str]:
    return [row[0] for row in con.execute("SELECT body FROM docs WHERE docs MATCH ?", (query,))]


def test_hebrew_word_matches(fts: sqlite3.Connection) -> None:
    assert match(fts, "חברים") == ["שלום חברים"]


def test_latin_diacritics_are_removed(fts: sqlite3.Connection) -> None:
    assert match(fts, "cafe") == ["café résumé"]
    assert match(fts, "resume") == ["café résumé"]


def test_hebrew_niqqud_is_not_removed_by_sqlite(fts: sqlite3.Connection) -> None:
    """Characterization test: remove_diacritics only covers Latin-script marks.

    A plain query does not find the pointed word, so DeepSearch must strip niqqud itself (Phase 3
    Hebrew normalizer, applied symmetrically to index and query). If this ever starts matching,
    SQLite changed and the Phase 3 design should be revisited.
    """
    assert match(fts, "שלום") == ["שלום חברים"]
