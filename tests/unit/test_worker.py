"""The indexing worker's code (ingest/worker.py), on this process's threads, with FakeEmbedder:
what it says through the pipe, what it hears, and when it ends."""

import json
import threading
from collections.abc import Sequence
from pathlib import Path

import pytest

from deepsearch.core.config import (
    ChunkingSettings,
    IndexSettings,
    Settings,
    StorageSettings,
    VectorIndexSettings,
)
from deepsearch.ingest import worker
from deepsearch.ingest.pipeline import IndexReport
from deepsearch.ingest.worker import (
    CHECK,
    DETACH,
    JOBS,
    STOP,
    Control,
    Reporter,
    WorkerThread,
    console_python,
    work,
)
from deepsearch.models.embedder import Embedder, Passage, Vectors
from deepsearch.models.fake import FakeEmbedder
from deepsearch.models.lazy import LazyEmbedder
from deepsearch.models.registry import ModelError
from deepsearch.store import jobs, run_lock
from deepsearch.store.db import connect
from deepsearch.store.jobs import NewJob, Priority

DIMS = 64


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    folder = tmp_path / "מסמכים"
    folder.mkdir()
    (folder / "soup.txt").write_text("Simmer tomatoes with basil.", encoding="utf-8")
    (folder / "שלום.txt").write_text("שלום עולם, זה מסמך קטן.", encoding="utf-8")
    data = tmp_path / "data"
    return Settings(
        index=IndexSettings(roots=[folder]),
        storage=StorageSettings(db_path=data / "index.db", vectors_path=data / "vectors.usearch"),
        chunking=ChunkingSettings(max_tokens=64, overlap_tokens=8),
        vector_index=VectorIndexSettings(kind="exact"),
    )


class Pipe:
    """The worker's output, as the app reads it."""

    def __init__(self) -> None:
        self.lines: list[str] = []

    def write(self, line: str) -> None:
        self.lines.append(line)

    @property
    def messages(self) -> list[dict[str, object]]:
        return [json.loads(line) for line in self.lines]

    @property
    def end(self) -> dict[str, object]:
        return self.messages[-1]


def fake_model() -> Embedder:
    return FakeEmbedder(DIMS)


def run_once_returning(retry_at: list[float | None]) -> object:
    """A stand-in for one indexing run: each call returns the next time a retry is due."""

    def run_once(*args: object) -> tuple[IndexReport, float | None]:
        return IndexReport(found=1), retry_at.pop(0)

    return run_once


# --- what the worker hears -----------------------------------------------------------------------


def test_stop_and_detach_are_heard() -> None:
    control = Control()

    control.heard(DETACH + "\n")
    assert control.detached.is_set()
    assert not control.stop.is_set()

    control.heard(STOP + "\n")
    assert control.stop.is_set()


def test_the_end_of_the_input_stops_a_worker_that_was_not_let_go() -> None:
    """The app is gone without a word (a crash): the worker stops after the current file."""
    control = Control()

    control.heard(None)

    assert control.stop.is_set()


def test_the_end_of_the_input_after_detach_lets_the_worker_go_on() -> None:
    control = Control()
    control.heard(DETACH)

    control.heard(None)  # the app quit

    assert not control.stop.is_set()


def test_other_lines_are_ignored() -> None:
    control = Control()

    control.heard("hello")

    assert not control.stop.is_set()
    assert not control.detached.is_set()


# --- what the worker says ------------------------------------------------------------------------


def test_progress_is_sent_at_most_every_quarter_second() -> None:
    pipe, now = Pipe(), [0.0]
    reporter = Reporter(pipe.write, Control(), clock=lambda: now[0])
    report = IndexReport(found=1)

    reporter.progress(report, "a.txt")
    now[0] = 0.1
    reporter.progress(report, "b.txt")  # too soon
    now[0] = 0.3
    reporter.progress(report, "c.txt")

    assert [m["current"] for m in pipe.messages] == ["a.txt", "c.txt"]


