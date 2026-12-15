"""Background indexing (api/indexer.py): FakeEmbedder, real files, a real database.

Runs are made slow or stoppable with a ``GatedEmbedder`` that waits for the test to let it go, so
nothing here depends on how fast the machine is.
"""

import threading
import time
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path

import pytest

from deepsearch.api.indexer import Indexer, Progress, summary
from deepsearch.core.config import (
    ChunkingSettings,
    IndexSettings,
    Settings,
    StorageSettings,
    VectorIndexSettings,
)
from deepsearch.ingest.pipeline import IndexReport
from deepsearch.models.embedder import Embedder, Passage, Vectors
from deepsearch.models.fake import FakeEmbedder
from deepsearch.models.registry import ModelError

DIMS = 64
DEADLINE = 30.0


class GatedEmbedder(FakeEmbedder):
    """A FakeEmbedder whose document calls wait until the test opens the gate."""

    def __init__(self, gate: threading.Event) -> None:
        super().__init__(DIMS)
        self.gate = gate
        self.entered = threading.Event()

    def embed_documents(self, passages: Sequence[Passage]) -> Vectors:
        self.entered.set()
        if not self.gate.wait(DEADLINE):
            raise RuntimeError("the test never opened the gate")
        return super().embed_documents(passages)


def wait_until(condition: Callable[[], bool], what: str) -> None:
    deadline = time.monotonic() + DEADLINE
    while not condition():
        if time.monotonic() > deadline:
            pytest.fail(f"timed out waiting for {what}")
        time.sleep(0.05)


def wait_for_end(indexer: Indexer) -> Progress:
    wait_until(lambda: not indexer.progress().active, "the run to end")
    wait_until(lambda: not indexer.running, "the thread to exit")
    return indexer.progress()


@pytest.fixture
def docs(tmp_path: Path) -> Path:
    folder = tmp_path / "מסמכים"
    folder.mkdir()
    (folder / "soup.txt").write_text("Simmer tomatoes with basil.", encoding="utf-8")
    (folder / "notes.txt").write_text("Meeting notes about the budget.", encoding="utf-8")
    (folder / "שלום.txt").write_text("שלום עולם, זה מסמך קטן.", encoding="utf-8")
    return folder


@pytest.fixture
def settings(tmp_path: Path, docs: Path) -> Settings:
    data = tmp_path / "data"
    return Settings(
        index=IndexSettings(roots=[docs]),
        storage=StorageSettings(db_path=data / "index.db", vectors_path=data / "vectors.usearch"),
        chunking=ChunkingSettings(max_tokens=64, overlap_tokens=8),
        vector_index=VectorIndexSettings(kind="exact"),
    )


@pytest.fixture
def made() -> list[Indexer]:
    return []


@pytest.fixture
def make_indexer(made: list[Indexer], settings: Settings) -> Iterator[Callable[..., Indexer]]:
    """Builds indexers; every one is stopped at the end of the test."""

    def make(
        embedder: Callable[[], Embedder] | None = None, current: Settings | None = None
    ) -> Indexer:
        use = current if current is not None else settings
        indexer = Indexer(settings=lambda: use, embedder=embedder or (lambda: FakeEmbedder(DIMS)))
        made.append(indexer)
        return indexer

    yield make
    for indexer in made:
        indexer.stop(10)


def test_a_new_indexer_is_idle(make_indexer: Callable[..., Indexer]) -> None:
    indexer = make_indexer()

    assert indexer.progress() == Progress()
    assert not indexer.running
    assert not indexer.progress().active


def test_a_run_indexes_the_folder_in_the_background(
    make_indexer: Callable[..., Indexer], settings: Settings
) -> None:
    indexer = make_indexer()

    assert indexer.start() is True
    progress = wait_for_end(indexer)

    assert progress.state == "done"
    assert progress.checked == 3
    assert progress.embedded == 3
    assert progress.failed == 0
    assert progress.message.startswith("Up to date: 3 files checked, 3 new or changed")
    assert progress.finished_at is not None
    assert settings.storage.db_path.exists()


def test_a_second_run_finds_nothing_new(make_indexer: Callable[..., Indexer]) -> None:
    indexer = make_indexer()
    indexer.start()
    wait_for_end(indexer)

    assert indexer.start() is True
    progress = wait_for_end(indexer)

    assert progress.state == "done"
    assert progress.checked == 3
    assert progress.embedded == 0
    assert progress.message == "Up to date: 3 files checked."


def test_start_while_running_returns_false_and_queues_one_more_run(
    make_indexer: Callable[..., Indexer],
) -> None:
    gate = threading.Event()
    embedders: list[GatedEmbedder] = []

    def factory() -> Embedder:
        embedder = GatedEmbedder(gate)
        embedders.append(embedder)
        return embedder

    indexer = make_indexer(factory)
    assert indexer.start() is True
    wait_until(lambda: bool(embedders) and embedders[0].entered.is_set(), "the run to start")

    assert indexer.start() is False
    assert indexer.start() is False  # asking twice still queues just one more run
    assert indexer.progress().state == "running"
    gate.set()
    progress = wait_for_end(indexer)

    assert progress.state == "done"
    assert len(embedders) == 2


def test_progress_shows_files_while_the_run_goes(make_indexer: Callable[..., Indexer]) -> None:
    gate = threading.Event()
    embedder = GatedEmbedder(gate)
    indexer = make_indexer(lambda: embedder)

    indexer.start()
    wait_until(embedder.entered.is_set, "the run to start")
    running = indexer.progress()
    gate.set()
    wait_for_end(indexer)

    assert running.state == "running"
    assert running.active
    assert running.finished_at is None


