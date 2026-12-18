"""The model's first-run setup in the app (api/model_setup.py): download, stall, retry, load.

The download processes are fakes that play a script of messages; a stalled one sends nothing
until it is killed. Only the stall tests use a short real stall time.
"""

import threading
import time
from collections.abc import Callable, Iterator, Mapping

import pytest

from deepsearch.api import model_setup
from deepsearch.api.model_setup import (
    PLAIN_HTTP,
    STALLED,
    ModelSetup,
    SetupStatus,
    needs_download,
)
from deepsearch.core.config import ModelSettings, Settings
from deepsearch.ingest.worker import Message
from deepsearch.models.embedder import Embedder
from deepsearch.models.fake import FakeEmbedder
from deepsearch.models.registry import ModelError

DEADLINE = 30.0


class FakeProcess:
    """Plays ``script``; with ``stall``, then sends nothing more until killed."""

    def __init__(self, script: list[Message], *, stall: bool = False) -> None:
        self.script = script
        self.stall = stall
        self.killed = threading.Event()
        self.gate = threading.Event()  # opened by the test to let the script go on
        self.gate.set()

    def messages(self) -> Iterator[Message]:
        for message in self.script:
            if not self.gate.wait(DEADLINE):
                return
            if self.killed.is_set():
                return
            yield message
        if self.stall:
            self.killed.wait(DEADLINE)

    def kill(self) -> None:
        self.killed.set()

    def wait(self, timeout: float | None) -> bool:
        return True


def progress(done: int, total: int, received: int = 0) -> Message:
    return {"type": "progress", "done": done, "total": total, "received": received}


DONE: Message = {"type": "done"}


class Starts:
    """Hands out the scripted processes in turn, and records each one's extra environment."""

    def __init__(self, *processes: FakeProcess) -> None:
        self.processes = list(processes)
        self.envs: list[dict[str, str]] = []

    def __call__(self, settings: Settings, extra: Mapping[str, str]) -> FakeProcess:
        self.envs.append(dict(extra))
        return self.processes.pop(0)


def wait_until(condition: Callable[[], bool], what: str) -> None:
    deadline = time.monotonic() + DEADLINE
    while not condition():
        if time.monotonic() > deadline:
            pytest.fail(f"timed out waiting for {what}")
        time.sleep(0.01)


def make_setup(
    starts: Starts,
    attached: list[Embedder],
    *,
    load: Callable[[Settings], Embedder] = lambda settings: FakeEmbedder(8),
    stall_seconds: float = DEADLINE,
) -> ModelSetup:
    settings = Settings()
    return ModelSetup(
        lambda: settings,
        attach=attached.append,
        start_process=starts,
        load=load,
        stall_seconds=stall_seconds,
        poll=0.01,
    )


def end_state(setup: ModelSetup) -> SetupStatus:
    wait_until(lambda: not setup.status().active, "the setup to end")
    return setup.status()


def test_a_download_then_load_attaches_the_model_and_is_ready() -> None:
    starts = Starts(FakeProcess([progress(0, 100), progress(60, 100), progress(100, 100), DONE]))
    attached: list[Embedder] = []
    setup = make_setup(starts, attached)

    setup.start()

    assert end_state(setup) == SetupStatus(state="ready")
    assert len(attached) == 1
    assert starts.envs == [{}]  # one try, with the faster transfer


def test_the_status_is_downloading_before_the_first_message() -> None:
    process = FakeProcess([progress(0, 100, received=40), progress(10, 100, received=40), DONE])
    starts = Starts(process)
    attached: list[Embedder] = []
    setup = make_setup(starts, attached)
    process.gate.clear()

    setup.start()
    assert setup.status() == SetupStatus(state="downloading")  # nothing known yet
    process.gate.set()

    end_state(setup)
    assert setup.status().state == "ready"


def test_progress_shows_the_further_count() -> None:
    reached: list[SetupStatus] = []
    process = FakeProcess([progress(10, 100, received=40), DONE])
    attached: list[Embedder] = []

    def load(settings: Settings) -> Embedder:
        return FakeEmbedder(8)

    setup = make_setup(Starts(process), attached, load=load)
    original = setup._set  # pyright: ignore[reportPrivateUsage]

    def record(status: SetupStatus) -> None:
        reached.append(status)
        original(status)

    setup._set = record  # pyright: ignore[reportPrivateUsage]
    setup.start()
    end_state(setup)

    assert SetupStatus(state="downloading", done=40, total=100) in reached
    assert SetupStatus(state="loading", done=100, total=100) in reached


def test_a_stalled_download_is_ended_and_tried_again_over_plain_http() -> None:
    stalled = FakeProcess([progress(0, 100), progress(5, 100)], stall=True)
    plain = FakeProcess([progress(100, 100), DONE])
    starts = Starts(stalled, plain)
    attached: list[Embedder] = []
    setup = make_setup(starts, attached, stall_seconds=0.2)

    setup.start()

    assert end_state(setup).state == "ready"
    assert stalled.killed.is_set()
    assert starts.envs == [{}, dict(PLAIN_HTTP)]
    assert len(attached) == 1


