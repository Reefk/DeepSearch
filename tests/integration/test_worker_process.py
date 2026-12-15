"""The indexing worker as a real process (ingest/worker.py's ``WorkerProcess``): the pipe both
ways, and ending it. No model: these stop before one would load."""

import os
import sys
import time
from pathlib import Path

from deepsearch.ingest.worker import STOP, WorkerProcess

DEADLINE = 60.0


def clean_env(tmp_path: Path, **extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("DEEPSEARCH_")}
    env["DEEPSEARCH_HOME"] = str(tmp_path / "home")
    env.update(extra)
    return env


def test_a_worker_that_cannot_read_the_settings_says_so_through_the_pipe(tmp_path: Path) -> None:
    config = tmp_path / "הגדרות.yaml"
    config.write_text("index: [not, a, mapping\n", encoding="utf-8")
    worker = WorkerProcess(clean_env(tmp_path, DEEPSEARCH_CONFIG=str(config)))

    messages = list(worker.messages())

    assert worker.wait(DEADLINE)
    assert len(messages) == 1
    assert messages[0]["type"] == "failed"
    assert str(messages[0]["message"]).startswith("Settings:")


def test_a_worker_that_hangs_is_ended_with_everything_it_started(tmp_path: Path) -> None:
    """A virtual environment's python.exe starts the real Python as its child: both end."""
    worker = WorkerProcess(
        clean_env(tmp_path), command=[sys.executable, "-c", "import time; time.sleep(120)"]
    )
    worker.send(STOP)  # it doesn't listen
    assert not worker.wait(0.5)

    started = time.monotonic()
    worker.kill()

    assert worker.wait(DEADLINE)
    assert time.monotonic() - started < DEADLINE
    assert list(worker.messages()) == []


def test_commands_to_a_worker_that_ended_are_no_error(tmp_path: Path) -> None:
    worker = WorkerProcess(clean_env(tmp_path), command=[sys.executable, "-c", "pass"])
    assert worker.wait(DEADLINE)

    worker.send(STOP)
    worker.kill()
