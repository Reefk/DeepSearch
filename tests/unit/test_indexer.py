"""Background indexing (api/indexer.py): FakeEmbedder, real files, a real database.

Runs are made slow or stoppable with a ``GatedEmbedder`` that waits for the test to let it go, so
nothing here depends on how fast the machine is.
"""

import queue
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path

import pytest

from deepsearch import __version__
from deepsearch.api.indexer import UNEXPECTED, Indexer, Progress
from deepsearch.core.config import (
    ChunkingSettings,
    IndexSettings,
    Settings,
    StorageSettings,
    VectorIndexSettings,
)
from deepsearch.ingest.pipeline import IndexReport
from deepsearch.ingest.worker import (
    CHECK,
    DETACH,
    JOBS,
    STOP,
    STOPPED_MESSAGE,
    Message,
    summary,
)
from deepsearch.models.embedder import Embedder, Passage, Vectors
from deepsearch.models.fake import FakeEmbedder
from deepsearch.models.registry import ModelError
from deepsearch.store import reading
from deepsearch.store.db import connect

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
        # A worker ends after its run, as before ADR-023 step 5; the wait for the next run has
        # tests of its own (with worker_idle_minutes set).
        index=IndexSettings(roots=[docs], worker_idle_minutes=0),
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
    assert progress.message == "Indexing failed unexpectedly; see the crash log."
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


def test_a_run_of_another_process_shows_in_the_background_and_one_more_run_follows(
    make_indexer: Callable[..., Indexer], settings: Settings
) -> None:
    from deepsearch.store.run_lock import run_lock

    indexer = make_indexer()
    with run_lock(settings.storage.db_path):  # `deepsearch index`, or a worker left to finish
        assert indexer.start() is False
        assert indexer.progress().state == "background"
        assert indexer.progress().active
        assert indexer.running
    # It ended: the folders may have changed meanwhile, so the indexer runs once itself.
    progress = wait_for_end(indexer)

    assert progress.state == "done"
    assert progress.checked == 3


def test_stop_asks_a_run_of_another_process_to_stop_with_the_stop_file(
    make_indexer: Callable[..., Indexer], settings: Settings
) -> None:
    from deepsearch.store.run_lock import run_lock, stop_requested

    indexer = make_indexer()
    db_path = settings.storage.db_path
    with run_lock(db_path):
        assert indexer.stop() is False  # don't wait
        assert stop_requested(db_path)
        assert indexer.progress().state == "stopping"
    assert indexer.progress().state == "stopped"
    assert not indexer.progress().active


def old_worker(db_path: Path, version: str, *, obeys: bool = True) -> threading.Thread:
    """A worker of ``version`` left to finish by an earlier app; it ends when asked to stop."""
    from deepsearch.store import run_lock

    holds = threading.Event()

    def work() -> None:
        with run_lock.worker_lock(db_path, version), run_lock.run_lock(db_path):
            holds.set()
            deadline = time.monotonic() + (10 if obeys else 1)
            while time.monotonic() < deadline:
                if obeys and run_lock.stop_requested(db_path):
                    return
                time.sleep(0.02)

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    assert holds.wait(5)
    return thread


@pytest.mark.parametrize("version", ["", "0.9.0"])  # none written: up to v0.11.1
def test_a_worker_of_an_older_version_is_replaced(
    make_indexer: Callable[..., Indexer], settings: Settings, version: str
) -> None:
    old = old_worker(settings.storage.db_path, version)
    indexer = make_indexer()

    assert indexer.start(again=False)  # the check when the app opens; nothing looks at progress
    wait_until(lambda: not indexer.running, "the run to end")

    assert not old.is_alive()
    assert indexer.progress().state == "done"
    assert indexer.progress().checked == 3


@pytest.mark.parametrize("version", [__version__, "999.0.0"])
def test_a_worker_of_this_version_or_a_newer_one_is_left_to_finish(
    make_indexer: Callable[..., Indexer], settings: Settings, version: str
) -> None:
    from deepsearch.store.run_lock import stop_requested

    old = old_worker(settings.storage.db_path, version, obeys=False)
    indexer = make_indexer()

    assert indexer.start(again=False) is False
    assert indexer.progress().state == "background"
    assert not stop_requested(settings.storage.db_path)
    old.join(5)


def test_stop_while_an_older_worker_is_replaced_starts_no_run(
    make_indexer: Callable[..., Indexer], settings: Settings
) -> None:
    old = old_worker(settings.storage.db_path, "0.9.0", obeys=False)
    indexer = make_indexer()
    indexer.start(again=False)

    assert indexer.stop(0.1) is False  # the old one is still at its file
    assert indexer.progress().state == "stopping"
    assert indexer.stop(5)

    old.join(5)
    assert not old.is_alive()
    assert indexer.progress().state == "stopped"
    assert indexer.progress().checked == 0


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


