"""The indexing run lock (store/run_lock.py): one run per index at a time."""

from pathlib import Path

import pytest

from deepsearch.store.run_lock import RunLockedError, lock_path, run_lock


def test_the_lock_file_is_next_to_the_database(tmp_path: Path) -> None:
    db = tmp_path / "data" / "index.db"

    assert lock_path(db).parent == db.parent
    assert lock_path(db).name.startswith("index.db")
    assert lock_path(db) != db


def test_a_second_run_on_the_same_index_is_refused(tmp_path: Path) -> None:
    db = tmp_path / "index.db"

    with run_lock(db), pytest.raises(RunLockedError, match="Another indexing run"), run_lock(db):
        pytest.fail("the second lock must not be taken")


def test_the_lock_can_be_taken_again_after_it_is_released(tmp_path: Path) -> None:
    db = tmp_path / "index.db"
    with run_lock(db):
        pass

    with run_lock(db):
        assert lock_path(db).exists()


def test_the_lock_is_released_when_the_block_raises(tmp_path: Path) -> None:
    db = tmp_path / "index.db"
    with pytest.raises(ValueError, match="boom"), run_lock(db):
        raise ValueError("boom")

    with run_lock(db):
        pass


def test_a_refused_run_does_not_free_the_first_ones_lock(tmp_path: Path) -> None:
    db = tmp_path / "index.db"

    with run_lock(db):
        with pytest.raises(RunLockedError), run_lock(db):
            pass
        with pytest.raises(RunLockedError), run_lock(db):
            pass


def test_different_indexes_do_not_block_each_other(tmp_path: Path) -> None:
    first, second = tmp_path / "a" / "index.db", tmp_path / "ב" / "index.db"

    with run_lock(first), run_lock(second):
        assert lock_path(first).exists()
        assert lock_path(second).exists()


def test_the_folder_of_the_database_is_created(tmp_path: Path) -> None:
    db = tmp_path / "not" / "there" / "index.db"

    with run_lock(db):
        assert db.parent.is_dir()
