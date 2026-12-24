"""The indexing pipeline (ingest/pipeline.py): FakeEmbedder, a real vector index, real files.

The folder layout below is scanned in this order (by name, depth first): notes.txt,
home/tomato_soup.md, study/long_notes.txt, work/invoice_INV-7.txt.
"""

import dataclasses
import itertools
import os
import shutil
import sqlite3
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import closing
from pathlib import Path
from typing import Any, Literal

import numpy as np
import pytest
from hypothesis import given
from hypothesis import settings as hypothesis_settings
from hypothesis import strategies as st
from PIL import Image
from usearch_check import require_usearch

from deepsearch.core.config import (
    ChunkingSettings,
    IndexSettings,
    ModelSettings,
    Settings,
    StorageSettings,
    VectorIndexSettings,
)
from deepsearch.ingest import pipeline, scanner
from deepsearch.ingest.extract import Locator, Segment, extract
from deepsearch.ingest.pipeline import IndexingError, IndexingStopped, IndexReport, index_folders
from deepsearch.ingest.scanner import FoundFile, SkipReason
from deepsearch.models.embedder import Passage, Vectors
from deepsearch.models.fake import FakeEmbedder
from deepsearch.models.registry import ModelSpec
from deepsearch.search.by_name import NameSearch
from deepsearch.search.lexical import LexicalSearch
from deepsearch.store import catalog, chunk_text, delta, jobs, vectors
from deepsearch.store.db import connect, get_meta
from deepsearch.store.exact import ExactIndex
from deepsearch.store.jobs import RETRY_WAITS, NewJob, Priority
from deepsearch.store.run_lock import run_lock
from deepsearch.store.vectors import VectorIndex
from deepsearch.text.chunker import Chunk, chunk_segments
from deepsearch.text.names import name_and_folder

DIMS = 256
"""Vector size of the fake model: large enough that unrelated words rarely share a slot."""
LONG_NOTES = "\n\n".join(
    f"Paragraph {n} of the study notes covers topic number {n}: definitions, examples, a short "
    f"summary and three review questions about subject {n} for the exam."
    for n in range(1, 7)
)
FILES = {
    "notes.txt": "Meeting notes: the budget review moved to Thursday afternoon.",
    "home/tomato_soup.md": "# Tomato soup\n\nSimmer tomatoes with basil and garlic for 20 minutes.",
    "study/long_notes.txt": LONG_NOTES,
    "work/invoice_INV-7.txt": "Invoice INV-7: six office chairs, delivered on Monday, 900 euros.",
}


class RecordingEmbedder:
    """A FakeEmbedder that remembers every call, and can fail when it meets a given text."""

    def __init__(
        self,
        dims: int = DIMS,
        max_tokens: int = 512,
        *,
        revision: str | None = None,
        fail_on: str | None = None,
        error: BaseException | None = None,
    ) -> None:
        self._fake = FakeEmbedder(dims, max_tokens)
        spec = self._fake.spec
        self._spec = spec if revision is None else dataclasses.replace(spec, revision=revision)
        self.calls: list[list[Passage]] = []
        self._fail_on = fail_on
        self._error = error if error is not None else RuntimeError("the model broke")

    @property
    def spec(self) -> ModelSpec:
        return self._spec

    @property
    def dims(self) -> int:
        return self._fake.dims

    def count_tokens(self, text: str) -> int:
        return self._fake.count_tokens(text)

    def embed_queries(self, queries: Sequence[str]) -> Vectors:
        return self._fake.embed_queries(queries)

    def embed_documents(self, passages: Sequence[Passage]) -> Vectors:
        if self._fail_on is not None and any(self._fail_on in p.text for p in passages):
            raise self._error
        self.calls.append(list(passages))
        return self._fake.embed_documents(passages)

    def call_for(self, text: str) -> list[Passage]:
        """The passages of the file whose first chunk contains ``text``."""
        return next(call for call in self.calls if text in call[0].text)


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture
def root(tmp_path: Path) -> Path:
    folder = tmp_path / "מסמכים"  # Hebrew folder name: paths must not assume English
    for name, text in FILES.items():
        write(folder / name, text)
    write(folder / ".hidden.txt", "never indexed")
    return folder


@pytest.fixture(params=["exact", "hnsw"])
def kind(request: pytest.FixtureRequest) -> Literal["exact", "hnsw"]:
    """Every test here runs on both kinds of vector index (HNSW is skipped where usearch is
    blocked, see usearch_check)."""
    if request.param == "hnsw":
        require_usearch()
    return request.param


@pytest.fixture
def settings(tmp_path: Path, kind: Literal["exact", "hnsw"]) -> Settings:
    data = tmp_path / "נתונים"
    return Settings(
        storage=StorageSettings(db_path=data / "index.db", vectors_path=data / "vectors.usearch"),
        chunking=ChunkingSettings(max_tokens=64, overlap_tokens=8),
        vector_index=VectorIndexSettings(kind=kind),
    )


@pytest.fixture
def conn(settings: Settings) -> Iterator[sqlite3.Connection]:
    connection = connect(settings.storage.db_path)
    yield connection
    connection.close()  # Windows can't delete the temp folder while the file is open


def run(
    roots: Path | list[Path],
    conn: sqlite3.Connection,
    settings: Settings,
    embedder: RecordingEmbedder | None = None,
    *,
    clock: Callable[[], float] | None = None,
    on_file: Callable[[FoundFile, IndexReport], None] | None = None,
    timer: Callable[[], float] | None = None,
    wall_clock: Callable[[], float] | None = None,
    on_embedded: Callable[[Path, IndexReport], None] | None = None,
    only_queued: bool = False,
    first_folders: Sequence[Path] = (),
) -> IndexReport:
    return index_folders(
        roots if isinstance(roots, list) else [roots],
        conn=conn,
        embedder=embedder if embedder is not None else RecordingEmbedder(),
        settings=settings,
        clock=clock if clock is not None else FakeClock(),
        on_file=on_file,
        timer=timer if timer is not None else time.perf_counter,
        wall_clock=wall_clock if wall_clock is not None else time.time,
        on_embedded=on_embedded,
        only_queued=only_queued,
        first_folders=first_folders,  # not the real Documents of the PC the tests run on
    )


def statuses(conn: sqlite3.Connection, root: Path) -> dict[str, str]:
    """``{path inside root: status}`` for the files under ``root``."""
    rows = conn.execute("SELECT path, status FROM files").fetchall()
    return {
        Path(path).relative_to(root).as_posix(): status
        for path, status in rows
        if Path(path).is_relative_to(root)
    }


def chunk_ids_of(conn: sqlite3.Connection, path: Path) -> list[int]:
    rows = conn.execute(
        "SELECT chunks.id FROM chunks JOIN files ON files.content_id = chunks.content_id"
        " WHERE files.path = ? ORDER BY chunks.ordinal",
        (str(path),),
    )
    return [row[0] for row in rows]


def saved_index(settings: Settings, dims: int = DIMS) -> VectorIndex:
    """What is saved on the disk: the index file with its changes file replayed."""
    return delta.open_index(settings.storage.vectors_path, dims=dims)[0]


def assert_in_step(conn: sqlite3.Connection, settings: Settings, dims: int = DIMS) -> None:
    """The saved index holds exactly the database's chunks, and no file is left unfinished."""
    pending = conn.execute("SELECT COUNT(*) FROM files WHERE status = 'pending'").fetchone()[0]
    assert pending == 0
    assert sorted(saved_index(settings, dims).chunk_ids()) == catalog.chunk_ids(conn).tolist()


def assert_consistent(conn: sqlite3.Connection, settings: Settings) -> None:
    """After a stopped run: no vector without its chunk, and every indexed file has all its
    vectors. Files read but not embedded yet stay ``pending`` (ADR-023)."""
    saved = set(saved_index(settings).chunk_ids())
    assert saved <= set(catalog.chunk_ids(conn).tolist())
    indexed_ids, _ = catalog.indexed_chunks(conn)
    assert set(indexed_ids.tolist()) <= saved


def best_file(conn: sqlite3.Connection, settings: Settings, query: str) -> str:
    """The name of the file whose chunk is closest to ``query`` in the saved index."""
    vector = FakeEmbedder(DIMS).embed_queries([query])[0]
    best = saved_index(settings).search(vector, 1)[0]
    row = conn.execute(
        "SELECT files.path FROM chunks JOIN files ON files.content_id = chunks.content_id"
        " WHERE chunks.id = ? ORDER BY files.path",
        (best.chunk_id,),
    ).fetchone()
    return Path(row[0]).name


def test_the_first_run_indexes_every_file(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    report = run(root, conn, settings)

    assert (report.found, report.embedded, report.failed, report.saves) == (4, 4, 0, 1)
    assert report.chunks == conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0] > 4
    assert report.skipped[SkipReason.HIDDEN] == 1
    assert statuses(conn, root) == dict.fromkeys(FILES, "indexed")
    assert_in_step(conn, settings)
    assert best_file(conn, settings, "tomato basil garlic") == "tomato_soup.md"
    assert get_meta(conn, "embed_model") == "fake-embedder"
    assert get_meta(conn, "embed_dims") == str(DIMS)
    assert get_meta(conn, "chunk_max_tokens") == "64"