def test_file_names_go_through_the_pipe_as_ascii() -> None:
    """Whatever the code page, the app reads back the same name."""
    pipe = Pipe()

    Reporter(pipe.write, Control()).progress(IndexReport(), "שלום.txt")

    assert pipe.lines[0].isascii()
    assert pipe.end["current"] == "שלום.txt"


def test_nothing_is_sent_once_detached() -> None:
    pipe, control = Pipe(), Control()
    control.heard(DETACH)

    Reporter(pipe.write, control).send({"type": "done"})

    assert pipe.lines == []


def test_a_closed_pipe_is_no_error() -> None:
    def closed(line: str) -> None:
        raise OSError("the pipe is being closed")

    Reporter(closed, Control()).send({"type": "done"})  # no error


# --- a whole worker ------------------------------------------------------------------------------


def test_a_worker_indexes_the_folders_and_ends_with_a_summary(settings: Settings) -> None:
    pipe = Pipe()

    code = work(lambda: settings, fake_model, Control(), pipe.write)

    assert code == 0
    assert pipe.end["type"] == "done"
    assert pipe.end["checked"] == 2
    assert pipe.end["embedded"] == 2
    assert pipe.end["summary"] == "Up to date: 2 files checked, 2 new or changed."
    assert pipe.messages[0]["type"] == "progress"


def test_a_worker_asked_to_stop_says_it_stopped(settings: Settings) -> None:
    pipe, control = Pipe(), Control()
    control.heard(STOP)

    code = work(lambda: settings, fake_model, control, pipe.write)

    assert code == 0
    assert pipe.end == {"type": "stopped"}


def test_a_model_that_cannot_load_ends_the_worker_with_a_plain_message(
    settings: Settings,
) -> None:
    def missing() -> Embedder:
        raise ModelError("The model isn't downloaded.")

    pipe = Pipe()

    code = work(lambda: settings, missing, Control(), pipe.write)

    assert code == 1
    assert pipe.end == {
        "type": "failed",
        "message": "Indexing couldn't start: The model isn't downloaded.",
    }


def test_the_database_is_made_before_the_model_loads(settings: Settings) -> None:
    """Loading the model takes up to a minute: search meanwhile finds an empty index, not none."""
    seen: list[bool] = []

    def model() -> Embedder:
        seen.append(settings.storage.db_path.exists())
        return FakeEmbedder(DIMS)

    work(lambda: settings, model, Control(), Pipe().write)

    assert seen == [True]


def test_a_run_that_finds_nothing_new_never_loads_the_model(settings: Settings) -> None:
    """With a lazy model (ADR-023, step 4) the check at app start costs no model at all."""
    work(lambda: settings, fake_model, Control(), Pipe().write)  # the first indexing
    loads: list[int] = []
    model = FakeEmbedder(DIMS)

    def load() -> Embedder:
        loads.append(1)
        return model

    def lazy_model() -> Embedder:
        return LazyEmbedder(model.spec, DIMS, model.count_tokens, load)

    pipe = Pipe()
    work(lambda: settings, lazy_model, Control(), pipe.write)

    assert pipe.end["type"] == "done"
    assert loads == []


def test_only_one_worker_per_index(settings: Settings) -> None:
    pipe = Pipe()

    with run_lock.worker_lock(settings.storage.db_path):
        code = work(lambda: settings, fake_model, Control(), pipe.write)

    assert code == 1
    assert pipe.end == {"type": "failed", "message": "Another indexing worker is running."}