def test_summary_counts_a_rename_once() -> None:
    """A rename removes the old path: it says "renamed", not also "removed"."""
    report = IndexReport(found=10, deleted=3, retitled=1)

    assert summary(report) == "Up to date: 10 files checked, 1 renamed or moved, 2 removed."


# --- the worker, as the indexer sees it ----------------------------------------------------------


class ScriptedWorker:
    """A worker that says what the test tells it and ends when the test says so."""

    def __init__(self) -> None:
        self.said: queue.Queue[Message | None] = queue.Queue()
        self.heard: list[str] = []
        self.killed = False
        self.stops_when_asked = True

    def messages(self) -> Iterator[Message]:
        while (message := self.said.get(timeout=DEADLINE)) is not None:
            yield message

    def send(self, command: str) -> None:
        self.heard.append(command)
        if command == STOP and self.stops_when_asked:
            self.said.put({"type": "stopped"})
            self.said.put(None)

    def wait(self, timeout: float | None) -> bool:
        return True

    def kill(self) -> None:
        self.killed = True
        self.said.put(None)  # a killed process says nothing more


def scripted(settings: Settings, made: list[Indexer]) -> tuple[Indexer, list[ScriptedWorker]]:
    workers: list[ScriptedWorker] = []

    def start() -> ScriptedWorker:
        workers.append(ScriptedWorker())
        return workers[-1]

    indexer = Indexer(settings=lambda: settings, start_worker=start)
    made.append(indexer)
    return indexer, workers


def test_progress_comes_through_the_pipe(settings: Settings, made: list[Indexer]) -> None:
    indexer, workers = scripted(settings, made)
    indexer.start()
    wait_until(lambda: bool(workers), "the worker to start")

    workers[0].said.put(
        {
            "type": "progress",
            "checked": 5,
            "read": 3,
            "embedded": 1,
            "left_to_embed": 2,
            "failed": 0,
            "scanned": 4,
            "current": "א.txt",
        }
    )
    wait_until(lambda: indexer.progress().checked == 5, "the progress")

    assert indexer.progress() == Progress(
        state="running", checked=5, read=3, embedded=1, left_to_embed=2, scanned=4, current="א.txt"
    )
    workers[0].said.put({"type": "done", "summary": "Up to date.", "checked": 5, "read": 3,
                         "embedded": 3, "failed": 0})  # fmt: skip
    workers[0].said.put(None)
    done = wait_for_end(indexer)
    assert (done.state, done.message, done.embedded) == ("done", "Up to date.", 3)


def test_a_pause_on_battery_shows_until_the_worker_goes_on(
    settings: Settings, made: list[Indexer]
) -> None:
    indexer, workers = scripted(settings, made)
    indexer.start()
    wait_until(lambda: bool(workers), "the worker to start")

    workers[0].said.put({"type": "paused"})
    wait_until(lambda: indexer.progress().paused, "the pause")
    assert indexer.progress().state == "running"  # the page keeps asking

    workers[0].said.put({"type": "resumed"})
    wait_until(lambda: not indexer.progress().paused, "the run to go on")
    workers[0].said.put({"type": "done", "summary": "Up to date.", "checked": 1, "read": 1,
                         "embedded": 1, "failed": 0})  # fmt: skip
    workers[0].said.put(None)
    assert wait_for_end(indexer).state == "done"


def test_a_worker_that_ends_without_a_word_is_a_plain_failure(
    settings: Settings, made: list[Indexer]
) -> None:
    """A crash in the worker: search goes on, and the page says what happened."""
    indexer, workers = scripted(settings, made)
    indexer.start()
    wait_until(lambda: bool(workers), "the worker to start")

    workers[0].said.put(None)
    progress = wait_for_end(indexer)

    assert progress.state == "failed"
    assert progress.message == UNEXPECTED


def test_a_worker_that_does_not_stop_in_time_is_ended(
    settings: Settings, made: list[Indexer]
) -> None:
    indexer, workers = scripted(settings, made)
    indexer.start()
    wait_until(lambda: bool(workers), "the worker to start")
    workers[0].stops_when_asked = False  # stuck in one huge file

    assert indexer.stop(0.2) is True

    assert workers[0].heard == [CHECK, STOP]
    assert workers[0].killed
    progress = indexer.progress()
    assert (progress.state, progress.message) == ("stopped", STOPPED_MESSAGE)


def test_a_worker_ended_by_the_app_is_no_mark_against_its_file(
    settings: Settings, made: list[Indexer]
) -> None:
    conn = connect(settings.storage.db_path)
    reading.start(conn, "/slow.pdf", "1 2")
    indexer, workers = scripted(settings, made)
    indexer.start()
    wait_until(lambda: bool(workers), "the worker to start")
    workers[0].stops_when_asked = False

    indexer.stop(0.2)

    assert workers[0].killed
    assert reading.deaths(conn, "/slow.pdf", "1 2") == 0
    conn.close()


