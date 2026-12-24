"""The index, search and stats commands, run in-process with the fake model (no torch, no download).

Each test runs in an empty temporary folder: no config.yaml, no DEEPSEARCH_ overrides, and the
per-user folder (DEEPSEARCH_HOME) is its data/ subfolder.
"""

import io
import os
import re
import sqlite3
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner, Result

from deepsearch.api.client import ServiceUnavailableError
from deepsearch.api.schemas import MAX_TOP, Mark, SearchResponse
from deepsearch.api.schemas import Result as ServiceResult
from deepsearch.cli import app as cli_app
from deepsearch.cli.app import EXIT_INTERRUPTED, app
from deepsearch.core.config import Settings
from deepsearch.ingest.pipeline import IndexingError
from deepsearch.models.embedder import Embedder
from deepsearch.models.fake import FakeEmbedder
from deepsearch.models.registry import ModelError
from deepsearch.search import trust
from deepsearch.store import catalog
from deepsearch.store.db import StoreError

runner = CliRunner()
_ANSI_ESCAPE = re.compile(r"\x1b\[[0-9;]*m")


def run(*args: str) -> Result:
    return runner.invoke(app, list(args))


def visible(text: str) -> str:
    """The text without color codes (CI forces colors on)."""
    return _ANSI_ESCAPE.sub("", text)