def test_a_worker_waits_for_a_retry_due_soon_and_runs_again(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A locked file gets another try in 30 s: the worker waits for it, not the user."""
    due: list[float | None] = [100.0 + 30, None]
    monkeypatch.setattr(worker, "_run_once", run_once_returning(due))
    slept: list[float] = []
    pipe = Pipe()

    code = work(
        lambda: settings, fake_model, Control(), pipe.write, clock=lambda: 100.0, sleep=slept.append
    )

    assert code == 0
    assert due == []  # it ran twice
    assert sum(slept) == pytest.approx(30)
    assert pipe.end["type"] == "done"


def test_a_retry_due_later_waits_for_the_next_run(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    due: list[float | None] = [100.0 + worker.LONGEST_RETRY_WAIT + 1]
    monkeypatch.setattr(worker, "_run_once", run_once_returning(due))
    slept: list[float] = []
    pipe = Pipe()

    work(
        lambda: settings, fake_model, Control(), pipe.write, clock=lambda: 100.0, sleep=slept.append
    )

    assert slept == []
    assert pipe.end["type"] == "done"


def test_a_retry_for_a_folder_taken_off_the_list_doesnt_run_forever(settings: Settings) -> None:
    """A locked file waits for its retry, and its folder leaves the list meanwhile: no run can do
    the job, so the worker must end instead of checking every folder again and again."""
    conn = connect(settings.storage.db_path)
    gone = settings.storage.db_path.parent / "removed" / "locked.docx"
    jobs.add(conn, [NewJob(str(gone), Priority.WATCHER, 1)])
    job = jobs.next_job(conn)
    assert job is not None
    jobs.retry_later(conn, job, "locked", clock=lambda: 0.0)  # due long ago
    conn.close()
    control, pipe = Control(), Pipe()
    timer = threading.Timer(20, control.stop.set)  # if the bug is back: ends as "stopped"
    timer.start()

    work(lambda: settings, fake_model, control, pipe.write)

    timer.cancel()
    assert pipe.end["type"] == "done"


def test_the_stop_file_ends_a_wait_for_a_retry(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A worker left to finish has no pipe: a later app stops it with the stop file."""
    monkeypatch.setattr(worker, "_run_once", run_once_returning([100.0 + 60]))

    def sleep(seconds: float) -> None:
        run_lock.request_stop(settings.storage.db_path)

    pipe = Pipe()

    code = work(
        lambda: settings, fake_model, Control(), pipe.write, clock=lambda: 100.0, sleep=sleep
    )

    assert code == 0
    assert pipe.end == {"type": "stopped"}


def test_the_stop_file_stops_a_run(settings: Settings) -> None:
    run_lock.request_stop(settings.storage.db_path)  # asked before: an earlier run's request
    pipe = Pipe()

    work(lambda: settings, fake_model, Control(), pipe.write)

    assert pipe.end["type"] == "done"  # a run forgets a request made before it started


def no_idle(settings: Settings) -> Settings:
    """The worker ends right after its run, instead of waiting for the next one."""
    index = settings.index.model_copy(update={"worker_idle_minutes": 0})
    return settings.model_copy(update={"index": index})


def test_a_worker_thread_speaks_like_a_process(settings: Settings) -> None:
    settings = no_idle(settings)
    thread = WorkerThread(lambda: settings, fake_model)
    thread.send(CHECK)

    messages = list(thread.messages())

    assert thread.wait(10)
    assert messages[-1]["type"] == "done"


def test_a_worker_thread_hears_stop(settings: Settings) -> None:
    gate = threading.Event()

    class Slow(FakeEmbedder):
        def embed_documents(self, passages: Sequence[Passage]) -> Vectors:
            gate.wait(10)
            return super().embed_documents(passages)

    thread = WorkerThread(lambda: settings, lambda: Slow(DIMS))
    thread.send(CHECK)
    thread.send(STOP)
    gate.set()

    messages = list(thread.messages())

    assert messages[-1] == {"type": "stopped"}


# --- helpers -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ('{"type": "done"}', {"type": "done"}),
        ("not json", None),
        ("[1, 2]", None),
        ('{"no": "type"}', None),
    ],
)
def test_only_messages_with_a_type_count(line: str, expected: object) -> None:
    assert worker._parse(line) == expected  # pyright: ignore[reportPrivateUsage]


def test_the_worker_starts_on_the_console_python_next_to_pythonw(tmp_path: Path) -> None:
    (tmp_path / "pythonw.exe").write_bytes(b"")
    (tmp_path / "python.exe").write_bytes(b"")

    assert console_python(str(tmp_path / "pythonw.exe")) == str(tmp_path / "python.exe")
    assert console_python(str(tmp_path / "python.exe")) == str(tmp_path / "python.exe")