def test_stop_ends_a_run_with_the_stopped_state(
    make_indexer: Callable[..., Indexer], settings: Settings
) -> None:
    gate = threading.Event()
    embedder = GatedEmbedder(gate)
    indexer = make_indexer(lambda: embedder)
    indexer.start()
    wait_until(embedder.entered.is_set, "the run to start")

    assert indexer.stop() is False  # not waiting: the run is still on its first file
    assert indexer.progress().state == "stopping"
    assert indexer.progress().active
    gate.set()
    progress = wait_for_end(indexer)

    assert progress.state == "stopped"
    assert progress.message.startswith("Stopped")
    assert progress.embedded < progress.checked  # stopped during the embedding pass
    assert progress.current == ""


def test_stop_can_wait_for_the_run_to_end(make_indexer: Callable[..., Indexer]) -> None:
    gate = threading.Event()
    embedder = GatedEmbedder(gate)
    indexer = make_indexer(lambda: embedder)
    indexer.start()
    wait_until(embedder.entered.is_set, "the run to start")
    opener = threading.Timer(0.2, gate.set)
    opener.start()

    ended = indexer.stop(DEADLINE)
    opener.join()

    assert ended is True
    assert not indexer.running
    assert indexer.progress().state == "stopped"


def test_stop_cancels_the_queued_run(make_indexer: Callable[..., Indexer]) -> None:
    gate = threading.Event()
    embedders: list[GatedEmbedder] = []

    def factory() -> Embedder:
        embedders.append(GatedEmbedder(gate))
        return embedders[-1]

    indexer = make_indexer(factory)
    indexer.start()
    wait_until(lambda: bool(embedders) and embedders[0].entered.is_set(), "the run to start")
    indexer.start()  # queues one more
    indexer.stop()
    gate.set()
    progress = wait_for_end(indexer)

    assert progress.state == "stopped"
    assert len(embedders) == 1


def test_stop_without_a_run_is_fine(make_indexer: Callable[..., Indexer]) -> None:
    indexer = make_indexer()

    assert indexer.stop() is True
    assert indexer.stop(1) is True
    assert indexer.progress().state == "idle"


def test_a_model_that_cannot_load_gives_a_failed_state_and_the_indexer_can_retry(
    make_indexer: Callable[..., Indexer],
) -> None:
    calls: list[int] = []

    def factory() -> Embedder:
        calls.append(1)
        if len(calls) == 1:
            raise ModelError("The model isn't downloaded yet.")
        return FakeEmbedder(DIMS)

    indexer = make_indexer(factory)
    indexer.start()
    failed = wait_for_end(indexer)

    assert failed.state == "failed"
    assert failed.message == "Indexing couldn't start: The model isn't downloaded yet."
    assert failed.finished_at is not None

    assert indexer.start() is True
    done = wait_for_end(indexer)

    assert done.state == "done"
    assert done.embedded == 3


def test_an_unexpected_error_gives_a_failed_state_with_a_plain_message(
    make_indexer: Callable[..., Indexer],
) -> None:
    class BrokenEmbedder(FakeEmbedder):
        def embed_documents(self, passages: Sequence[Passage]) -> Vectors:
            raise RuntimeError("the model broke")

    indexer = make_indexer(lambda: BrokenEmbedder(DIMS))
    indexer.start()
    progress = wait_for_end(indexer)

    assert progress.state == "failed"
    assert progress.message == "Indexing failed unexpectedly; see the log."
    assert indexer.start() is True  # and it can run again


def test_a_folder_that_does_not_exist_is_reported_not_fatal(
    make_indexer: Callable[..., Indexer], settings: Settings, tmp_path: Path
) -> None:
    missing = settings.model_copy(update={"index": IndexSettings(roots=[tmp_path / "nowhere"])})
    indexer = make_indexer(current=missing)

    indexer.start()
    progress = wait_for_end(indexer)

    assert progress.state == "done"
    assert "couldn't be reached" in progress.message


def test_a_run_holding_the_index_lock_makes_a_new_run_fail_plainly(
    make_indexer: Callable[..., Indexer], settings: Settings
) -> None:
    from deepsearch.store.run_lock import run_lock

    indexer = make_indexer()
    with run_lock(settings.storage.db_path):
        indexer.start()
        progress = wait_for_end(indexer)

    assert progress.state == "failed"
    assert progress.message.startswith("Indexing failed:")
    assert "wait for it to finish" in progress.message
    assert indexer.start() is True  # the lock is free now
    assert wait_for_end(indexer).state == "done"


def test_each_run_reads_the_current_settings(
    make_indexer: Callable[..., Indexer], settings: Settings, docs: Path, tmp_path: Path
) -> None:
    current = [settings]
    indexer = Indexer(settings=lambda: current[0], embedder=lambda: FakeEmbedder(DIMS))
    try:
        indexer.start()
        assert wait_for_end(indexer).checked == 3

        other = tmp_path / "other"
        other.mkdir()
        (other / "one.txt").write_text("Only one file here.", encoding="utf-8")
        current[0] = settings.model_copy(update={"index": IndexSettings(roots=[other])})
        indexer.start()
        progress = wait_for_end(indexer)

        assert progress.state == "done"
        assert progress.checked == 1
        assert "3 removed" in progress.message  # files of the folder that left the list
    finally:
        indexer.stop(10)


# --- summary -----------------------------------------------------------------------------------


def test_summary_of_a_run_with_nothing_new() -> None:
    assert summary(IndexReport(found=1200)) == "Up to date: 1,200 files checked."


def test_summary_lists_what_happened() -> None:
    report = IndexReport(found=10, embedded=4, deleted=2, failed=1, missing_roots=[Path("x")])

    text = summary(report)

    assert text == (
        "Up to date: 10 files checked, 4 new or changed, 2 removed, 1 couldn't be read, "
        "1 folder(s) couldn't be reached."
    )