@pytest.fixture
def workdir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    for name in list(os.environ):
        if name.upper().startswith("DEEPSEARCH_"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("DEEPSEARCH_HOME", str(tmp_path / "data"))  # the index goes to data/ here
    return tmp_path


class FakeLoader:
    """Stands in for the real model loader: loads the fake model, and records each load.
    A test changes ``dims`` to load a different model."""

    def __init__(self) -> None:
        self.dims = 256
        self.loaded: list[int] = []

    def __call__(self, settings: Settings) -> Embedder:
        self.loaded.append(self.dims)
        return FakeEmbedder(self.dims)


@pytest.fixture
def loader(monkeypatch: pytest.MonkeyPatch) -> FakeLoader:
    fake = FakeLoader()
    monkeypatch.setattr(cli_app, "_load_embedder", fake)
    return fake


@pytest.fixture
def docs(workdir: Path) -> Path:
    """Two files in a folder with a Hebrew name. ``resolve()``: the index stores full paths."""
    root = workdir / "מסמכים"
    (root / "home").mkdir(parents=True)
    (root / "home" / "tomato_soup.md").write_text(
        "# Tomato soup\n\nSimmer tomatoes with basil and garlic.", encoding="utf-8"
    )
    (root / "notes.txt").write_text("The budget review moved to Thursday.", encoding="utf-8")
    return root.resolve()


# --- index ---------------------------------------------------------------------------------------


def test_index_then_search_finds_the_file(docs: Path, loader: FakeLoader) -> None:
    indexed = run("index", str(docs))

    assert indexed.exit_code == 0, indexed.output
    report = visible(indexed.stdout)
    assert "2 files found." in report
    assert "2  embedded (2 chunks)" in report

    found = run("search", "tomato basil garlic")

    assert found.exit_code == 0, found.output
    lines = visible(found.stdout).splitlines()
    assert re.match(r" 1\. tomato_soup\.md  lines? 1", lines[0]), lines[0]
    assert lines[1].strip() == str(docs / "home" / "tomato_soup.md")
    assert "Simmer tomatoes with basil and garlic." in lines[2]
    assert any(line.startswith(" 2. notes.txt") for line in lines)


def test_a_second_run_says_the_files_are_unchanged(docs: Path, loader: FakeLoader) -> None:
    run("index", str(docs))

    again = run("index", str(docs))

    assert again.exit_code == 0, again.output
    assert "2  unchanged" in visible(again.stdout)
    assert "embedded" not in again.stdout  # zero counts aren't shown


def test_index_profile_shows_the_time_per_stage(docs: Path, loader: FakeLoader) -> None:
    plain_run = run("index", str(docs))
    profiled = run("index", str(docs), "--profile")

    assert "Time per stage" not in plain_run.stdout
    assert profiled.exit_code == 0
    for stage in ("scan", "hash", "extract", "chunk", "embed", "db_write", "vector_save"):
        assert stage in profiled.stdout
    assert "chunks/s" in profiled.stdout


def test_index_without_folders_uses_the_folders_in_the_config(
    docs: Path, workdir: Path, loader: FakeLoader
) -> None:
    (workdir / "config.yaml").write_text(
        f"index:\n  roots:\n    - '{docs.as_posix()}'\n", encoding="utf-8"
    )

    result = run("index")

    assert result.exit_code == 0, result.output
    assert "2 files found." in result.stdout


def test_index_without_any_folder_says_how_to_name_one(workdir: Path, loader: FakeLoader) -> None:
    result = run("index")

    assert result.exit_code == 1
    assert "Error: No folders to index." in result.stderr
    assert "index.roots in config.yaml" in result.stderr
    assert loader.loaded == []  # stopped before loading the model


def test_index_reports_skipped_and_failed_files(docs: Path, loader: FakeLoader) -> None:
    (docs / ".hidden.txt").write_text("secret", encoding="utf-8")
    (docs / "broken.docx").write_bytes(b"this is not a docx file")

    result = run("index", str(docs))

    assert result.exit_code == 0, result.output
    report = visible(result.stdout)
    assert "3 files found." in report
    assert "1  couldn't be read (see `deepsearch stats`)" in report
    assert "Skipped: 1 hidden." in report


def test_an_unreachable_folder_is_a_warning_unless_it_is_the_only_one(
    docs: Path, workdir: Path, loader: FakeLoader
) -> None:
    unplugged = workdir / "unplugged-drive"

    partly = run("index", str(docs), str(unplugged))

    assert partly.exit_code == 0, partly.output
    assert f"Couldn't reach {unplugged.resolve()}" in partly.stdout

    only = run("index", str(unplugged))

    assert only.exit_code == 1
    assert "its files were left in the index as they were" in only.stdout


def test_ctrl_c_while_indexing_says_the_work_so_far_is_saved(
    docs: Path, loader: FakeLoader, monkeypatch: pytest.MonkeyPatch
) -> None:
    def interrupted(*args: object, **kwargs: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(cli_app, "index_folders", interrupted)

    result = run("index", str(docs))

    assert result.exit_code == EXIT_INTERRUPTED
    assert "Stopped. The files done so far are saved" in result.stderr


def test_an_indexing_error_stops_with_its_message(
    docs: Path, loader: FakeLoader, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise IndexingError("chunking.max_tokens is 600, but the model reads at most 510")

    monkeypatch.setattr(cli_app, "index_folders", refuse)

    result = run("index", str(docs))

    assert result.exit_code == 1
    assert "Error: chunking.max_tokens is 600" in result.stderr


def test_a_model_that_is_not_downloaded_stops_before_the_database_is_made(
    docs: Path, workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def missing(settings: Settings) -> Embedder:
        raise ModelError("intfloat/multilingual-e5-small (version 614241f) is not downloaded.")

    monkeypatch.setattr(cli_app, "_load_embedder", missing)

    result = run("index", str(docs))

    assert result.exit_code == 1
    assert "Error: intfloat/multilingual-e5-small (version 614241f) is not downloaded." in (
        result.stderr
    )
    assert not (workdir / "data").exists()


def test_a_database_that_cannot_be_opened_is_an_error(
    docs: Path, loader: FakeLoader, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(path: Path, **options: object) -> sqlite3.Connection:
        raise StoreError("the index database is newer than this program")

    monkeypatch.setattr(cli_app, "connect", broken)

    result = run("index", str(docs))

    assert result.exit_code == 1
    assert "Error: Can't open the database at" in result.stderr
    assert "newer than this program" in result.stderr


# --- search --------------------------------------------------------------------------------------


def test_search_before_indexing_says_to_index_first(workdir: Path, loader: FakeLoader) -> None:
    result = run("search", "anything")

    assert result.exit_code == 1
    assert "Error: Nothing is indexed yet" in result.stderr
    assert "Run `deepsearch index <folder>` first." in result.stderr
    assert loader.loaded == []  # stopped before loading the model
    assert not (workdir / "data").exists()  # and didn't make an empty database


def test_search_top_limits_the_number_of_files(docs: Path, loader: FakeLoader) -> None:
    run("index", str(docs))

    result = run("search", "tomato basil garlic", "--top", "1")

    assert result.exit_code == 0, result.output
    assert " 1. tomato_soup.md" in visible(result.stdout)
    assert " 2. " not in result.stdout


def test_search_with_another_model_says_to_index_again(docs: Path, loader: FakeLoader) -> None:
    run("index", str(docs))
    loader.dims = 128

    result = run("search", "tomato")

    assert result.exit_code == 1
    assert "vectors of size 256" in result.stderr
    assert "Run `deepsearch index` to embed the files again." in result.stderr


def test_a_blank_query_finds_nothing(docs: Path, loader: FakeLoader) -> None:
    run("index", str(docs))

    result = run("search", "   ")

    assert result.exit_code == 0, result.output
    assert result.stdout == "No results.\n"


# --- stats ---------------------------------------------------------------------------------------


def test_stats_before_indexing_makes_no_database(workdir: Path) -> None:
    result = run("stats")

    assert result.exit_code == 0, result.output
    assert "Nothing is indexed yet (no database at" in result.stdout
    assert not (workdir / "data").exists()


def test_stats_after_indexing(docs: Path, workdir: Path, loader: FakeLoader) -> None:
    (docs / "broken.docx").write_bytes(b"this is not a docx file")
    run("index", str(docs))

    result = run("stats")

    assert result.exit_code == 0, result.output
    lines = visible(result.stdout).splitlines()
    data = (workdir / "data").resolve()
    assert lines[0].startswith(f"Database      {data / 'deepsearch.db'}  (")
    assert lines[1].startswith(f"Vector index  {data / 'vectors.usearch'}  (")
    assert lines[2] == (
        "Model         fake-embedder (version 0000000, vectors of size 256, "
        "run by ONNX Runtime (onnx/model_int8.onnx))"
    )
    assert lines[3] == "Files         2 indexed · 0 waiting · 0 with no text · 1 failed"
    assert lines[4] == "Chunks        2"
    assert re.fullmatch(r"Indexed files \d+ bytes on disk", lines[5]), lines[5]
    assert re.fullmatch(r"Last indexed  \d{4}-\d\d-\d\d \d\d:\d\d UTC", lines[6]), lines[6]
    assert lines[7] == "Failed files:"
    assert lines[8].startswith(f"  {docs / 'broken.docx'}  ")
    assert loader.loaded == [256]  # only the index command loaded the model


def test_stats_says_when_the_vector_index_file_is_missing(
    docs: Path, workdir: Path, loader: FakeLoader
) -> None:
    run("index", str(docs))
    (workdir / "data" / "vectors.usearch").unlink()

    result = run("stats")

    assert "vectors.usearch  (missing)" in result.stdout


def test_stats_reports_a_database_error(
    docs: Path, loader: FakeLoader, monkeypatch: pytest.MonkeyPatch
) -> None:
    run("index", str(docs))

    def locked(conn: sqlite3.Connection, *, failed_limit: int = 10) -> None:
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(catalog, "summary", locked)

    result = run("stats")

    assert result.exit_code == 1
    assert "Error: database is locked" in result.stderr


def test_an_invalid_config_file_is_an_error(workdir: Path) -> None:
    (workdir / "config.yaml").write_text("chunking:\n  max_tokens: 0\n", encoding="utf-8")

    result = run("stats")

    assert result.exit_code == 1
    assert "Error: Invalid configuration" in result.stderr


# --- output encoding -----------------------------------------------------------------------------


def test_output_is_switched_to_utf8_when_the_code_page_cannot_encode_a_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A pipe on the owner's Windows uses cp1255, which has no "é": printing "café" would crash."""
    streams = [io.TextIOWrapper(io.BytesIO(), encoding="cp1255") for _ in range(2)]
    monkeypatch.setattr(sys, "stdout", streams[0])
    monkeypatch.setattr(sys, "stderr", streams[1])

    cli_app._utf8_output()  # pyright: ignore[reportPrivateUsage]

    for stream in streams:
        stream.write("café.docx")
        stream.flush()
        assert stream.encoding == "utf-8"
        assert stream.buffer.getvalue() == "café.docx".encode()  # type: ignore[attr-defined]


def test_compact_before_indexing_says_to_index_first(workdir: Path) -> None:
    result = run("compact")

    assert result.exit_code == 1
    assert "Nothing is indexed yet" in result.stderr
    assert not (workdir / "data").exists()


def test_compact_after_indexing_reports_the_sizes_and_search_still_works(
    docs: Path, loader: FakeLoader
) -> None:
    run("index", str(docs))

    result = run("compact")

    assert result.exit_code == 0, result.output
    assert re.fullmatch(
        r"Compacted: .+ -> .+ \(.+ given back\)\.", visible(result.stdout).strip()
    ), result.stdout
    assert run("search", "invoice").exit_code == 0


# --- search modes (Phase 3) ----------------------------------------------------------------------


def test_lexical_search_finds_by_words_without_loading_the_model(
    docs: Path, loader: FakeLoader
) -> None:
    run("index", str(docs))
    loader.loaded.clear()

    result = run("search", "budget Thursday", "--mode", "lexical")

    assert result.exit_code == 0, result.output
    assert visible(result.stdout).splitlines()[0].startswith(" 1. notes.txt  line 1")
    assert "tomato_soup" not in result.stdout  # no shared word: keyword search can't find it
    assert loader.loaded == []


def test_hybrid_search_combines_both_lists(docs: Path, loader: FakeLoader) -> None:
    run("index", str(docs))

    result = run("search", "budget Thursday", "--mode", "hybrid")

    assert result.exit_code == 0, result.output
    shown = visible(result.stdout)
    assert "notes.txt" in shown and "tomato_soup.md" in shown  # meaning search finds every file
    assert shown.index("notes.txt") < shown.index("tomato_soup.md")  # found by both: first


def test_the_search_mode_comes_from_the_config(
    docs: Path, workdir: Path, loader: FakeLoader
) -> None:
    run("index", str(docs))
    (workdir / "config.yaml").write_text("search:\n  mode: lexical\n", encoding="utf-8")
    loader.loaded.clear()

    result = run("search", "basil")

    assert result.exit_code == 0, result.output
    assert "tomato_soup.md" in result.stdout
    assert loader.loaded == []


# --- an index from before v0.4.0 (ADR-020) ------------------------------------------------------


@pytest.fixture
def old_index(
    docs: Path, workdir: Path, loader: FakeLoader, monkeypatch: pytest.MonkeyPatch
) -> Path:
    """An index built in data/ here (where it was before v0.4.0); the per-user folder is new/."""
    run("index", str(docs))  # DEEPSEARCH_HOME is data/ here, as before v0.4.0
    monkeypatch.setenv("DEEPSEARCH_HOME", str(workdir / "new"))
    return workdir / "new"


def test_an_old_index_is_reported_and_never_moved_by_itself(old_index: Path, workdir: Path) -> None:
    result = run("stats")

    assert "an index from before v0.4.0 is in" in " ".join(visible(result.stderr).split())
    assert "deepsearch move-index" in result.stderr
    assert (workdir / "data" / "deepsearch.db").exists()
    assert not old_index.exists()


def test_move_index_moves_it_and_search_finds_it_there(old_index: Path, workdir: Path) -> None:
    result = run("move-index")

    assert result.exit_code == 0, result.output
    assert "Moved the index" in result.stdout
    assert (old_index / "deepsearch.db").exists() and (old_index / "vectors.usearch").exists()
    assert not (workdir / "data" / "deepsearch.db").exists()
    found = run("search", "tomato soup", "--mode", "lexical")
    assert "tomato_soup.md" in found.stdout
    assert "before v0.4.0" not in found.stderr  # nothing left to report


def test_move_index_never_overwrites_an_index(old_index: Path, workdir: Path) -> None:
    old_index.mkdir()
    (old_index / "deepsearch.db").write_bytes(b"another index")

    result = run("move-index")

    assert result.exit_code == 1
    assert "already an index" in result.stderr
    assert (workdir / "data" / "deepsearch.db").exists()
    assert (old_index / "deepsearch.db").read_bytes() == b"another index"


def test_move_index_says_when_there_is_nothing_to_move(workdir: Path) -> None:
    result = run("move-index")

    assert result.exit_code == 1
    assert "No index from before v0.4.0" in result.stderr


# --- search through a running service (Phase 4) ---------------------------------------------------


class FakeServiceClient:
    """Stands in for a running `deepsearch serve`; records the searches it answers."""

    def __init__(self, *, fail: bool = False, no_answer: bool = False) -> None:
        self.fail = fail
        self.no_answer = no_answer
        self.searches: list[tuple[str, int, str | None]] = []

    def answer(
        self, query: str, *, top: int = 10, mode: str | None = None, filters: bool = True
    ) -> SearchResponse:
        self.searches.append((query, top, mode))
        if self.fail:
            raise ServiceUnavailableError("connection reset")
        return SearchResponse(results=self._results(), took_ms=1.0, no_answer=self.no_answer)

    def _results(self) -> list[ServiceResult]:
        return [
            ServiceResult(
                file_id=1,
                path="C:/docs/tomato_soup.md",
                name="tomato_soup.md",
                folder="C:/docs",
                extension="md",
                place="lines 1-3",
                chunk_id=7,
                snippet="Simmer tomatoes with basil.",
                marks=[Mark(start=8, end=16)],
                matched_by=["meaning", "words"],
                also_at=[],
                score=0.91,
            )
        ]


def with_service(monkeypatch: pytest.MonkeyPatch, client: FakeServiceClient | None) -> None:
    monkeypatch.setattr(cli_app, "find_service", lambda db_path: client)


def test_search_asks_the_running_service_and_loads_no_model(
    docs: Path, loader: FakeLoader, monkeypatch: pytest.MonkeyPatch
) -> None:
    run("index", str(docs))
    service = FakeServiceClient()
    with_service(monkeypatch, service)

    result = run("search", "tomatoes", "--top", "5", "--mode", "hybrid")

    assert result.exit_code == 0, result.output
    assert "tomato_soup.md  lines 1-3  0.91  meaning + words" in visible(result.stdout)
    assert "Simmer tomatoes with basil." in result.stdout
    assert service.searches == [("tomatoes", 5, "hybrid")]
    assert loader.loaded == [256]  # only the index command loaded the model


def test_the_service_saying_no_answer_is_shown_before_the_closest_matches(
    docs: Path, loader: FakeLoader, monkeypatch: pytest.MonkeyPatch
) -> None:
    run("index", str(docs))
    with_service(monkeypatch, FakeServiceClient(no_answer=True))

    shown = visible(run("search", "tomato lasagna").stdout)

    assert shown.index("No results found") < shown.index("tomato_soup.md")


def test_search_here_says_no_results_found_when_nothing_answers(
    docs: Path, loader: FakeLoader, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ADR-024. The fake model's cosines are noise, so its cut-off here (2.0) makes every match
    weak: what decides is whether a word of the query is in no file."""
    run("index", str(docs))
    monkeypatch.setitem(trust.CUTOFFS, ("fake-embedder", 256), 2.0)

    lasagna = visible(run("search", "tomato lasagna", "--mode", "hybrid").stdout)
    soup = visible(run("search", "tomato soup", "--mode", "hybrid").stdout)

    assert lasagna.index("No results found") < lasagna.index("tomato_soup.md")  # still listed
    assert "No results found" not in soup


def test_search_here_says_which_filters_it_read(docs: Path, loader: FakeLoader) -> None:
    run("index", str(docs))

    shown = visible(run("search", "markdown about tomato soup").stdout)
    plain = visible(run("search", "markdown about tomato soup", "--no-filters").stdout)

    assert "Type: MD" in shown
    assert shown.index("Type: MD") < shown.index("tomato_soup.md")
    assert "Type: MD" not in plain
    assert "tomato_soup.md" in plain


def test_search_falls_back_to_searching_here_when_the_service_fails(
    docs: Path, loader: FakeLoader, monkeypatch: pytest.MonkeyPatch
) -> None:
    run("index", str(docs))
    with_service(monkeypatch, FakeServiceClient(fail=True))

    result = run("search", "tomato soup")

    assert result.exit_code == 0, result.output
    assert "tomato_soup.md" in result.stdout
    assert loader.loaded == [256, 256]  # the search loaded the model itself


@pytest.mark.parametrize("args", [["--no-service"], ["--top", str(MAX_TOP + 1)]])
def test_search_skips_the_service_when_asked_or_when_it_cant_answer(
    docs: Path, loader: FakeLoader, monkeypatch: pytest.MonkeyPatch, args: list[str]
) -> None:
    run("index", str(docs))
    service = FakeServiceClient()
    with_service(monkeypatch, service)

    result = run("search", "tomato soup", *args)

    assert result.exit_code == 0, result.output
    assert service.searches == []
    assert loader.loaded == [256, 256]