def test_without_a_console_python_the_same_python_is_used(tmp_path: Path) -> None:
    (tmp_path / "pythonw.exe").write_bytes(b"")

    assert console_python(str(tmp_path / "pythonw.exe")) == str(tmp_path / "pythonw.exe")


def test_the_worker_reads_the_config_file_the_app_saves_to(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("DEEPSEARCH_CONFIG", raising=False)
    config = tmp_path / "config.yaml"

    # Not made yet: the worker finds the settings the way the app did.
    assert "DEEPSEARCH_CONFIG" not in worker.worker_env(config)

    config.write_text("index:\n  roots: []\n", encoding="utf-8")
    assert worker.worker_env(config)["DEEPSEARCH_CONFIG"] == str(config)


# --- commands and the wait after a run (ADR-023 step 5) ------------------------------------------


class Follower:
    """The app's side of a worker thread: reads its messages one run at a time."""

    def __init__(self, thread: WorkerThread) -> None:
        self.thread = thread
        self._messages = thread.messages()

    def run(self, command: str) -> list[dict[str, object]]:
        self.thread.send(command)
        said: list[dict[str, object]] = []
        for message in self._messages:
            said.append(message)
            if message["type"] in ("done", "stopped", "failed"):
                break
        return said


def test_the_worker_waits_for_a_command_before_its_first_run(settings: Settings) -> None:
    thread = WorkerThread(lambda: settings, fake_model)

    assert not thread.wait(0.3)
    assert not settings.storage.vectors_path.exists()  # nothing indexed yet
    thread.send(STOP)
    assert thread.wait(10)


def test_a_stop_asked_of_an_earlier_worker_doesnt_end_a_new_one(settings: Settings) -> None:
    """The stop file stays when the worker it was meant for has ended."""
    run_lock.request_stop(settings.storage.db_path)
    follower = Follower(WorkerThread(lambda: settings, fake_model))

    assert not follower.thread.wait(0.3)  # it waits for its first command
    assert follower.run(CHECK)[-1]["type"] == "done"
    follower.thread.send(STOP)
    assert follower.thread.wait(10)


def test_a_waiting_worker_does_the_next_run_with_the_same_model(settings: Settings) -> None:
    loads: list[int] = []

    def counted() -> Embedder:
        loads.append(1)
        return FakeEmbedder(DIMS)

    follower = Follower(WorkerThread(lambda: settings, counted))
    first = follower.run(CHECK)
    new = settings.index.roots[0] / "new.txt"
    new.write_text("Saved a minute later.", encoding="utf-8")
    second = follower.run(CHECK)

    assert first[-1]["type"] == second[-1]["type"] == "done"
    assert second[-1]["read"] == 1
    assert loads == [1]
    follower.thread.send(STOP)
    assert follower.thread.wait(10)


def test_jobs_does_only_the_queued_files(settings: Settings) -> None:
    follower = Follower(WorkerThread(lambda: settings, fake_model))
    follower.run(CHECK)
    folder = settings.index.roots[0]
    saved, unseen = folder / "saved.txt", folder / "unseen.txt"
    saved.write_text("The watcher saw this one.", encoding="utf-8")
    unseen.write_text("Nobody saw this one.", encoding="utf-8")
    conn = connect(settings.storage.db_path)
    jobs.add(conn, [NewJob(str(saved), Priority.WATCHER, saved.stat().st_size)])
    conn.close()

    end = follower.run(JOBS)[-1]

    assert (end["checked"], end["read"]) == (1, 1)
    follower.thread.send(STOP)
    assert follower.thread.wait(10)


def test_a_waiting_worker_ends_after_the_idle_time(settings: Settings) -> None:
    index = settings.index.model_copy(update={"worker_idle_minutes": 0.3 / 60})
    settings = settings.model_copy(update={"index": index})
    follower = Follower(WorkerThread(lambda: settings, fake_model))

    follower.run(CHECK)

    assert follower.thread.wait(10)


def test_a_waiting_worker_ends_when_asked(settings: Settings) -> None:
    follower = Follower(WorkerThread(lambda: settings, fake_model))
    follower.run(CHECK)

    follower.thread.send(STOP)

    assert follower.thread.wait(10)


def test_a_waiting_worker_ends_when_the_model_setting_changed(settings: Settings) -> None:
    now = [settings]
    follower = Follower(WorkerThread(lambda: now[0], fake_model))
    follower.run(CHECK)
    models = settings.models.model_copy(update={"dims": 32})
    now[0] = settings.model_copy(update={"models": models})

    follower.thread.send(CHECK)

    assert follower.thread.wait(10)  # the app starts a worker with the new model


# --- pausing on battery (Phase 9) ----------------------------------------------------------------


class Battery:
    """A laptop's power: on battery for the next ``unplugged`` questions, then plugged in."""

    def __init__(self, unplugged: int) -> None:
        self.unplugged = unplugged
        self.asked = 0

    def on_battery(self) -> bool:
        self.asked += 1
        if self.unplugged > 0:
            self.unplugged -= 1
            return True
        return False


def types(pipe: Pipe) -> list[object]:
    return [message["type"] for message in pipe.messages if message["type"] != "progress"]


def test_on_battery_a_run_waits_for_the_charger_then_indexes(settings: Settings) -> None:
    battery, slept, pipe = Battery(unplugged=3), [], Pipe()

    code = work(
        lambda: settings,
        fake_model,
        Control(),
        pipe.write,
        sleep=slept.append,
        on_battery=battery.on_battery,
    )

    assert code == 0
    assert types(pipe) == ["paused", "resumed", "done"]
    assert pipe.end["embedded"] == 2
    assert sum(slept) == pytest.approx(2 * worker.POWER_WAIT)  # asked again every 5 s


def test_a_run_that_goes_on_battery_stops_and_keeps_what_it_did(settings: Settings) -> None:
    """Plugged in at the start, unplugged after both files were read: the run stops before
    embedding, the reading is kept, and once plugged in the run only embeds."""
    pipe = Pipe()
    answers = iter([False, False, True, True])  # start, first file, then unplugged twice

    def on_battery() -> bool:
        return next(answers, False)

    work(
        lambda: settings,
        fake_model,
        Control(),
        pipe.write,
        sleep=lambda _: None,
        on_battery=on_battery,
    )

    assert types(pipe) == ["paused", "resumed", "done"]
    assert pipe.end["read"] == 0  # read before the pause, and kept
    assert pipe.end["embedded"] == 2


def test_the_setting_off_never_pauses(settings: Settings) -> None:
    off = settings.model_copy(
        update={"index": settings.index.model_copy(update={"pause_on_battery": False})}
    )
    pipe = Pipe()

    work(lambda: off, fake_model, Control(), pipe.write, on_battery=lambda: True)

    assert types(pipe) == ["done"]


def test_turning_the_setting_off_while_paused_goes_on(settings: Settings) -> None:
    current = [settings]

    def sleep(seconds: float) -> None:  # the user turns it off on the Settings page
        index = settings.index.model_copy(update={"pause_on_battery": False})
        current[0] = settings.model_copy(update={"index": index})

    pipe = Pipe()

    work(
        lambda: current[0], fake_model, Control(), pipe.write, sleep=sleep, on_battery=lambda: True
    )

    assert types(pipe) == ["paused", "resumed", "done"]


def test_a_stop_while_paused_ends_the_run(settings: Settings) -> None:
    control, pipe = Control(), Pipe()

    def sleep(seconds: float) -> None:
        control.heard(STOP)

    code = work(
        lambda: settings, fake_model, control, pipe.write, sleep=sleep, on_battery=lambda: True
    )

    assert code == 0
    assert types(pipe) == ["paused", "stopped"]


def test_without_a_power_check_runs_never_pause(settings: Settings) -> None:
    pipe = Pipe()

    work(lambda: settings, fake_model, Control(), pipe.write)  # on_battery=None: tests, CLI

    assert types(pipe) == ["done"]