def test_a_detached_worker_is_let_be(settings: Settings, made: list[Indexer]) -> None:
    """Quit, and let it finish: the app's last stop doesn't stop it, and no new run starts."""
    indexer, workers = scripted(settings, made)
    indexer.start()
    wait_until(lambda: bool(workers), "the worker to start")

    assert indexer.detach() is True
    assert indexer.stop(1) is True

    wait_until(lambda: workers[0].heard == [CHECK, DETACH], "the worker to hear it")
    assert not workers[0].killed
    assert indexer.start() is False
    workers[0].said.put(None)


def test_a_worker_let_go_while_it_starts_hears_it_first(
    settings: Settings, made: list[Indexer]
) -> None:
    started = threading.Event()
    go_on = threading.Event()
    workers: list[ScriptedWorker] = []

    def slow_start() -> ScriptedWorker:
        started.set()
        go_on.wait(DEADLINE)
        workers.append(ScriptedWorker())
        return workers[-1]

    indexer = Indexer(settings=lambda: settings, start_worker=slow_start)
    made.append(indexer)
    indexer.start()
    started.wait(DEADLINE)

    assert indexer.detach() is True  # the user quits while the worker starts
    go_on.set()
    wait_until(
        lambda: bool(workers) and workers[0].heard == [CHECK, DETACH], "the worker to hear it"
    )
    workers[0].said.put(None)


def test_detach_without_a_run_does_nothing(make_indexer: Callable[..., Indexer]) -> None:
    assert make_indexer().detach() is False


def test_a_worker_that_cannot_start_is_a_plain_failure(
    settings: Settings, made: list[Indexer]
) -> None:
    def cannot() -> ScriptedWorker:
        raise OSError("no python")

    indexer = Indexer(settings=lambda: settings, start_worker=cannot)
    made.append(indexer)
    indexer.start()
    progress = wait_for_end(indexer)

    assert (progress.state, progress.message) == ("failed", "Indexing couldn't start: no python")


def test_a_check_during_a_run_queues_no_second_run(settings: Settings, made: list[Indexer]) -> None:
    """A scheduled check while a run goes on: that run checks everything already."""
    indexer, workers = scripted(settings, made)
    indexer.start()
    wait_until(lambda: bool(workers), "the worker to start")

    assert indexer.start(again=False) is False
    workers[0].said.put({"type": "done", "summary": "Up to date."})
    workers[0].said.put(None)
    wait_for_end(indexer)

    assert len(workers) == 1


def test_a_folder_change_during_a_check_still_queues_a_run(
    settings: Settings, made: list[Indexer]
) -> None:
    indexer, workers = scripted(settings, made)
    indexer.start(again=False)  # the check
    wait_until(lambda: bool(workers), "the worker to start")

    assert indexer.start() is False  # a folder added meanwhile
    workers[0].said.put({"type": "done", "summary": "Up to date."})
    workers[0].said.put(None)
    wait_until(lambda: len(workers) == 2, "the run that follows")
    workers[1].said.put({"type": "done", "summary": "Up to date."})
    workers[1].said.put(None)
    wait_for_end(indexer)


# --- the worker waits between runs (ADR-023 step 5) ----------------------------------------------


class WaitingWorker(ScriptedWorker):
    """A worker that stays after its run until it is told to stop (or ``end`` is called)."""

    def __init__(self) -> None:
        super().__init__()
        self.ended = threading.Event()

    def send(self, command: str) -> None:
        super().send(command)
        if command == STOP:
            self.ended.set()

    def end(self) -> None:
        self.ended.set()
        self.said.put(None)

    def wait(self, timeout: float | None) -> bool:
        return self.ended.wait(timeout)


def waiting(settings: Settings, made: list[Indexer]) -> tuple[Indexer, list[WaitingWorker]]:
    workers: list[WaitingWorker] = []

    def start() -> WaitingWorker:
        workers.append(WaitingWorker())
        return workers[-1]

    indexer = Indexer(settings=lambda: settings, start_worker=start)
    made.append(indexer)
    return indexer, workers


def finish_run(indexer: Indexer, worker: ScriptedWorker, runs: int) -> None:
    wait_until(lambda: worker.heard.count(CHECK) + worker.heard.count(JOBS) == runs, "the run")
    worker.said.put({"type": "done", "summary": "Up to date."})
    wait_for_end(indexer)


def test_a_worker_done_with_its_run_does_the_next_one(
    settings: Settings, made: list[Indexer]
) -> None:
    indexer, workers = waiting(settings, made)
    indexer.start()
    wait_until(lambda: bool(workers), "the worker to start")
    finish_run(indexer, workers[0], 1)

    assert not indexer.running  # its waiting worker is no run
    assert indexer.progress().state == "done"
    indexer.start(only_queued=True)
    finish_run(indexer, workers[0], 2)

    assert len(workers) == 1
    assert workers[0].heard == [CHECK, JOBS]