def test_a_run_with_nothing_changed_embeds_nothing_and_writes_nothing(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    run(root, conn, settings)
    written_at = settings.storage.vectors_path.stat().st_mtime_ns
    embedder = RecordingEmbedder()

    report = run(root, conn, settings, embedder)

    assert (report.found, report.unchanged, report.embedded, report.saves) == (4, 4, 0, 0)
    assert embedder.calls == []
    assert settings.storage.vectors_path.stat().st_mtime_ns == written_at  # the dirty flag


def test_a_touched_file_is_not_embedded_again(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    run(root, conn, settings)
    path = root / "notes.txt"
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))
    embedder = RecordingEmbedder()

    report = run(root, conn, settings, embedder)

    assert (report.touched, report.embedded, report.saves) == (1, 0, 0)
    assert embedder.calls == []
    assert catalog.file_records(conn)[str(path)].mtime_ns == stat.st_mtime_ns + 5_000_000_000
    assert run(root, conn, settings).unchanged == 4  # the new time was remembered


def test_a_changed_file_is_embedded_again_and_its_old_vectors_go(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    run(root, conn, settings)
    path = root / "home" / "tomato_soup.md"
    old_ids = chunk_ids_of(conn, path)
    write(path, "# Lentil stew\n\nCook red lentils with cumin, onion and carrots until soft.")

    report = run(root, conn, settings)

    assert (report.embedded, report.unchanged, report.saves) == (1, 3, 1)
    new_ids = chunk_ids_of(conn, path)
    assert set(new_ids).isdisjoint(old_ids)
    index = saved_index(settings)
    assert all(chunk_id in index for chunk_id in new_ids)
    assert not any(chunk_id in index for chunk_id in old_ids)
    assert best_file(conn, settings, "cook red lentils with cumin onion") == "tomato_soup.md"
    assert_in_step(conn, settings)


def test_a_new_file_is_the_only_one_embedded(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    run(root, conn, settings)
    write(root / "work" / "contract.txt", "Rental contract for the office, signed in March.")
    embedder = RecordingEmbedder()

    report = run(root, conn, settings, embedder)

    assert (report.found, report.embedded, report.unchanged) == (5, 1, 4)
    assert len(embedder.calls) == 1
    assert statuses(conn, root)["work/contract.txt"] == "indexed"
    assert_in_step(conn, settings)


def test_a_deleted_file_loses_its_rows_and_vectors(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    run(root, conn, settings)
    path = root / "study" / "long_notes.txt"
    old_ids = chunk_ids_of(conn, path)
    path.unlink()

    report = run(root, conn, settings)

    assert (report.deleted, report.saves) == (1, 1)
    assert "study/long_notes.txt" not in statuses(conn, root)
    assert not any(chunk_id in saved_index(settings) for chunk_id in old_ids)
    assert_in_step(conn, settings)


def test_a_file_that_is_now_excluded_is_removed(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    run(root, conn, settings)
    excluding = settings.model_copy(
        update={"index": IndexSettings(exclude=[*IndexSettings().exclude, "notes.txt"])}
    )

    report = run(root, conn, excluding)

    assert (report.deleted, report.skipped[SkipReason.EXCLUDED]) == (1, 1)
    assert "notes.txt" not in statuses(conn, root)
    assert_in_step(conn, settings)


def test_a_job_queued_before_a_file_was_excluded_never_reads_it(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    """The queue outlives a run (ADR-023): a job queued earlier must not read a file the rules
    now leave out."""
    run(root, conn, settings)
    notes = root / "notes.txt"
    write(notes, "Meeting notes, changed: the password is in the safe.")
    jobs.add(conn, [NewJob(str(notes), Priority.WATCHER, 10)])
    excluding = settings.model_copy(
        update={"index": IndexSettings(exclude=[*IndexSettings().exclude, "notes.txt"])}
    )

    report = run(root, conn, excluding)

    assert (report.read, report.deleted, report.waiting) == (0, 1, 0)
    assert "notes.txt" not in statuses(conn, root)
    assert LexicalSearch(conn).search("password safe") == []


def test_a_file_indexed_before_it_counted_as_sensitive_is_removed(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    """E.g. indexed by an older version: its text and vectors must not stay in the index."""
    run(root, conn, settings)
    stricter = settings.model_copy(
        update={"index": IndexSettings(sensitive=[*IndexSettings().sensitive, "notes.txt"])}
    )

    report = run(root, conn, stricter)

    assert (report.deleted, report.skipped[SkipReason.SENSITIVE]) == (1, 1)
    assert "notes.txt" not in statuses(conn, root)
    assert_in_step(conn, settings)


def test_a_file_that_cant_be_read_is_recorded_and_the_run_goes_on(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    broken = root / "work" / "broken.docx"
    broken.write_bytes(b"not a zip file")

    report = run(root, conn, settings)

    assert (report.embedded, report.failed) == (4, 1)
    assert statuses(conn, root)["work/broken.docx"] == "failed"
    error = conn.execute("SELECT error FROM files WHERE path = ?", (str(broken),)).fetchone()[0]
    assert "Word" in error
    assert_in_step(conn, settings)


def test_a_failed_file_is_tried_again_only_when_it_changes(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    broken = root / "work" / "broken.docx"
    broken.write_bytes(b"not a zip file")
    run(root, conn, settings)

    unchanged = run(root, conn, settings)
    stat = broken.stat()
    os.utime(broken, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))
    touched = run(root, conn, settings)
    broken.write_bytes(b"still not a zip file, but different")
    changed = run(root, conn, settings)

    assert (unchanged.failed, unchanged.unchanged) == (0, 5)
    assert (touched.failed, touched.touched) == (0, 1)
    assert changed.failed == 1
    assert statuses(conn, root)["work/broken.docx"] == "failed"


def test_a_file_that_cant_be_opened_is_tried_again_later_then_recorded(
    root: Path, conn: sqlite3.Connection, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another program has it locked: the job waits and tries again (ADR-023); after the last
    try the file is recorded as failed."""
    real_sha256 = pipeline._sha256  # pyright: ignore[reportPrivateUsage]

    def locked(path: Path) -> str:
        if path.name == "notes.txt":
            raise PermissionError(13, "Permission denied")
        return real_sha256(path)

    monkeypatch.setattr(pipeline, "_sha256", locked)

    wall = FakeClock()
    report = run(root, conn, settings, wall_clock=wall)

    assert (report.embedded, report.failed, report.waiting) == (3, 0, 1)
    for wait in RETRY_WAITS[:-1]:
        wall.now += wait
        report = run(root, conn, settings, wall_clock=wall)
        assert (report.failed, report.waiting) == (0, 1)
    wall.now += RETRY_WAITS[-1]
    report = run(root, conn, settings, wall_clock=wall)

    assert (report.failed, report.waiting) == (1, 0)
    row = conn.execute(
        "SELECT status, error, content_hash FROM files WHERE path = ?", (str(root / "notes.txt"),)
    )
    assert tuple(row.fetchone()) == ("failed", "Can't read the file: Permission denied", None)


def test_a_file_without_text_is_empty_and_has_no_vectors(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    run(root, conn, settings)
    path = root / "notes.txt"
    old_ids = chunk_ids_of(conn, path)
    write(path, "   \n\n   \n")

    report = run(root, conn, settings)

    assert (report.empty, report.embedded, report.saves) == (1, 0, 1)
    assert statuses(conn, root)["notes.txt"] == "empty"
    assert chunk_ids_of(conn, path) == []
    assert not any(chunk_id in saved_index(settings) for chunk_id in old_ids)
    assert_in_step(conn, settings)


def test_the_first_chunk_carries_the_file_name_and_folder(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    embedder = RecordingEmbedder()

    run(root, conn, settings, embedder)

    invoice = embedder.call_for("Invoice INV-7")
    assert [p.title for p in invoice] == ["invoice INV 7 (work)"]
    notes = embedder.call_for("Paragraph 1 of the study notes")
    assert len(notes) > 1
    path = root / "study" / "long_notes.txt"
    assert notes[0].title == name_and_folder(path, root) == "long notes (study)"
    assert all(p.title is None for p in notes[1:])
    stored = chunk_text.unpack(
        *conn.execute(
            "SELECT text, text_zlib FROM chunks WHERE id = ?", (chunk_ids_of(conn, path)[0],)
        ).fetchone()
    )
    assert stored == notes[0].text  # the stored text stays clean, for snippets
    assert "long notes" not in stored


def test_a_long_title_is_shortened_to_fit_what_the_model_reads(
    tmp_path: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    root = tmp_path / "docs"
    folder = root / "alpha beta gamma" / "delta epsilon zeta" / "eta theta iota" / "kappa lambda"
    text = " ".join(f"word{n}" for n in range(30))
    path = write(folder / "a_very_long_file_name_with_many_words.txt", text)
    small_model = RecordingEmbedder(max_tokens=44)
    small_chunks = settings.model_copy(
        update={"chunking": ChunkingSettings(max_tokens=32, overlap_tokens=4)}
    )

    run(root, conn, small_chunks, small_model)

    (passage,) = small_model.call_for("word0")
    full_title = name_and_folder(path, root)
    assert passage.title is not None
    assert full_title.startswith(passage.title)
    assert passage.title.startswith("a very long file name")
    written = small_model.spec.format_document(passage.text, passage.title)
    assert small_model.count_tokens(written) <= 44 - pipeline.SPECIAL_TOKENS
    assert passage.title != full_title  # it really had to be shortened


def test_chunks_longer_than_the_model_reads_are_refused(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    too_long = settings.model_copy(
        update={"chunking": ChunkingSettings(max_tokens=600, overlap_tokens=50)}
    )

    with pytest.raises(IndexingError, match=r"chunking.max_tokens is 600.*at most 510"):
        run(root, conn, too_long)


def test_saves_every_few_minutes_during_a_long_run_and_marks_files_after_each_save(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    every_minute = settings.model_copy(
        update={"vector_index": settings.vector_index.model_copy(update={"save_every_minutes": 1})}
    )
    clock = FakeClock()
    indexed_before_each_save: list[int] = []

    def one_minute_per_file(path: Path, report: IndexReport) -> None:
        rows = conn.execute("SELECT COUNT(*) FROM files WHERE status = 'indexed'")
        indexed_before_each_save.append(rows.fetchone()[0])
        clock.now += 61

    # The saves come in the embedding pass (ADR-023): one minute per file embedded.
    report = run(root, conn, every_minute, clock=clock, on_embedded=one_minute_per_file)

    assert report.saves == 4  # after each file; none at the end, since nothing changed after
    assert indexed_before_each_save == [0, 1, 2, 3]
    assert_in_step(conn, settings)


def test_the_files_left_to_embed_count_down_before_the_save(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    left: list[int | None] = []

    report = run(root, conn, settings, on_embedded=lambda _, now: left.append(now.left_to_embed))

    assert report.saves == 1  # at the end only
    assert left == [3, 2, 1, 0]


def test_a_save_is_not_due_while_nothing_changes(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    run(root, conn, settings)
    clock = FakeClock()

    def one_hour_per_file(found: FoundFile, report: IndexReport) -> None:
        clock.now += 3600

    report = run(root, conn, settings, clock=clock, on_file=one_hour_per_file)

    assert report.saves == 0


def test_after_a_crash_the_next_run_finishes_the_work(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    run(root, conn, settings)
    soup = root / "home" / "tomato_soup.md"
    old_soup_ids = chunk_ids_of(conn, soup)
    old_invoice_ids = chunk_ids_of(conn, root / "work" / "invoice_INV-7.txt")
    write(soup, "# Lentil stew\n\nCook red lentils with cumin and onion.")
    corrected = "Invoice INV-7, corrected: seven office chairs, delivered on Tuesday, 1,050 euros."
    write(root / "work" / "invoice_INV-7.txt", corrected)

    # The model breaks on the invoice (larger, so handled after the soup), before any save.
    with pytest.raises(RuntimeError, match="the model broke"):
        run(root, conn, settings, RecordingEmbedder(fail_on="corrected"))

    assert statuses(conn, root)["home/tomato_soup.md"] == "pending"
    assert all(chunk_id in saved_index(settings) for chunk_id in old_soup_ids)  # stale now

    report = run(root, conn, settings)

    # The keyword pass stored both files' new text before the model broke (ADR-023): both old
    # vectors are left over, and nothing is read again.
    assert report.stale_vectors == len(old_soup_ids) + len(old_invoice_ids)
    assert (report.read, report.embedded) == (0, 2)  # the soup and the invoice, from their chunks
    assert_in_step(conn, settings)
    assert best_file(conn, settings, "cook red lentils with cumin and onion") == "tomato_soup.md"


def test_ctrl_c_saves_the_work_done_first(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    # Ctrl+C while the largest file, handled last, is being embedded.
    with pytest.raises(KeyboardInterrupt):
        run(
            root,
            conn,
            settings,
            RecordingEmbedder(fail_on="study notes", error=KeyboardInterrupt()),
        )

    assert statuses(conn, root) == {
        "notes.txt": "indexed",
        "home/tomato_soup.md": "indexed",
        "work/invoice_INV-7.txt": "indexed",
        "study/long_notes.txt": "pending",  # read: keyword search finds it (ADR-023)
    }
    assert_consistent(conn, settings)
    embedder = RecordingEmbedder()
    report = run(root, conn, settings, embedder)
    assert (report.read, report.embedded) == (0, 1)  # embedded from its stored chunks
    assert len(embedder.calls) == 1


def test_a_stop_request_saves_the_work_done_first(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    asked: list[int] = []

    def stop_after_two() -> bool:
        asked.append(1)
        return len(asked) >= 2

    with pytest.raises(IndexingStopped):
        index_folders(
            [root],
            conn=conn,
            embedder=RecordingEmbedder(),
            settings=settings,
            clock=FakeClock(),
            should_stop=stop_after_two,
        )

    # Asked after each file read: two read, keyword-searchable, waiting for vectors (ADR-023).
    assert list(statuses(conn, root).values()) == ["pending", "pending"]
    assert_consistent(conn, settings)
    report = run(root, conn, settings)
    assert (report.read, report.embedded) == (2, 4)  # reads only the rest, embeds all
    assert_in_step(conn, settings)


def test_keyword_search_finds_files_before_their_vectors_exist(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    """The first indexing: every file is read before any is embedded, so keyword search works
    while the model is still busy (ADR-023; search was blank until the first save before)."""
    with pytest.raises(RuntimeError, match="the model broke"):
        run(root, conn, settings, RecordingEmbedder(fail_on="Meeting notes"))

    assert set(statuses(conn, root).values()) == {"pending"}
    hits = LexicalSearch(conn).search("tomatoes basil")
    assert [Path(hit.path).name for hit in hits] == ["tomato_soup.md"]


def test_a_job_on_a_drive_that_is_unplugged_waits_in_the_queue(
    root: Path, tmp_path: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    usb = tmp_path / "usb"
    trip = write(usb / "trip.txt", "Train times for the trip.")
    run([root, usb], conn, settings)
    jobs.add(conn, [NewJob(str(trip), Priority.WATCHER, 10)])  # saved just before unplugging
    shutil.rmtree(usb)

    report = run([root, usb], conn, settings)

    assert report.waiting == 1
    assert statuses(conn, usb) == {"trip.txt": "indexed"}  # nothing deleted


def test_the_app_s_folder_list_drops_files_of_removed_folders(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    run([root / "home", root / "work"], conn, settings)

    index_folders(
        [root / "home"],
        conn=conn,
        embedder=RecordingEmbedder(),
        settings=settings,
        clock=FakeClock(),
        prune_outside_roots=True,
    )

    assert statuses(conn, root) == {"home/tomato_soup.md": "indexed"}
    assert_in_step(conn, settings)


def test_one_folder_from_the_command_line_keeps_the_other_folders(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    run([root / "home", root / "work"], conn, settings)

    run(root / "home", conn, settings)  # `deepsearch index <one folder>`: no pruning

    assert set(statuses(conn, root)) == {"home/tomato_soup.md", "work/invoice_INV-7.txt"}


def test_two_runs_on_one_index_never_overlap(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    with run_lock(settings.storage.db_path), pytest.raises(IndexingError, match="Another"):
        run(root, conn, settings)

    assert run(root, conn, settings).embedded == 4  # free again once the first run ends


def test_a_lost_index_file_means_embedding_everything_again(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    run(root, conn, settings)
    settings.storage.vectors_path.unlink()

    report = run(root, conn, settings)

    assert report.redo_all is not None
    assert report.redo_all.startswith("the vector index file is missing")
    assert (report.repaired, report.embedded) == (4, 4)
    assert_in_step(conn, settings)


def test_files_whose_vectors_are_missing_are_embedded_again(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    """E.g. the index file was replaced by an older copy: only the files it lacks are redone."""
    run(root, conn, settings)
    index = saved_index(settings)
    index.remove(chunk_ids_of(conn, root / "notes.txt"))
    index.save(settings.storage.vectors_path)

    report = run(root, conn, settings)

    assert (report.repaired, report.embedded, report.redo_all) == (1, 1, None)
    assert_in_step(conn, settings)


def test_a_title_is_dropped_when_not_even_one_word_fits() -> None:
    small_model = RecordingEmbedder(max_tokens=12)
    chunk = Chunk("one two three four five six seven eight", Locator("line", 1, 1), 8)

    fit = pipeline._fit_title  # pyright: ignore[reportPrivateUsage]

    assert fit("short", chunk.text, small_model) == "short"
    assert fit("?!?!?!?!?! notes", chunk.text, small_model) is None  # 10 punctuation tokens


def test_a_damaged_index_file_is_replaced(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    run(root, conn, settings)
    settings.storage.vectors_path.write_bytes(b"\x00" * 100)

    report = run(root, conn, settings)

    assert report.redo_all is not None
    assert report.redo_all.startswith("the vector index file can't be used")
    assert report.embedded == 4
    assert_in_step(conn, settings)


def test_an_hnsw_index_is_replaced_by_an_exact_one_when_usearch_gets_blocked(
    root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Windows Smart App Control blocked usearch on the dev machine overnight (2026-12-09). The
    HNSW file can't be read without it, and the vectors live only there (D1), so every file is
    embedded again into an exact index, with the reason in the report."""
    data = tmp_path / "data"
    settings = Settings(
        storage=StorageSettings(db_path=data / "index.db", vectors_path=data / "vectors.usearch"),
        chunking=ChunkingSettings(max_tokens=64, overlap_tokens=8),
    )
    with closing(connect(settings.storage.db_path)) as connection:
        run(root, connection, settings)
        # Any file that isn't an exact index is read as HNSW: stands in for yesterday's graph.
        settings.storage.vectors_path.write_bytes(b"an HNSW graph from before the block")
        monkeypatch.setattr(vectors, "usearch_problem", lambda: "DLL load failed (blocked)")

        report = run(root, connection, settings)

        assert report.redo_all is not None
        assert "usearch can't be loaded on this computer (DLL load failed" in report.redo_all
        assert report.embedded == 4
        assert isinstance(saved_index(settings), ExactIndex)
        assert_in_step(connection, settings)


@pytest.mark.parametrize(
    ("dims", "revision", "changed", "stored"),
    [(32, None, "embed_dims", "32"), (DIMS, "1" * 40, "embed_revision", "1" * 40)],
    ids=["vector size", "model version"],
)
def test_a_new_model_means_embedding_everything_again(
    root: Path,
    conn: sqlite3.Connection,
    settings: Settings,
    dims: int,
    revision: str | None,
    changed: str,
    stored: str,
) -> None:
    run(root, conn, settings)

    report = run(root, conn, settings, RecordingEmbedder(dims, revision=revision))

    assert report.redo_all is not None
    assert changed in report.redo_all
    assert report.embedded == 4
    assert get_meta(conn, changed) == stored
    assert_in_step(conn, settings, dims)


def test_another_engine_means_embedding_everything_again(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    # PyTorch and an int8 ONNX file give slightly different vectors: they must not mix.
    torch = settings.model_copy(update={"models": ModelSettings(backend="torch")})
    run(root, conn, torch)

    report = run(root, conn, settings)  # the default: ONNX Runtime

    assert report.redo_all is not None
    assert "embed_engine" in report.redo_all
    assert report.embedded == 4
    assert get_meta(conn, "embed_engine") == "onnx onnx/model_int8.onnx"


def test_an_index_from_before_the_engine_was_recorded_is_kept(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    torch = settings.model_copy(update={"models": ModelSettings(backend="torch")})
    run(root, conn, torch)
    conn.execute("DELETE FROM meta WHERE key = 'embed_engine'")  # as an index made before
    conn.commit()

    report = run(root, conn, torch)  # PyTorch, as every index before was

    assert report.redo_all is None
    assert report.embedded == 0


def test_an_index_from_before_the_engine_was_recorded_is_redone_for_onnx(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    # Every index made before the engine was recorded ran on PyTorch; the new default is ONNX.
    run(root, conn, settings.model_copy(update={"models": ModelSettings(backend="torch")}))
    conn.execute("DELETE FROM meta WHERE key = 'embed_engine'")
    conn.commit()

    report = run(root, conn, settings)

    assert report.redo_all is not None
    assert "embed_engine" in report.redo_all
    assert report.embedded == 4


def test_new_chunk_sizes_mean_chunking_everything_again(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    first = run(root, conn, settings)
    larger = settings.model_copy(
        update={"chunking": ChunkingSettings(max_tokens=200, overlap_tokens=20)}
    )

    report = run(root, conn, larger)

    assert report.redo_all is not None
    assert "chunk_max_tokens" in report.redo_all
    assert report.embedded == 4
    assert report.chunks < first.chunks  # bigger chunks: fewer of them
    assert_in_step(conn, settings)


def test_a_first_index_is_not_a_rebuild(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    run(root, conn, settings)

    assert catalog.rebuild_reason(conn) is None


def test_a_new_model_marks_a_rebuild_until_every_file_has_new_vectors(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    run(root, conn, settings)
    stopping = RecordingEmbedder(revision="another")

    with pytest.raises(IndexingStopped):
        index_folders(
            [root], conn=conn, embedder=stopping, settings=settings, should_stop=lambda: True
        )
    assert catalog.rebuild_reason(conn) == "model"  # stopped: files still wait for vectors

    run(root, conn, settings, RecordingEmbedder(revision="another"))

    assert catalog.rebuild_reason(conn) is None
    assert catalog.status_counts(conn)[catalog.FileStatus.PENDING] == 0


def test_new_chunk_sizes_mark_a_rebuild_for_the_settings(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    run(root, conn, settings)
    larger = settings.model_copy(
        update={"chunking": ChunkingSettings(max_tokens=200, overlap_tokens=20)}
    )

    with pytest.raises(IndexingStopped):
        index_folders(
            [root],
            conn=conn,
            embedder=RecordingEmbedder(),
            settings=larger,
            should_stop=lambda: True,
        )

    assert catalog.rebuild_reason(conn) == "chunks"


def pretend_online_only(monkeypatch: pytest.MonkeyPatch, *names: str) -> None:
    """The scanner sees these names as OneDrive online-only, on any OS. (On Windows, the attribute
    itself is tested in test_scanner.py.)"""
    real = scanner.skip_reason

    def reason(name: str, **facts: Any) -> SkipReason | None:
        return SkipReason.CLOUD_ONLY if name in names else real(name, **facts)

    monkeypatch.setattr(scanner, "skip_reason", reason)


def test_a_file_onedrive_made_online_only_stays_in_the_index(
    root: Path, conn: sqlite3.Connection, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Windows frees up files not opened for a while: they must not drop out of search."""
    run(root, conn, settings)
    ids = chunk_ids_of(conn, root / "notes.txt")
    (root / "work" / "invoice_INV-7.txt").unlink()  # really deleted
    pretend_online_only(monkeypatch, "notes.txt")

    report = run(root, conn, settings)

    assert (report.deleted, report.skipped[SkipReason.CLOUD_ONLY]) == (1, 1)
    assert statuses(conn, root)["notes.txt"] == "indexed"
    assert "work/invoice_INV-7.txt" not in statuses(conn, root)
    assert all(chunk_id in saved_index(settings) for chunk_id in ids)
    assert_in_step(conn, settings)

    monkeypatch.undo()  # downloaded again, unchanged
    assert run(root, conn, settings).embedded == 0


def test_the_files_in_a_folder_onedrive_made_online_only_stay_in_the_index(
    root: Path, conn: sqlite3.Connection, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The folder can't be listed without downloading it, so its files can't be checked."""
    run(root, conn, settings)
    pretend_online_only(monkeypatch, "study")

    report = run(root, conn, settings)

    assert report.deleted == 0
    assert statuses(conn, root)["study/long_notes.txt"] == "indexed"
    assert_in_step(conn, settings)


def test_an_unreachable_folder_keeps_its_files(
    root: Path, tmp_path: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    usb = tmp_path / "usb"
    write(usb / "photos" / "trip.txt", "Notes from the trip to Lisbon.")
    run([root, usb], conn, settings)
    usb_ids = chunk_ids_of(conn, usb / "photos" / "trip.txt")
    shutil.rmtree(usb)  # the drive is unplugged

    report = run([root, usb], conn, settings)

    assert report.missing_roots == [usb]
    assert report.deleted == 0
    assert statuses(conn, usb) == {"photos/trip.txt": "indexed"}
    assert all(chunk_id in saved_index(settings) for chunk_id in usb_ids)


def test_a_folder_that_disappears_during_the_scan_keeps_its_files(
    root: Path, tmp_path: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    usb = tmp_path / "usb"
    write(usb / "a" / "one.txt", "First file on the drive.")
    write(usb / "b" / "two.txt", "Second file on the drive.")
    run([root, usb], conn, settings)

    def unplug(found: FoundFile, report: IndexReport) -> None:
        if found.root == usb and usb.exists():
            shutil.rmtree(usb)

    report = run([root, usb], conn, settings, on_file=unplug)

    assert report.missing_roots == [usb]
    assert report.deleted == 0
    assert statuses(conn, usb) == {"a/one.txt": "indexed", "b/two.txt": "indexed"}


def test_a_folder_inside_another_is_scanned_once(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    report = run([root / "work", root], conn, settings)

    assert (report.found, report.embedded) == (4, 4)


def test_vectors_for_every_chunk_match_the_model(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    embedder = RecordingEmbedder()
    run(root, conn, settings, embedder)

    path = root / "study" / "long_notes.txt"
    stored = saved_index(settings).vectors(chunk_ids_of(conn, path))
    expected = FakeEmbedder(DIMS).embed_documents(embedder.call_for("Paragraph 1"))

    np.testing.assert_allclose(stored, expected, atol=2e-3)  # float16 storage


# --- copies: files with the same bytes share their chunks and vectors (ADR-016) ----------------

SOUP = FILES["home/tomato_soup.md"]


def test_copies_are_embedded_once_and_all_become_searchable(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    write(root / "backup" / "tomato_soup.md", SOUP)
    write(root / "backup" / "soup (1).md", SOUP)
    embedder = RecordingEmbedder()

    report = run(root, conn, settings, embedder)

    assert (report.found, report.embedded, report.copies) == (6, 4, 2)
    assert sum("Simmer tomatoes" in call[0].text for call in embedder.calls) == 1
    soup = chunk_ids_of(conn, root / "home" / "tomato_soup.md")
    assert chunk_ids_of(conn, root / "backup" / "soup (1).md") == soup  # the same chunks
    assert set(statuses(conn, root).values()) == {"indexed"}
    assert_in_step(conn, settings)


def test_a_copy_found_later_is_searchable_without_embedding(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    run(root, conn, settings)
    write(root / "backup" / "tomato_soup.md", SOUP)
    embedder = RecordingEmbedder()

    report = run(root, conn, settings, embedder)

    assert (report.embedded, report.copies, embedder.calls) == (0, 1, [])
    assert statuses(conn, root)["backup/tomato_soup.md"] == "indexed"
    assert_in_step(conn, settings)


def test_deleting_the_original_keeps_its_copy_searchable(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    copy = write(root / "backup" / "tomato_soup.md", SOUP)
    run(root, conn, settings)
    shared = chunk_ids_of(conn, copy)
    (root / "home" / "tomato_soup.md").unlink()

    report = run(root, conn, settings)

    assert (report.deleted, report.embedded) == (1, 0)
    assert chunk_ids_of(conn, copy) == shared
    assert_in_step(conn, settings)
    assert best_file(conn, settings, "simmer tomatoes with basil and garlic") == "tomato_soup.md"


def test_changing_one_copy_leaves_the_others_as_they_are(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    copy = write(root / "backup" / "tomato_soup.md", SOUP)
    run(root, conn, settings)
    shared = chunk_ids_of(conn, root / "home" / "tomato_soup.md")
    write(copy, "# Lentil stew\n\nCook red lentils with cumin and onion.")

    report = run(root, conn, settings)

    assert (report.embedded, report.copies) == (1, 0)
    assert chunk_ids_of(conn, root / "home" / "tomato_soup.md") == shared
    assert chunk_ids_of(conn, copy) != shared
    assert_in_step(conn, settings)


def test_unfinished_copies_from_a_crash_are_embedded_once(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    write(root / "backup" / "tomato_soup.md", SOUP)
    # The model breaks on the largest file, handled last, before any save: the soup and its copy
    # stay pending.
    write(root / "zzz" / "last.txt", "the last file breaks the model. " * 60)
    with pytest.raises(RuntimeError, match="the model broke"):
        run(root, conn, settings, RecordingEmbedder(fail_on="breaks the model"))
    assert statuses(conn, root)["backup/tomato_soup.md"] == "pending"
    (root / "zzz" / "last.txt").unlink()
    embedder = RecordingEmbedder()

    run(root, conn, settings, embedder)

    assert sum("Simmer tomatoes" in call[0].text for call in embedder.calls) == 1
    assert statuses(conn, root)["backup/tomato_soup.md"] == "indexed"  # linked in the first run
    assert_in_step(conn, settings)


# --- order and long files (ADR-004 amendment) -------------------------------------------------


def test_files_are_handled_smallest_first(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    sizes: list[int] = []

    run(root, conn, settings, on_file=lambda found, _: sizes.append(found.size))

    assert sizes == sorted(sizes)
    assert len(sizes) == 4


def test_recent_files_then_the_users_folders_go_first_in_both_passes(
    tmp_path: Path, conn: sqlite3.Connection, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Changed in the last 30 days first, then the user's Documents and Desktop, then the rest;
    the smallest first within each. The keyword pass reads in this order, and the embedding pass
    embeds in it too."""
    documents, other = tmp_path / "Documents", tmp_path / "other"
    big_recent = write(other / "big-recent.txt", "changed this week " * 40)
    big_mine = write(documents / "big-mine.txt", "my old report " * 30)
    small_mine = write(documents / "small-mine.txt", "my old note")
    small_other = write(other / "small-other.txt", "an old file")
    ninety_days_ago = time.time() - 90 * 86_400
    for old in (big_mine, small_mine, small_other):
        os.utime(old, (ninety_days_ago, ninety_days_ago))
    read: list[Path] = []

    def recording_extract(path: Path, *, table_rows: int) -> list[Segment]:
        read.append(path)
        return extract(path, table_rows=table_rows)

    monkeypatch.setattr(pipeline, "extract", recording_extract)
    embedded: list[Path] = []

    run(
        [documents, other],
        conn,
        settings,
        first_folders=[documents],
        on_embedded=lambda path, _: embedded.append(path),
    )

    expected = [big_recent, small_mine, big_mine, small_other]
    assert read == expected
    assert embedded == expected


def capped(settings: Settings, cap: int | None) -> Settings:
    chunking = settings.chunking.model_copy(update={"max_chunks_per_file": cap})
    return settings.model_copy(update={"chunking": chunking})


def vectors_of(conn: sqlite3.Connection, path: Path) -> list[int]:
    rows = conn.execute(
        "SELECT chunks.vector FROM chunks JOIN files ON files.content_id = chunks.content_id"
        " WHERE files.path = ? ORDER BY chunks.ordinal",
        (str(path),),
    )
    return [row[0] for row in rows]


def test_only_a_long_files_first_chunks_get_vectors(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    long_notes = root / "study" / "long_notes.txt"
    embedder = RecordingEmbedder()

    report = run(root, conn, capped(settings, 2), embedder)

    stored = vectors_of(conn, long_notes)
    assert len(stored) > 2  # every chunk is kept, for keyword search
    assert stored == [1, 1] + [0] * (len(stored) - 2)
    assert len(embedder.call_for("Paragraph 1")) == 2
    assert (report.capped, report.keyword_only) == (1, len(stored) - 2)
    assert report.chunks == 2 + 3  # the long file's 2, one each for the other three
    in_index = set(saved_index(settings).chunk_ids())
    assert [chunk_id in in_index for chunk_id in chunk_ids_of(conn, long_notes)] == [
        bool(flag) for flag in stored
    ]
    assert run(root, conn, capped(settings, 2)).embedded == 0  # in step: nothing to repair


def test_a_new_cap_embeds_again_only_the_files_it_affects(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    run(root, conn, capped(settings, 2))
    long_notes = root / "study" / "long_notes.txt"
    embedder = RecordingEmbedder()

    report = run(root, conn, capped(settings, None), embedder)

    assert (report.recapped, report.embedded, report.redo_all) == (1, 1, None)
    assert set(vectors_of(conn, long_notes)) == {1}
    assert sorted(saved_index(settings).chunk_ids()) == catalog.chunk_ids(conn).tolist()
    assert run(root, conn, capped(settings, 1)).recapped == 1  # only the long file
    assert run(root, conn, capped(settings, 1)).recapped == 0  # recorded: nothing more to do


def test_an_index_from_before_the_cap_is_capped_where_needed(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    run(root, conn, capped(settings, None))
    conn.execute("DELETE FROM meta WHERE key = 'chunk_max_per_file'")  # as an index made before

    report = run(root, conn, capped(settings, 2))

    # Read again with the same text: its first two chunks keep their vectors (ADR-017).
    assert (report.recapped, report.embedded, report.capped) == (1, 0, 1)
    assert (report.reused, report.chunks) == (2, 0)


# --- cap on stored text per file (owner, 2026-12-12) ------------------------------------------


def text_capped(settings: Settings, mb: float | None) -> Settings:
    chunking = settings.chunking.model_copy(update={"max_text_mb_per_file": mb})
    return settings.model_copy(update={"chunking": chunking})


def chunk_sizes(conn: sqlite3.Connection, path: Path) -> list[int]:
    """The stored text of a file's chunks, in UTF-8 bytes, in order (unpacked: ADR-018)."""
    rows = conn.execute(
        "SELECT chunks.text, chunks.text_zlib FROM chunks"
        " JOIN files ON files.content_id = chunks.content_id"
        " WHERE files.path = ? ORDER BY chunks.ordinal",
        (str(path),),
    )
    return [len(chunk_text.unpack(text, packed).encode("utf-8")) for text, packed in rows]


def test_only_the_chunks_that_start_before_the_text_cap_are_stored(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    long_notes = root / "study" / "long_notes.txt"
    run(root, conn, text_capped(settings, None))
    full = chunk_sizes(conn, long_notes)
    assert len(full) >= 3
    cap = full[0] + full[1] // 2  # the mark falls inside the second chunk: it is kept

    report = run(root, conn, text_capped(settings, cap / pipeline.MB))

    assert chunk_sizes(conn, long_notes) == full[:2]
    assert (report.text_recapped, report.text_cut) == (1, 1)  # only the long file
    assert sum(full[:2]) >= cap  # a cut file holds at least its cap: a new cap can find it
    assert_in_step(conn, settings)


def test_a_new_text_cap_reads_again_only_the_files_it_affects(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    long_notes = root / "study" / "long_notes.txt"
    run(root, conn, text_capped(settings, None))
    full = chunk_sizes(conn, long_notes)
    small = full[0] / pipeline.MB  # keeps only the first chunk

    lowered = run(root, conn, text_capped(settings, small))

    assert (lowered.text_recapped, lowered.embedded, lowered.text_cut) == (1, 0, 1)
    assert lowered.reused == 1  # the chunk that stays keeps its vector (ADR-017)
    assert chunk_sizes(conn, long_notes) == full[:1]
    assert run(root, conn, text_capped(settings, small)).text_recapped == 0  # recorded

    raised = run(root, conn, text_capped(settings, None))

    assert (raised.text_recapped, raised.text_cut) == (1, 0)
    assert chunk_sizes(conn, long_notes) == full
    assert_in_step(conn, settings)


def test_the_default_text_cap_leaves_ordinary_files_alone(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    assert settings.chunking.max_text_mb_per_file == 4

    report = run(root, conn, settings)

    assert (report.text_cut, report.text_recapped) == (0, 0)
    assert get_meta(conn, pipeline.TEXT_CAP_KEY) == "4.0"  # 4 and 4.0 are stored alike


# --- time per stage ---------------------------------------------------------------------------


class StepTimer:
    """Every reading of the timer is 1 second later than the one before."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        self.now += 1.0
        return self.now


def test_every_stage_is_timed_and_never_negative(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    report = run(root, conn, settings)

    assert tuple(report.stage_seconds) == pipeline.STAGES
    assert all(seconds >= 0 for seconds in report.stage_seconds.values())


def test_stage_seconds_add_up_the_time_between_the_timer_readings(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    report = run(root, conn, settings, timer=StepTimer())

    # With a timer that moves 1 s per reading, a stage's seconds are the number of times it ran:
    # once per file for these, one scan for the folder.
    assert report.stage_seconds["scan"] == 1.0
    for stage in ("hash", "extract", "embed"):
        assert report.stage_seconds[stage] == report.embedded == 4
    assert report.stage_seconds["chunk"] == 2 * report.embedded  # chunking and the title fit
    assert report.stage_seconds["db_write"] > 0
    assert report.stage_seconds["vector_save"] > 0


def test_a_run_with_nothing_changed_spends_no_time_embedding(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    run(root, conn, settings)

    report = run(root, conn, settings, timer=StepTimer())

    assert report.stage_seconds["embed"] == 0.0
    assert report.stage_seconds["extract"] == report.stage_seconds["chunk"] == 0.0
    assert report.stage_seconds["scan"] == 1.0


# --- chunking only the head of a file bigger than the cap -----------------------------------------


@st.composite
def long_files(draw: st.DrawFn) -> list[Segment]:
    """Paragraphs of numbered words, some huge, some blank or mostly spaces."""
    number = itertools.count()
    segments: list[Segment] = []
    for index in range(draw(st.integers(1, 12))):
        kind = draw(st.sampled_from(["words", "huge", "blank", "spaces"]))
        if kind == "blank":
            text = ""
        elif kind == "spaces":
            text = " " * draw(st.integers(1, 400)) + f"w{next(number)}"
        else:
            count = draw(st.integers(1, 30 if kind == "words" else 400))
            text = " ".join(f"w{next(number)}" for _ in range(count))
        segments.append(Segment(text, Locator("paragraph", index + 1, index + 1)))
    return segments


@hypothesis_settings(deadline=None, max_examples=300)
@given(long_files(), st.integers(1, 2000), st.integers(4, 40), st.data())
def test_chunking_the_head_gives_the_same_chunks_as_chunking_everything(
    segments: list[Segment], cap: int, max_tokens: int, data: st.DataObject
) -> None:
    overlap = data.draw(st.integers(0, max_tokens // 2))

    def chunk(part: Sequence[Segment]) -> list[Chunk]:
        return chunk_segments(
            part, lambda text: len(text.split()), max_tokens=max_tokens, overlap_tokens=overlap
        )

    everything = chunk(segments)
    expected = pipeline._within_text_cap(everything, cap)

    kept, cut = pipeline.chunk_within_cap(segments, chunk, cap)

    assert list(kept) == list(expected)
    assert cut == (len(expected) < len(everything))


def test_a_file_far_bigger_than_the_cap_is_chunked_only_at_its_head() -> None:
    seen: list[int] = []

    def chunk(part: Sequence[Segment]) -> list[Chunk]:
        seen.append(sum(len(segment.text) for segment in part))
        return chunk_segments(part, lambda text: len(text.split()), max_tokens=8, overlap_tokens=0)

    text = " ".join(f"w{n}" for n in range(100_000))  # ~590 KB in one paragraph
    kept, cut = pipeline.chunk_within_cap(
        [Segment(text, Locator("paragraph", 1, 1))], chunk, cap=1000
    )

    assert cut
    assert sum(len(c.text.encode()) for c in kept) >= 1000
    assert seen == [pipeline.HEAD_FACTOR * 1000]  # one pass over the head, not the whole file


# --- files kept by name only (Phase 3) ------------------------------------------------------------


def with_extensions(settings: Settings, *extensions: str) -> Settings:
    index = settings.index.model_copy(update={"extensions": list(extensions)})
    return settings.model_copy(update={"index": index})


def test_a_file_of_another_type_is_kept_by_name_only(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    (root / "photos").mkdir()
    (root / "photos" / "beach_trip.gif").write_bytes(b"\xff\xd8 not really a photo")

    report = run(root, conn, settings)

    assert statuses(conn, root)["photos/beach_trip.gif"] == "name_only"
    assert report.name_only == 1
    assert report.skipped[SkipReason.UNSUPPORTED] == 1  # still counted as not read
    assert paths_found_by_name(conn, "beach") == [str(root / "photos" / "beach_trip.gif")]
    assert run(root, conn, settings).name_only == 0  # unchanged: nothing to do
    os.utime(root / "photos" / "beach_trip.gif", ns=(1, 1))
    assert run(root, conn, settings).name_only == 1  # changed: stored again
    assert_in_step(conn, settings)


def test_a_photo_gets_one_chunk_with_its_name_and_folder(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    """Phase 10: a photo's chunk is "Photo taken on ...", embedded with its cleaned name and
    folder in front, so the trip's folder name finds ``IMG_5121.jpg``."""
    path = root / "Trips" / "2025-04 Dead Sea" / "IMG_5121.jpg"
    path.parent.mkdir(parents=True)
    exif = Image.Exif()
    exif.get_ifd(0x8769)[0x9003] = "2025:04:03 10:00:00"  # DateTimeOriginal
    Image.new("RGB", (64, 48), (200, 180, 120)).save(path, exif=exif)
    embedder = RecordingEmbedder()

    run(root, conn, settings, embedder)

    assert statuses(conn, root)["Trips/2025-04 Dead Sea/IMG_5121.jpg"] == "indexed"
    passages = embedder.call_for("Photo taken on")
    assert [(p.text, p.title) for p in passages] == [
        ("Photo taken on 3 April 2025", "IMG 5121 (Trips / 2025 04 Dead Sea)")
    ]
    (chunk_id,) = chunk_ids_of(conn, path)
    locator = conn.execute(
        "SELECT locator_kind, locator_start, locator_end FROM chunks WHERE id = ?", (chunk_id,)
    ).fetchone()
    assert tuple(locator) == ("image", 1, 1)
    assert_in_step(conn, settings)


def test_a_file_named_jpg_that_is_not_a_photo_fails_and_is_found_by_name(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    (root / "photos").mkdir()
    (root / "photos" / "beach_trip.jpg").write_bytes(b"\xff\xd8 not really a photo")

    report = run(root, conn, settings)

    assert statuses(conn, root)["photos/beach_trip.jpg"] == "failed"
    assert report.failed == 1
    assert paths_found_by_name(conn, "beach") == [str(root / "photos" / "beach_trip.jpg")]
    assert_in_step(conn, settings)


def test_a_file_too_large_to_read_is_kept_by_name_only(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    write(root / "huge_log.txt", "x" * 3000)
    index = settings.index.model_copy(update={"max_file_size_mb": 0.002})  # ~2 KB

    run(root, conn, settings.model_copy(update={"index": index}))

    assert statuses(conn, root)["huge_log.txt"] == "name_only"


def test_secret_hidden_and_excluded_files_get_no_entry(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    write(root / ".env", "PASSWORD=secret")
    write(root / "id_rsa", "-----BEGIN KEY-----")

    run(root, conn, settings)

    assert {".env", "id_rsa", ".hidden.txt"}.isdisjoint(statuses(conn, root))
    assert paths_found_by_name(conn, "rsa") == []


def test_a_table_is_read_up_to_the_row_limit(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    write(root / "guests.csv", "name,meal\nnoa,vegan\nomer,fish\n")
    two_rows = settings.index.model_copy(update={"table_rows": 2})
    settings = settings.model_copy(update={"index": two_rows})

    run(root, conn, settings)

    assert statuses(conn, root)["guests.csv"] == "indexed"
    assert [hit.path for hit in LexicalSearch(conn).search("vegan")] == [str(root / "guests.csv")]
    assert LexicalSearch(conn).search("fish") == []


def test_a_name_only_file_is_read_once_its_type_is_supported(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    run(root, conn, with_extensions(settings, "md"))
    assert statuses(conn, root)["notes.txt"] == "name_only"

    report = run(root, conn, settings)  # txt is supported again: read, though unchanged

    assert statuses(conn, root)["notes.txt"] == "indexed"
    assert report.embedded >= 1
    assert_in_step(conn, settings)


def test_an_indexed_file_whose_type_is_dropped_loses_its_text_but_keeps_its_name(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    run(root, conn, settings)
    old_chunks = chunk_ids_of(conn, root / "notes.txt")

    report = run(root, conn, with_extensions(settings, "md"))

    assert statuses(conn, root)["notes.txt"] == "name_only"
    assert report.deleted == 0
    assert chunk_ids_of(conn, root / "notes.txt") == []
    assert not any(chunk_id in saved_index(settings) for chunk_id in old_chunks)
    assert_in_step(conn, settings)


def test_a_deleted_name_only_file_leaves_the_index(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    (root / "setup.exe").write_bytes(b"MZ")
    run(root, conn, settings)
    (root / "setup.exe").unlink()

    report = run(root, conn, settings)

    assert report.deleted == 1
    assert "setup.exe" not in statuses(conn, root)
    assert paths_found_by_name(conn, "setup") == []


def test_an_online_only_file_never_read_is_kept_by_name(
    root: Path, conn: sqlite3.Connection, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(root / "cloud_report.txt", "never downloaded")
    pretend_online_only(monkeypatch, "cloud_report.txt")

    run(root, conn, settings)

    assert statuses(conn, root)["cloud_report.txt"] == "name_only"


def paths_found_by_name(conn: sqlite3.Connection, query: str) -> list[str]:
    return [hit.path for hit in NameSearch(conn).search(query)]


# --- how chunk text is stored (ADR-018) -----------------------------------------------------------


def with_chunk_text(settings: Settings, kind: Literal["plain", "zlib"]) -> Settings:
    storage = settings.storage.model_copy(update={"chunk_text": kind})
    return settings.model_copy(update={"storage": storage})


def test_a_change_of_chunk_text_storage_repacks_on_the_next_run(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    plain = with_chunk_text(settings, "plain")
    run(root, conn, plain)
    ids = chunk_ids_of(conn, root / "notes.txt")
    before = [row.text for row in catalog.searchable_chunk_rows(conn, ids).values()]

    report = run(root, conn, with_chunk_text(settings, "zlib"))

    assert report.text_repacked > 0
    assert report.embedded == 0  # nothing read or embedded again
    assert [row.text for row in catalog.searchable_chunk_rows(conn, ids).values()] == before
    assert run(root, conn, with_chunk_text(settings, "zlib")).text_repacked == 0
    assert_in_step(conn, settings)


# --- the watcher's jobs: only the queued files, each checked on its own (ADR-023 step 5) -------


def queue(conn: sqlite3.Connection, *paths: Path) -> None:
    jobs.add(
        conn,
        [NewJob(str(p), Priority.WATCHER, p.stat().st_size if p.exists() else 0) for p in paths],
    )


def test_a_queued_run_reads_only_the_queued_files(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    run(root, conn, settings)
    saved = root / "saved_now.txt"
    saved.write_text("Minutes of the garden committee.", encoding="utf-8")
    unseen = root / "not_queued.txt"
    unseen.write_text("Nobody told the indexer about this one.", encoding="utf-8")
    queue(conn, saved)

    report = run(root, conn, settings, only_queued=True)

    assert (report.found, report.read) == (1, 1)
    found = statuses(conn, root)
    assert found["saved_now.txt"] == "indexed"
    assert "not_queued.txt" not in found
    assert_in_step(conn, settings)


@pytest.mark.parametrize("name", ["id_rsa", ".env", "~$draft.docx.txt"])
def test_a_queued_file_the_scan_leaves_out_is_never_read(
    root: Path, conn: sqlite3.Connection, settings: Settings, name: str
) -> None:
    secret = root / name
    secret.write_text("password = hunter2", encoding="utf-8")
    queue(conn, secret)

    report = run(root, conn, settings, only_queued=True)

    assert report.read == 0
    assert name not in statuses(conn, root)
    assert jobs.count(conn) == 0


def test_a_queued_file_that_is_gone_leaves_the_index(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    run(root, conn, settings)
    path = root / "study" / "long_notes.txt"
    old_ids = chunk_ids_of(conn, path)
    path.unlink()
    queue(conn, path)

    report = run(root, conn, settings, only_queued=True)

    assert report.deleted == 1
    assert "study/long_notes.txt" not in statuses(conn, root)
    assert not any(chunk_id in saved_index(settings) for chunk_id in old_ids)
    assert_in_step(conn, settings)


def test_a_queued_file_in_a_folder_skipped_since_leaves_the_index(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    run(root, conn, settings)
    path = root / "study" / "long_notes.txt"
    skipping = settings.model_copy(
        update={"index": settings.index.model_copy(update={"exclude_folders": [root / "study"]})}
    )
    queue(conn, path)

    run(root, conn, skipping, only_queued=True)

    assert "study/long_notes.txt" not in statuses(conn, root)


def test_a_queued_file_of_an_unplugged_drive_waits_for_it(
    root: Path, conn: sqlite3.Connection, settings: Settings, tmp_path: Path
) -> None:
    run(root, conn, settings)
    away = tmp_path / "unplugged"
    root.rename(away)
    try:
        queue(conn, root / "study" / "long_notes.txt")
        report = run(root, conn, settings, only_queued=True)
    finally:
        away.rename(root)

    assert report.missing_roots == [root]
    assert jobs.count(conn) == 1  # done when the drive is back
    assert statuses(conn, root)["study/long_notes.txt"] == "indexed"


def test_a_renamed_file_is_not_read_again(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    """The watcher queues a move as one job: the new path shares the stored content, then the
    old path leaves."""
    run(root, conn, settings)
    old = root / "study" / "long_notes.txt"
    new = root / "study" / "renamed_notes.txt"
    old.rename(new)
    jobs.add(conn, [NewJob(str(new), Priority.WATCHER, new.stat().st_size, from_path=str(old))])

    report = run(root, conn, settings, only_queued=True)

    assert (report.read, report.copies, report.deleted) == (0, 1, 1)
    found = statuses(conn, root)
    assert found["study/renamed_notes.txt"] == "indexed"
    assert "study/long_notes.txt" not in found
    assert_in_step(conn, settings)


# --- renames and moves: the stored content is kept, only the name chunk is embedded again --------
# (ADR-023 step 6)


def title_path(conn: sqlite3.Connection, path: Path) -> str | None:
    """Whose name the first chunk of ``path``'s content carries."""
    row = conn.execute(
        "SELECT contents.title_path FROM contents JOIN files ON files.content_id = contents.id"
        " WHERE files.path = ?",
        (str(path),),
    ).fetchone()
    return None if row is None else row[0]


def test_an_embedded_file_records_whose_name_its_first_chunk_carries(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    run(root, conn, settings)

    path = root / "home" / "tomato_soup.md"
    assert title_path(conn, path) == str(path)


@pytest.mark.parametrize("watched", [True, False], ids=["watcher", "app-closed"])
def test_a_renamed_file_embeds_only_its_name_chunk_again(
    root: Path, conn: sqlite3.Connection, settings: Settings, watched: bool
) -> None:
    run(root, conn, settings)
    old = root / "study" / "long_notes.txt"
    new = root / "study" / "lecture_notes.txt"
    shared = chunk_ids_of(conn, old)
    assert len(shared) > 1  # a long file: the rest keeps its vectors
    old.rename(new)
    embedder = RecordingEmbedder()

    if watched:  # the watcher saw the move: one job
        jobs.add(conn, [NewJob(str(new), Priority.WATCHER, new.stat().st_size, from_path=str(old))])
        report = run(root, conn, settings, embedder, only_queued=True)
    else:  # renamed while the app was closed: the next check finds it
        report = run(root, conn, settings, embedder)

    assert (report.read, report.embedded, report.retitled) == (0, 0, 1)
    assert [len(call) for call in embedder.calls] == [1]
    passage = embedder.calls[0][0]
    assert passage.title is not None and "lecture notes" in passage.title
    assert chunk_ids_of(conn, new) == shared
    assert title_path(conn, new) == str(new)
    found = statuses(conn, root)
    assert found["study/lecture_notes.txt"] == "indexed"
    assert "study/long_notes.txt" not in found
    assert_in_step(conn, settings)


def test_a_file_moved_to_another_folder_carries_the_new_folder(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    run(root, conn, settings)
    old = root / "work" / "invoice_INV-7.txt"
    new = root / "archive" / "2026" / "invoice_INV-7.txt"
    new.parent.mkdir(parents=True)
    old.rename(new)
    embedder = RecordingEmbedder()

    report = run(root, conn, settings, embedder)

    assert (report.read, report.retitled) == (0, 1)
    title = embedder.calls[0][0].title
    assert title is not None and "archive" in title and "work" not in title


def test_deleting_the_original_gives_its_copy_s_name_to_the_vector(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    copy = write(root / "yard" / "soup_backup.md", SOUP)  # embedded after the original
    run(root, conn, settings)
    original = root / "home" / "tomato_soup.md"
    assert title_path(conn, copy) == str(original)
    original.unlink()
    embedder = RecordingEmbedder()

    report = run(root, conn, settings, embedder)

    assert (report.deleted, report.embedded, report.retitled) == (1, 0, 1)
    title = embedder.calls[0][0].title
    assert title is not None and "soup backup" in title
    assert title_path(conn, copy) == str(copy)
    assert_in_step(conn, settings)


def test_a_new_copy_changes_no_vector(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    run(root, conn, settings)
    write(root / "backup" / "tomato_soup.md", SOUP)
    embedder = RecordingEmbedder()

    report = run(root, conn, settings, embedder)

    assert (report.copies, report.retitled) == (1, 0)
    assert embedder.calls == []


def test_a_stop_right_after_the_name_chunk_keeps_it(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    """A stop saves the vectors, then records the new name: the next run has nothing to do."""
    run(root, conn, settings)
    old = root / "study" / "long_notes.txt"
    old.rename(root / "study" / "lecture_notes.txt")

    def stop_after_the_name() -> bool:
        return bool(embedder.calls)

    embedder = RecordingEmbedder()
    with pytest.raises(IndexingStopped):
        index_folders(
            [root], conn=conn, embedder=embedder, settings=settings, should_stop=stop_after_the_name
        )
    report = run(root, conn, settings)

    assert report.retitled == 0  # the stop saved the vector and recorded the name
    assert title_path(conn, root / "study" / "lecture_notes.txt") == str(
        root / "study" / "lecture_notes.txt"
    )
    assert_in_step(conn, settings)


# --- the changes file: a save appends, the whole index is written rarely (step 7) ---------------


def changes_file(settings: Settings) -> Path:
    return delta.delta_path(settings.storage.vectors_path)


def merging(settings: Settings, *, percent: float = 1000, hours: float = 24) -> Settings:
    """``settings`` with these merge rules. The test index is tiny: one changed file is already
    more than the default 5% of it, so most tests here allow far more."""
    rules = {"delta_merge_percent": percent, "delta_merge_hours": hours}
    return settings.model_copy(
        update={"vector_index": settings.vector_index.model_copy(update=rules)}
    )


def test_the_first_run_writes_the_whole_index_and_no_changes_file(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    report = run(root, conn, settings)

    assert (report.saves, report.merges) == (1, 1)
    assert not changes_file(settings).exists()


def test_a_later_run_appends_its_changes_and_leaves_the_index_file_alone(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    settings = merging(settings)
    run(root, conn, settings)
    index_file = settings.storage.vectors_path.read_bytes()
    write(root / "home" / "tomato_soup.md", "# Lentil stew\n\nRed lentils with cumin and onion.")
    (root / "notes.txt").unlink()

    report = run(root, conn, settings)

    assert (report.embedded, report.deleted, report.saves, report.merges) == (1, 1, 1, 0)
    assert settings.storage.vectors_path.read_bytes() == index_file
    assert changes_file(settings).stat().st_size < len(index_file)
    assert best_file(conn, settings, "red lentils with cumin and onion") == "tomato_soup.md"
    assert_in_step(conn, settings)


def test_the_whole_index_is_written_once_the_changes_pass_their_share(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    run(root, conn, settings)
    write(root / "home" / "tomato_soup.md", "# Lentil stew\n\nRed lentils with cumin and onion.")
    run(root, conn, merging(settings))
    assert changes_file(settings).exists()
    write(root / "notes.txt", "A new line about apricot jam.")

    report = run(root, conn, merging(settings, percent=1e-6))

    assert (report.saves, report.merges) == (1, 1)
    assert not changes_file(settings).exists()
    assert best_file(conn, settings, "red lentils with cumin and onion") == "tomato_soup.md"
    assert_in_step(conn, settings)


def test_a_run_whose_changes_pass_their_share_merges_them_before_it_ends(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    """The run that made the changes writes the whole index, not the next save: that is often
    one small edit, which would pay for it (2.8 MB written for a one-line edit, 2026-12-16)."""
    run(root, conn, settings)
    index_file = settings.storage.vectors_path.read_bytes()
    # One file is far more than the default 5% of this tiny index.
    write(root / "home" / "tomato_soup.md", "# Lentil stew\n\nRed lentils with cumin and onion.")

    report = run(root, conn, settings)

    assert (report.saves, report.merges) == (1, 1)
    assert not changes_file(settings).exists()
    assert settings.storage.vectors_path.read_bytes() != index_file
    assert best_file(conn, settings, "red lentils with cumin and onion") == "tomato_soup.md"
    assert_in_step(conn, settings)


def test_the_whole_index_is_written_once_the_changes_file_is_a_day_old(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    settings = merging(settings)
    run(root, conn, settings, wall_clock=lambda: 0.0)
    write(root / "notes.txt", "A new line about apricot jam.")
    first = run(root, conn, settings, wall_clock=lambda: 3600.0)
    write(root / "notes.txt", "Another line about plum jam.")
    later = run(root, conn, settings, wall_clock=lambda: 3600.0 + 23 * 3600)
    write(root / "notes.txt", "A third line about fig jam.")

    next_day = run(root, conn, settings, wall_clock=lambda: 3600.0 + 25 * 3600)

    assert (first.merges, later.merges, next_day.merges) == (0, 0, 1)
    assert not changes_file(settings).exists()
    assert_in_step(conn, settings)


def test_a_save_cut_short_by_a_crash_is_done_again(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    """The power went off while a save was appending: the record cut short is ignored, the file
    whose vectors it held is embedded again, and the next append cuts the broken end off."""
    settings = merging(settings)
    run(root, conn, settings)
    write(root / "home" / "tomato_soup.md", "# Lentil stew\n\nRed lentils with cumin and onion.")
    run(root, conn, settings)
    with changes_file(settings).open("r+b") as file:
        file.truncate(changes_file(settings).stat().st_size - 10)

    report = run(root, conn, settings)

    assert (report.repaired, report.embedded, report.merges) == (1, 1, 0)
    replayed = delta.open_index(settings.storage.vectors_path, dims=DIMS)[1]
    assert replayed.end == replayed.size  # the broken end is gone
    assert best_file(conn, settings, "red lentils with cumin and onion") == "tomato_soup.md"
    assert_in_step(conn, settings)


def test_a_changes_file_that_cant_be_read_is_dropped_and_its_files_embedded_again(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    run(root, conn, settings)
    write(root / "home" / "tomato_soup.md", "# Lentil stew\n\nRed lentils with cumin and onion.")
    run(root, conn, merging(settings))
    changes_file(settings).write_bytes(b"not a changes file at all, but long enough to look")

    report = run(root, conn, settings)

    assert (report.repaired, report.embedded, report.merges) == (1, 1, 1)
    assert not changes_file(settings).exists()
    assert_in_step(conn, settings)


def test_a_new_model_drops_the_changes_of_the_old_one(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    """Old vectors must never be replayed on top of the new model's."""
    run(root, conn, settings)
    write(root / "notes.txt", "A new line about apricot jam.")
    run(root, conn, merging(settings))
    assert changes_file(settings).exists()

    report = run(root, conn, settings, RecordingEmbedder(revision="another"))

    assert (report.embedded, report.merges) == (4, 1)
    assert not changes_file(settings).exists()
    assert_in_step(conn, settings)


def test_a_temporary_index_file_left_by_a_crash_is_deleted(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    """Found by the kill tests: a crash in the middle of writing the whole index leaves its
    temporary file, as big as the index, and a later run that only appends never replaced it."""
    run(root, conn, settings)
    leftover = vectors.temporary_of(settings.storage.vectors_path)
    leftover.write_bytes(b"half of a whole index")

    run(root, conn, settings)

    assert not leftover.exists()


# --- a changed file's unchanged chunks keep their vectors (ADR-017) ------------------------------

ADDED = "\n\nParagraph 7 was added later: a short summary that ties every topic of the notes."


def texts_of(conn: sqlite3.Connection, path: Path) -> list[str]:
    rows = conn.execute(
        "SELECT chunks.text, chunks.text_zlib FROM chunks"
        " JOIN files ON files.content_id = chunks.content_id"
        " WHERE files.path = ? ORDER BY chunks.ordinal",
        (str(path),),
    )
    return [chunk_text.unpack(text, packed) for text, packed in rows]


def kept_positions(old: Sequence[str], new: Sequence[str]) -> list[int]:
    """Positions in ``new`` whose text ``old`` had: the first chunk only from the old first."""
    return [i for i, text in enumerate(new) if (text == old[0] if i == 0 else text in old[1:])]


def test_an_edited_file_embeds_only_its_changed_chunks(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    run(root, conn, settings)
    path = root / "study" / "long_notes.txt"
    old_texts = texts_of(conn, path)
    old_vectors = saved_index(settings).vectors(chunk_ids_of(conn, path))
    write(path, LONG_NOTES + ADDED)
    embedder = RecordingEmbedder()

    report = run(root, conn, settings, embedder)

    new_ids, new_texts = chunk_ids_of(conn, path), texts_of(conn, path)
    kept = kept_positions(old_texts, new_texts)
    assert 0 in kept and 2 <= len(kept) < len(new_texts)  # the start kept, the end changed
    assert report.reused == len(kept)
    assert (report.embedded, report.chunks) == (1, len(new_texts) - len(kept))
    changed = [text for i, text in enumerate(new_texts) if i not in kept]
    assert [passage.text for passage in embedder.calls[0]] == changed
    index = saved_index(settings)
    for i in kept:
        old = old_vectors[old_texts.index(new_texts[i])]
        np.testing.assert_allclose(index.vectors([new_ids[i]])[0], old, atol=1e-3)
    assert title_path(conn, path) == str(path)
    assert best_file(conn, settings, "a summary that ties every topic") == "long_notes.txt"
    assert_in_step(conn, settings)


def test_an_edited_copy_embeds_its_first_chunk_again_with_its_own_name(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    copy = write(root / "backup" / "long_notes.txt", LONG_NOTES)
    run(root, conn, settings)
    original = root / "study" / "long_notes.txt"
    named = title_path(conn, original)  # the shared first chunk carries one copy's name
    edited, unedited = (copy, original) if named == str(original) else (original, copy)
    write(edited, LONG_NOTES + ADDED)
    embedder = RecordingEmbedder()

    report = run(root, conn, settings, embedder)

    first = embedder.calls[0][0]
    assert first.text == texts_of(conn, edited)[0]
    assert first.title is not None and edited.parent.name in first.title
    kept = kept_positions(texts_of(conn, unedited), texts_of(conn, edited))
    assert 0 in kept and report.reused == len(kept) - 1  # all but the first
    assert report.reused >= 1
    assert title_path(conn, edited) == str(edited)
    assert_in_step(conn, settings)


def test_a_file_edited_before_its_first_embedding_is_embedded_whole(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    # The old chunks have no vectors yet (the model broke on the file): nothing to copy.
    path = root / "study" / "long_notes.txt"
    with pytest.raises(RuntimeError):
        run(root, conn, settings, RecordingEmbedder(fail_on="Paragraph 1 of the study notes"))
    write(path, LONG_NOTES + ADDED)
    embedder = RecordingEmbedder()

    report = run(root, conn, settings, embedder)

    assert report.reused == 0
    assert [passage.text for passage in embedder.call_for("Paragraph 1")] == texts_of(conn, path)
    assert_in_step(conn, settings)


def test_a_file_left_pending_with_saved_vectors_embeds_only_its_first_chunk(
    root: Path, conn: sqlite3.Connection, settings: Settings
) -> None:
    # A run cut short after a save, before its files were marked: their vectors are saved. Only
    # the first chunk's may carry another file's name, so only it is embedded again.
    run(root, conn, settings)
    path = root / "study" / "long_notes.txt"
    content_id = conn.execute("SELECT content_id FROM files WHERE path = ?", (str(path),))
    catalog.mark_pending(conn, [content_id.fetchone()[0]])
    embedder = RecordingEmbedder()

    report = run(root, conn, settings, embedder)

    assert [len(call) for call in embedder.calls] == [1]
    first = embedder.calls[0][0]
    assert first.text == texts_of(conn, path)[0] and first.title is not None
    assert (report.embedded, report.chunks, report.reused) == (1, 1, 0)
    assert_in_step(conn, settings)
