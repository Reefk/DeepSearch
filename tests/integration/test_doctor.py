"""``deepsearch doctor`` on a real small index (fake model), healthy and broken in each way it
checks for. Every test has its own per-user folder (``tests/conftest.py``), where the index goes."""

from pathlib import Path

import pytest
from typer.testing import CliRunner

from deepsearch.cli import doctor
from deepsearch.cli.app import app
from deepsearch.cli.doctor import Check, Status
from deepsearch.core import crash_log, paths
from deepsearch.core.config import Settings, load_settings
from deepsearch.ingest.pipeline import index_folders
from deepsearch.models.fake import FakeEmbedder
from deepsearch.store.db import connect
from deepsearch.store.run_lock import run_lock


def downloaded(settings: Settings) -> str | None:
    return None  # the model's files are there


def by_name(checks: list[Check]) -> dict[str, Check]:
    return {check.name: check for check in checks}


@pytest.fixture
def home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    monkeypatch.chdir(tmp_path)  # no ./config.yaml from the project folder
    return paths.app_dir()


@pytest.fixture
def indexed(home: Path, tmp_path: Path) -> Path:
    """An index of two small files; returns the database's path."""
    docs = tmp_path / "מסמכים"  # a Hebrew folder name
    docs.mkdir()
    (docs / "soup.md").write_text("# Tomato soup\n\nSimmer with basil.", encoding="utf-8")
    (docs / "budget.txt").write_text("The budget review moved to Thursday.", encoding="utf-8")
    settings = load_settings()
    conn = connect(settings.storage.db_path)
    try:
        index_folders([docs], conn=conn, embedder=FakeEmbedder(64), settings=settings)
    finally:
        conn.close()
    return settings.storage.db_path


@pytest.fixture
def fixed_sqlite(monkeypatch: pytest.MonkeyPatch) -> None:
    """An SQLite without the WAL-reset bug, whatever this computer's Python comes with
    (python.org's has it). The version check itself is tested in ``test_doctor_sqlite.py``."""
    check = doctor.sqlite_version("3.55.0")
    monkeypatch.setattr(doctor, "sqlite_version", lambda: check)


@pytest.mark.usefixtures("fixed_sqlite")
def test_a_healthy_index_passes_every_check(indexed: Path) -> None:
    checks = doctor.run_checks(model_check=downloaded)

    assert [check.status for check in checks] == [Status.OK] * 8, checks
    assert "one for each indexed chunk" in by_name(checks)["Index parts agree"].detail


def test_before_indexing_the_index_checks_are_skipped_not_failed(home: Path) -> None:
    checks = by_name(doctor.run_checks(model_check=downloaded))

    assert checks["Settings"].detail == "read from the defaults (no config.yaml)"
    assert checks["Database"].status is Status.SKIPPED
    assert "Add folders" in checks["Database"].fix
    assert checks["Index parts agree"].status is Status.SKIPPED
    assert not (home / paths.DB_NAME).exists()  # doctor made no database


def test_a_missing_vector_index_is_a_problem(indexed: Path) -> None:
    load_settings().storage.vectors_path.unlink()

    check = by_name(doctor.run_checks(model_check=downloaded))["Index parts agree"]

    assert check.status is Status.PROBLEM
    assert "missing" in check.detail and "deepsearch index" in check.fix


def test_vectors_of_deleted_chunks_are_a_warning_and_left_alone(indexed: Path) -> None:
    conn = connect(indexed)
    try:
        conn.execute("DELETE FROM files")
        conn.execute("DELETE FROM chunks")
    finally:
        conn.close()
    vectors = load_settings().storage.vectors_path
    before = vectors.read_bytes()

    check = by_name(doctor.run_checks(model_check=downloaded))["Index parts agree"]

    assert check.status is Status.WARNING
    assert "vectors of deleted chunks" in check.detail
    assert vectors.read_bytes() == before  # reported, not repaired


def test_a_damaged_database_is_a_problem(indexed: Path) -> None:
    for suffix in ("-wal", "-shm"):
        indexed.with_name(indexed.name + suffix).unlink(missing_ok=True)
    indexed.write_bytes(b"not a database at all" * 100)

    check = by_name(doctor.run_checks(model_check=downloaded))["Database"]

    assert check.status is Status.PROBLEM
    assert "purge" in check.fix


def test_during_an_indexing_run_the_comparison_waits(indexed: Path) -> None:
    with run_lock(indexed):
        check = by_name(doctor.run_checks(model_check=downloaded))["Index parts agree"]

    assert check.status is Status.SKIPPED
    assert "in progress" in check.detail


def test_a_broken_config_is_a_problem_and_the_rest_waits(home: Path) -> None:
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.yaml").write_text("search:\n  mode: telepathy\n", encoding="utf-8")

    checks = by_name(doctor.run_checks(model_check=downloaded))

    assert checks["Settings"].status is Status.PROBLEM
    assert checks["Model"].status is Status.SKIPPED
    assert checks["Full-text search (SQLite FTS5)"].status is Status.OK  # needs no settings


@pytest.mark.parametrize(
    ("mode", "status"), [("hybrid", Status.PROBLEM), ("lexical", Status.WARNING)]
)
def test_a_missing_model_matters_when_search_needs_it(
    home: Path, monkeypatch: pytest.MonkeyPatch, mode: str, status: Status
) -> None:
    monkeypatch.setenv("DEEPSEARCH_SEARCH__MODE", mode)

    checks = by_name(doctor.run_checks(model_check=lambda settings: "It is not downloaded."))

    assert checks["Model"].status is status
    assert "models download" in checks["Model"].fix


def test_recorded_errors_are_a_warning_with_the_file(home: Path) -> None:
    home.mkdir(parents=True, exist_ok=True)
    (home / crash_log.CRASH_LOG_NAME).write_text("an entry\n", encoding="utf-8")

    check = by_name(doctor.run_checks(model_check=downloaded))["Crash log"]

    assert check.status is Status.WARNING
    assert str(home / crash_log.CRASH_LOG_NAME) in check.detail


def test_little_free_space_is_a_warning(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(doctor, "MIN_FREE_BYTES", 10**18)

    checks = by_name(doctor.run_checks(model_check=downloaded))

    assert checks["Disk space"].status is Status.WARNING


# --- the command ----------------------------------------------------------------------------------

runner = CliRunner()


def test_the_command_lists_the_checks_and_fails_on_a_problem(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(doctor, "model_problem", lambda settings: "It is not downloaded.")

    result = runner.invoke(app, ["doctor"])

    assert result.exit_code == 1
    assert "problem  Model: It is not downloaded." in result.output
    assert "1 problem(s) to fix." in result.output


@pytest.mark.usefixtures("fixed_sqlite")
def test_the_command_passes_when_everything_works(
    indexed: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(doctor, "model_problem", downloaded)

    result = runner.invoke(app, ["doctor"])

    assert result.exit_code == 0, result.output
    assert "Everything works." in result.output