def test_a_worker_that_ended_while_waiting_is_replaced(
    settings: Settings, made: list[Indexer]
) -> None:
    indexer, workers = waiting(settings, made)
    indexer.start()
    wait_until(lambda: bool(workers), "the worker to start")
    finish_run(indexer, workers[0], 1)
    workers[0].end()  # its idle time is over

    indexer.start()
    wait_until(lambda: len(workers) == 2, "a new worker")
    finish_run(indexer, workers[1], 1)

    assert workers[1].heard == [CHECK]


def test_stop_ends_a_waiting_worker(settings: Settings, made: list[Indexer]) -> None:
    indexer, workers = waiting(settings, made)
    indexer.start()
    wait_until(lambda: bool(workers), "the worker to start")
    finish_run(indexer, workers[0], 1)

    assert indexer.stop(5)

    assert workers[0].heard == [CHECK, STOP]


@pytest.mark.parametrize(
    ("asked", "next_run"),
    [((True,), JOBS), ((True, False), CHECK), ((False, True), CHECK)],
)
def test_a_check_asked_during_a_run_covers_the_queued_files(
    settings: Settings, made: list[Indexer], asked: tuple[bool, ...], next_run: str
) -> None:
    """Runs asked for during a run make one run after it: a check if any was a check."""
    indexer, workers = waiting(settings, made)
    indexer.start()
    wait_until(lambda: bool(workers), "the worker to start")
    for only_queued in asked:
        indexer.start(only_queued=only_queued)
    workers[0].said.put({"type": "done", "summary": "Up to date."})

    finish_run(indexer, workers[0], 2)

    assert workers[0].heard == [CHECK, next_run]


def test_the_indexer_s_own_waiting_worker_is_not_another_run(
    make_indexer: Callable[..., Indexer], settings: Settings, docs: Path
) -> None:
    """The waiting worker holds the worker lock; the page still says done, not "background",
    and the next run reuses it, model and all."""
    index = settings.index.model_copy(update={"worker_idle_minutes": 1})
    waits = settings.model_copy(update={"index": index})
    loads: list[int] = []

    def counted() -> Embedder:
        loads.append(1)
        return FakeEmbedder(DIMS)

    indexer = make_indexer(counted, waits)
    indexer.start()
    assert wait_for_end(indexer).state == "done"

    assert not indexer.running
    assert indexer.progress().state == "done"
    (docs / "later.txt").write_text("Saved again a minute later.", encoding="utf-8")
    assert indexer.start() is True
    progress = wait_for_end(indexer)

    assert (progress.state, progress.read) == ("done", 1)
    assert loads == [1]


# --- a first run: the model downloads first (Phase 9, ADR-025) ----------------------------------


def test_a_run_waits_for_the_model_then_indexes(settings: Settings, made: list[Indexer]) -> None:
    arrived = threading.Event()
    asked: list[bool] = []

    def wait_for_model(should_stop: Callable[[], bool]) -> str | None:
        asked.append(should_stop())
        arrived.wait(DEADLINE)
        return None

    indexer = Indexer(
        settings=lambda: settings,
        embedder=lambda: FakeEmbedder(DIMS),
        wait_for_model=wait_for_model,
    )
    made.append(indexer)

    indexer.start()
    wait_until(lambda: asked == [False], "the run to wait for the model")
    assert indexer.progress().checked == 0
    arrived.set()

    assert wait_for_end(indexer).embedded == 3


def test_a_model_that_cannot_be_downloaded_fails_the_run_with_the_reason(
    settings: Settings, made: list[Indexer]
) -> None:
    indexer = Indexer(
        settings=lambda: settings,
        embedder=lambda: FakeEmbedder(DIMS),
        wait_for_model=lambda should_stop: "The download of the search model stopped moving.",
    )
    made.append(indexer)

    indexer.start()

    progress = wait_for_end(indexer)
    assert progress.state == "failed"
    assert progress.message == "The download of the search model stopped moving."
    assert not settings.storage.db_path.exists()


def test_stop_while_waiting_for_the_model_stops_the_run(
    settings: Settings, made: list[Indexer]
) -> None:
    def wait_for_model(should_stop: Callable[[], bool]) -> str | None:
        wait_until(should_stop, "the stop")
        return None

    indexer = Indexer(
        settings=lambda: settings,
        embedder=lambda: FakeEmbedder(DIMS),
        wait_for_model=wait_for_model,
    )
    made.append(indexer)
    indexer.start()

    assert indexer.stop(DEADLINE) is True
    assert indexer.progress().state == "stopped"
    assert not settings.storage.db_path.exists()