def test_a_failed_download_is_tried_again_over_plain_http() -> None:
    failed = FakeProcess([{"type": "failed", "message": "Could not download: timeout"}])
    starts = Starts(failed, FakeProcess([DONE]))
    attached: list[Embedder] = []
    setup = make_setup(starts, attached)

    setup.start()

    assert end_state(setup).state == "ready"
    assert starts.envs == [{}, dict(PLAIN_HTTP)]


def test_when_both_tries_fail_the_status_says_why_and_nothing_is_attached() -> None:
    first = FakeProcess([progress(0, 100)], stall=True)
    second = FakeProcess([progress(0, 100)], stall=True)
    attached: list[Embedder] = []
    setup = make_setup(Starts(first, second), attached, stall_seconds=0.2)

    setup.start()

    assert end_state(setup) == SetupStatus(state="failed", message=STALLED)
    assert attached == []


def test_a_process_that_ends_without_a_word_fails_with_a_plain_message() -> None:
    attached: list[Embedder] = []
    setup = make_setup(Starts(FakeProcess([]), FakeProcess([])), attached)

    setup.start()

    status = end_state(setup)
    assert status.state == "failed"
    assert "ended unexpectedly" in status.message


def test_try_again_after_a_failure_starts_over() -> None:
    failed = [FakeProcess([{"type": "failed", "message": "no internet"}]) for _ in range(2)]
    starts = Starts(*failed, FakeProcess([DONE]))
    attached: list[Embedder] = []
    setup = make_setup(starts, attached)
    setup.start()
    assert end_state(setup) == SetupStatus(state="failed", message="no internet")

    setup.start()  # "Try again"

    assert end_state(setup).state == "ready"
    assert starts.envs == [{}, dict(PLAIN_HTTP), {}]


def test_start_while_it_runs_or_once_ready_does_nothing() -> None:
    process = FakeProcess([progress(0, 100), DONE])
    starts = Starts(process)
    attached: list[Embedder] = []
    setup = make_setup(starts, attached)
    process.gate.clear()

    setup.start()
    setup.start()  # runs already
    process.gate.set()
    end_state(setup)
    setup.start()  # ready

    assert len(starts.envs) == 1
    assert len(attached) == 1


def test_a_model_that_cannot_load_fails_with_the_reason() -> None:
    def broken(settings: Settings) -> Embedder:
        raise ModelError("the file is damaged")

    attached: list[Embedder] = []
    setup = make_setup(Starts(FakeProcess([DONE])), attached, load=broken)

    setup.start()

    status = end_state(setup)
    assert status.state == "failed"
    assert "the file is damaged" in status.message
    assert attached == []


def test_wait_returns_none_once_ready_and_the_reason_on_failure() -> None:
    ready = make_setup(Starts(FakeProcess([DONE])), [])
    ready.start()
    assert ready.wait(lambda: False) is None
    assert ready.status().state == "ready"

    failing = [FakeProcess([{"type": "failed", "message": "no internet"}]) for _ in range(2)]
    failed = make_setup(Starts(*failing), [])
    failed.start()
    assert failed.wait(lambda: False) == "no internet"


def test_wait_returns_early_when_asked_to_stop() -> None:
    process = FakeProcess([progress(0, 100)], stall=True)
    setup = make_setup(Starts(process), [])
    setup.start()

    assert setup.wait(lambda: True) is None
    assert setup.status().active  # still downloading

    setup.stop()


def test_stop_ends_the_download_and_never_attaches() -> None:
    process = FakeProcess([progress(0, 100)], stall=True)
    attached: list[Embedder] = []
    setup = make_setup(Starts(process), attached)
    setup.start()
    wait_until(lambda: setup.status().total == 100, "the download to start")

    setup.stop()

    wait_until(process.killed.is_set, "the process to be ended")
    time.sleep(0.1)
    assert attached == []
    setup.start()  # after stop: nothing starts again
    assert attached == []


# --- needs_download ----------------------------------------------------------------------------


def test_needs_download_is_false_for_the_torch_engine() -> None:
    assert needs_download(Settings(models=ModelSettings(backend="torch"))) is False


def test_needs_download_asks_the_local_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    from deepsearch.models import onnx

    def missing(spec: object, onnx_file: str) -> object:
        raise ModelError("not downloaded")

    monkeypatch.setattr(onnx, "local_folder", missing)
    assert needs_download(Settings()) is True

    monkeypatch.setattr(onnx, "local_folder", lambda spec, onnx_file: "folder")
    assert needs_download(Settings()) is False


def test_the_real_download_process_runs_this_python_with_the_configured_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started: list[tuple[dict[str, str], list[str]]] = []

    class Recorded:
        def __init__(self, env: dict[str, str], *, command: list[str]) -> None:
            started.append((env, command))

    monkeypatch.setattr(model_setup, "WorkerProcess", Recorded)
    settings = Settings(models=ModelSettings(embedder="intfloat/multilingual-e5-small"))

    model_setup._start_download(settings, PLAIN_HTTP)  # pyright: ignore[reportPrivateUsage]

    env, command = started[0]
    assert env["HF_HUB_DISABLE_XET"] == "1"
    assert command[1:] == [
        "-m",
        "deepsearch.models.download",
        "--model",
        "intfloat/multilingual-e5-small",
        "--onnx-file",
        "onnx/model.onnx",
    ]
