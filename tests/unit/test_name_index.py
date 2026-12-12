"""The name index (store/name_index.py): every file's name, by words and by 3-letter pieces, kept
in step with the files table."""

import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from deepsearch.store import catalog, name_index
from deepsearch.store.catalog import FileFacts, FileStatus, NewChunk
from deepsearch.store.db import MIGRATIONS, connect, get_meta, migrate, set_meta


@pytest.fixture
def db(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    conn = connect(tmp_path / "index.db")
    yield conn
    conn.close()  # Windows can't delete the temp folder while the file is open


def facts(path: str) -> FileFacts:
    return FileFacts(path, path.rsplit(".", 1)[-1], 10, 1, path.encode().hex().ljust(64, "0")[:64])


def write(conn: sqlite3.Connection, path: str) -> int:
    return catalog.write_file(conn, facts(path), [NewChunk("text", "page", 1, 1, "en")]).file_id


def rows(conn: sqlite3.Connection, table: str = "names_words") -> int:
    return int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])


def test_pieces_are_three_letters_of_each_word() -> None:
    assert name_index.pieces("budget q3") == {"bud", "udg", "dge", "get"}
    assert name_index.pieces("ab") == set()


def test_a_new_file_is_found_by_a_word_of_its_name_or_folder(db: sqlite3.Connection) -> None:
    invoice = write(db, "C:/Finance/Invoice_November_2024.pdf")
    write(db, "C:/Home/recipes.txt")

    assert name_index.candidates(db, "november") == [invoice]
    assert name_index.candidates(db, "finance") == [invoice]


def test_a_typo_or_a_part_of_a_word_is_found_by_pieces(db: sqlite3.Connection) -> None:
    budget = write(db, "C:/x/budget_2024.xlsx")

    assert budget in name_index.candidates(db, "budgt")
    assert budget in name_index.candidates(db, "udge")


def test_writing_a_file_again_keeps_one_row(db: sqlite3.Connection) -> None:
    write(db, "C:/a/report.txt")
    write(db, "C:/a/report.txt")
    catalog.write_failure(db, facts("C:/a/report.txt"), "broken")

    assert (rows(db), rows(db, "names_tri")) == (1, 1)


def test_a_deleted_file_leaves_the_name_index(db: sqlite3.Connection) -> None:
    file_id = write(db, "C:/a/report.txt")

    catalog.delete_files(db, [file_id])

    assert name_index.candidates(db, "report") == []
    assert (rows(db), rows(db, "names_tri")) == (0, 0)


def test_a_name_only_file_is_in_the_name_index(db: sqlite3.Connection) -> None:
    written = catalog.write_name_only(db, facts("C:/photos/beach_trip.jpg"))

    assert written.status is FileStatus.NAME_ONLY
    assert name_index.candidates(db, "beach") == [written.file_id]


def test_a_version_4_index_is_upgraded_and_its_names_filled(tmp_path: Path) -> None:
    conn = sqlite3.connect(tmp_path / "index.db", autocommit=True)
    migrate(conn, MIGRATIONS[:4])
    conn.execute(
        "INSERT INTO files (path, ext, category, size, mtime_ns, status)"
        " VALUES ('C:/old/quarterly_report.pdf', 'pdf', 'document', 5, 1, 'failed')"
    )
    conn.close()

    upgraded = connect(tmp_path / "index.db")

    assert name_index.candidates(upgraded, "quarterly") == [1]
    assert get_meta(upgraded, name_index.ANALYZER_KEY) == name_index.ANALYZER
    catalog.write_name_only(upgraded, facts("C:/new/photo.jpg"))  # the new status is allowed
    assert catalog.status_counts(upgraded)[FileStatus.NAME_ONLY] == 1
    upgraded.close()


def test_an_index_made_with_another_analyzer_is_rebuilt(tmp_path: Path) -> None:
    conn = connect(tmp_path / "index.db")
    file_id = write(conn, "C:/a/rebuild_me.txt")
    set_meta(conn, name_index.ANALYZER_KEY, "older")
    conn.execute("DELETE FROM names_words")  # what an older analyzer wrote is gone
    conn.close()

    reopened = connect(tmp_path / "index.db")

    assert name_index.candidates(reopened, "rebuild") == [file_id]
    reopened.close()
