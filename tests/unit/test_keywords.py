"""The keyword index (FTS5): written and deleted with the chunks, symmetric, rebuilt when the
analyzer changes, and filled from stored text when an older index is upgraded."""

import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from deepsearch.store import catalog, keywords
from deepsearch.store.catalog import FileFacts, NewChunk
from deepsearch.store.db import MIGRATIONS, connect, get_meta, migrate, set_meta


@pytest.fixture
def db(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    conn = connect(tmp_path / "index.db")
    yield conn
    conn.close()  # Windows can't delete the temp folder while the file is open


def write(
    conn: sqlite3.Connection, path: str, *texts: str, content: str | None = None
) -> list[int]:
    """Store a file with one chunk per text; returns the chunk ids."""
    facts = FileFacts(path, "txt", 10, 1, content or (path.encode().hex() * 64)[:64])
    chunks = [NewChunk(text, "page", 1, 1, "en") for text in texts]
    return catalog.write_file(conn, facts, chunks).chunk_ids


def found(conn: sqlite3.Connection, query: str) -> list[int]:
    return [hit.chunk_id for hit in keywords.match(conn, query)]


def rows(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT COUNT(*) FROM chunks_fts").fetchone()[0]


# ---------------------------------------------------------------- the runtime


def test_this_sqlite_has_fts5_with_contentless_delete() -> None:
    """Contentless deletes need SQLite 3.43. CI's Python may bundle another SQLite than ours."""
    assert sqlite3.sqlite_version_info >= (3, 43, 0)
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE VIRTUAL TABLE t USING fts5(x, content = '', contentless_delete = 1)")
    conn.close()


# ---------------------------------------------------------------- matching


def test_a_written_chunk_is_found_by_its_words(db: sqlite3.Connection) -> None:
    ids = write(db, "C:/a.txt", "The quarterly budget review", "Notes about the garden")

    assert found(db, "budget") == [ids[0]]
    assert found(db, "garden") == [ids[1]]
    assert found(db, "volcano") == []


def test_matching_is_symmetric_case_and_accents_dont_matter(db: sqlite3.Connection) -> None:
    ids = write(db, "C:/a.txt", "Meeting at the CAFÉ downtown")

    assert found(db, "cafe") == ids
    assert found(db, "Café") == ids


def test_an_identifier_is_found_whole_and_by_its_parts(db: sqlite3.Connection) -> None:
    invoice, other = write(db, "C:/a.txt", "Invoice INV-2024-11 is paid", "Totals for 2024 and 11")

    assert found(db, "INV-2024-11")[0] == invoice  # the whole form is rare, so it ranks first
    assert found(db, "inv202411") == [invoice]
    assert set(found(db, "2024")) == {invoice, other}


def test_more_matching_words_rank_higher(db: sqlite3.Connection) -> None:
    one, both = write(db, "C:/a.txt", "solar panels on the roof", "solar inverter fault codes")

    hits = keywords.match(db, "solar inverter")

    assert [hit.chunk_id for hit in hits] == [both, one]
    assert hits[0].score > hits[1].score > 0


def test_a_query_without_words_finds_nothing(db: sqlite3.Connection) -> None:
    write(db, "C:/a.txt", "some text")

    assert found(db, "") == []
    assert found(db, "  -- !! ") == []
    assert keywords.match(db, "text", limit=0) == []


def test_query_syntax_is_never_interpreted(db: sqlite3.Connection) -> None:
    ids = write(db, "C:/a.txt", "near and or not")

    assert found(db, 'NEAR(and or) NOT "') == ids  # plain words, no FTS5 operators


def test_ties_are_ordered_by_chunk_id_and_the_limit_is_kept(db: sqlite3.Connection) -> None:
    ids = write(db, "C:/a.txt", *(["same words here"] * 5))

    assert found(db, "same") == ids
    assert [hit.chunk_id for hit in keywords.match(db, "same", limit=2)] == ids[:2]


def test_build_query_quotes_each_word_once() -> None:
    assert keywords.build_query(["a", 'b"c', "a"]) == '"a" OR "b""c"'


# ---------------------------------------------------------------- kept in step with the chunks


def test_rewriting_a_file_replaces_its_keyword_rows(db: sqlite3.Connection) -> None:
    write(db, "C:/a.txt", "old words", content="1" * 64)
    new = write(db, "C:/a.txt", "fresh words", content="2" * 64)

    assert found(db, "old") == []
    assert found(db, "fresh") == new
    assert rows(db) == 1


def test_deleting_a_file_deletes_its_keyword_rows(db: sqlite3.Connection) -> None:
    write(db, "C:/a.txt", "goodbye text")
    file_id = catalog.file_records(db)["C:/a.txt"].id

    catalog.delete_files(db, [file_id])

    assert found(db, "goodbye") == []
    assert rows(db) == 0


def test_copies_share_one_set_of_keyword_rows(db: sqlite3.Connection) -> None:
    ids = write(db, "C:/a.txt", "shared text", content="3" * 64)
    stored = catalog.find_content(db, "3" * 64, other_than="C:/copy/a.txt")
    assert stored is not None
    catalog.link_file(db, FileFacts("C:/copy/a.txt", "txt", 10, 1, "3" * 64), stored.id)

    assert found(db, "shared") == ids
    assert rows(db) == 1


def test_keyword_only_chunks_are_indexed_too(db: sqlite3.Connection) -> None:
    facts = FileFacts("C:/long.txt", "txt", 10, 1, "4" * 64)
    chunk = NewChunk("deep inside a long log", "line", 900, 950, "en", vector=False)
    ids = catalog.write_file(db, facts, [chunk]).chunk_ids

    assert found(db, "log") == ids


# ---------------------------------------------------------------- upgrades and rebuilds


def test_an_older_index_is_filled_from_its_stored_text_on_upgrade(tmp_path: Path) -> None:
    conn = sqlite3.connect(tmp_path / "index.db", autocommit=True)
    migrate(conn, MIGRATIONS[:3])
    conn.execute("INSERT INTO contents (hash) VALUES (?)", ("5" * 64,))
    for ordinal, text in enumerate(["alpha report", "beta summary"]):
        conn.execute(
            "INSERT INTO chunks (content_id, ordinal, locator_kind, locator_start, locator_end,"
            " text, lang) VALUES (1, ?, 'page', 1, 1, ?, 'en')",
            (ordinal, text),
        )
    conn.close()

    upgraded = connect(tmp_path / "index.db")

    assert found(upgraded, "beta") == [2]
    assert rows(upgraded) == 2
    assert get_meta(upgraded, keywords.ANALYZER_KEY) == keywords.ANALYZER
    upgraded.close()


def test_an_index_made_with_another_analyzer_is_rebuilt(tmp_path: Path) -> None:
    conn = connect(tmp_path / "index.db")
    ids = write(conn, "C:/a.txt", "rebuild me")
    set_meta(conn, keywords.ANALYZER_KEY, "older")
    conn.execute("DELETE FROM chunks_fts")  # what an older analyzer wrote is gone
    conn.close()

    reopened = connect(tmp_path / "index.db")

    assert found(reopened, "rebuild") == ids
    assert keywords.is_current(reopened)
    assert keywords.ensure_current(reopened) is False  # nothing to do the second time
    reopened.close()


# ---------------------------------------------------------------- Hebrew prefix modes (Phase 5)


def test_a_hebrew_word_finds_its_prefixed_forms(db: sqlite3.Connection) -> None:
    ids = write(db, "C:/a.txt", "ובבית הספר למדנו", "חוזה שכירות דו־שנתי")

    assert found(db, "בית") == [ids[0]]
    assert found(db, "בחוזה") == [ids[1]]
    assert found(db, "דו-שנתי") == [ids[1]]


def test_the_index_records_its_prefix_mode(tmp_path: Path) -> None:
    conn = connect(tmp_path / "index.db", hebrew_prefixes="none")
    assert get_meta(conn, keywords.ANALYZER_KEY) == keywords.analyzer("none")
    assert keywords.prefix_mode(conn) == "none"
    conn.close()


def test_changing_the_prefix_mode_rebuilds_the_index(tmp_path: Path) -> None:
    conn = connect(tmp_path / "index.db", hebrew_prefixes="none")
    ids = write(conn, "C:/a.txt", "ובבית הספר")
    assert found(conn, "בית") == []  # whole words only
    conn.close()

    reopened = connect(tmp_path / "index.db", hebrew_prefixes="rules")

    assert keywords.prefix_mode(reopened) == "rules"
    assert found(reopened, "בית") == ids  # rebuilt with the variants, searched with them too
    assert keywords.ensure_current(reopened, "rules") is False
    reopened.close()


# ---------------------------------------------------------------- word coverage (Phase 7)


def test_coverage_is_the_share_of_query_words_found_anywhere(db: sqlite3.Connection) -> None:
    write(db, "a.txt", "The car insurance policy covers theft.")
    assert keywords.coverage(db, "car insurance policy") == 1.0
    assert keywords.coverage(db, "motorcycle insurance policy") == pytest.approx(2 / 3)
    assert keywords.coverage(db, "... !!") is None  # a query without words


def test_a_code_that_doesnt_exist_has_a_missing_word(db: sqlite3.Connection) -> None:
    write(db, "b.txt", "Invoice INV-2024-11 for the studio.")
    assert keywords.coverage(db, "INV-2024-11") == 1.0  # found whole
    assert keywords.coverage(db, "INV-2023-05") == pytest.approx(1 / 4)  # only "inv" is there


def test_a_hebrew_word_counts_as_found_through_its_prefix_variants(db: sqlite3.Connection) -> None:
    write(db, "c.txt", "הבית שלנו ליד הים")
    assert keywords.coverage(db, "ובבית") == 1.0  # "בית" is in the index (from "הבית")
    assert keywords.coverage(db, "בית ספר") == 0.5


def test_a_code_inside_a_path_is_found_by_itself(db: sqlite3.Connection) -> None:
    write(db, "d.md", "Log in at https://portal.example.org/apex/r/f_login1004/login_desktop")
    assert found(db, "f_login1004")
    assert keywords.coverage(db, "f_login1004") == 1.0  # so "No results found" stays away
