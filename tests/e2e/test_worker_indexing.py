"""The app's background indexing end to end: the Indexer starts a real worker process, which
loads the real model, indexes a folder and reports through the pipe (ADR-023).

Needs the small model in the local cache, so it has the ``model`` marker (CI: the job with the
model, offline)."""

import os
import time
from pathlib import Path

import pytest
from cli_process import TEST_MODEL

from deepsearch.api.indexer import Indexer
from deepsearch.cli import doctor
from deepsearch.cli.doctor import Status
from deepsearch.core.config import load_settings
from deepsearch.ingest.worker import CHECK, WorkerProcess
from deepsearch.store import jobs, run_lock
from deepsearch.store.catalog import FileStatus
from deepsearch.store.db import connect
from deepsearch.store.jobs import NewJob, Priority

pytestmark = pytest.mark.model

DEADLINE = 300.0


def test_a_worker_process_indexes_a_folder_and_reports_through_the_pipe(tmp_path: Path) -> None:
    folder = tmp_path / "מסמכים"
    folder.mkdir()
    (folder / "soup.txt").write_text("Simmer tomatoes with basil for an hour.", encoding="utf-8")
    (folder / "budget.md").write_text("# Budget\n\nThe meeting moved to Tuesday.", encoding="utf-8")
    (folder / "שלום.txt").write_text("שלום עולם, זה מסמך קטן.", encoding="utf-8")
    config = tmp_path / "config.yaml"
    config.write_text(
        f"index:\n  roots: ['{folder.as_posix()}']\n  pause_on_battery: false\n"
        "storage:\n  db_path: data/index.db\n"
        "  vectors_path: data/vectors.usearch\n",
        encoding="utf-8",
    )
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("DEEPSEARCH_")}
    env |= {"HF_HUB_OFFLINE": "1", "DEEPSEARCH_HOME": str(tmp_path / "home"), **TEST_MODEL}
    env["DEEPSEARCH_CONFIG"] = str(config)
    settings = load_settings(config, environ=env)
    indexer = Indexer(settings=lambda: settings, start_worker=lambda: WorkerProcess(env))

    assert indexer.start()
    deadline = time.monotonic() + DEADLINE
    while indexer.progress().active:
        assert time.monotonic() < deadline, "the worker didn't finish"
        time.sleep(0.2)

    progress = indexer.progress()
    assert progress.state == "done", progress.message
    assert (progress.checked, progress.read, progress.embedded) == (3, 3, 3)
    assert progress.message == "Up to date: 3 files checked, 3 new or changed."
    conn = connect(settings.storage.db_path)
    try:
        statuses = [row[0] for row in conn.execute("SELECT status FROM files")]
    finally:
        conn.close()
    assert statuses == [FileStatus.INDEXED] * 3

    # The watcher's run: the same process, waiting with its model loaded, does the queued file.
    saved = folder / "garden.txt"
    saved.write_text("Plant the zucchini in April.", encoding="utf-8")
    conn = connect(settings.storage.db_path)
    try:
        jobs.add(conn, [NewJob(str(saved), Priority.WATCHER, saved.stat().st_size)])
    finally:
        conn.close()
    started = time.monotonic()
    assert indexer.start(only_queued=True)
    while indexer.progress().active:
        assert time.monotonic() < deadline, "the second run didn't finish"
        time.sleep(0.05)
    took = time.monotonic() - started

    progress = indexer.progress()
    assert (progress.state, progress.checked, progress.embedded) == ("done", 1, 1)
    assert took < 5, f"{took:.1f} s: the model was loaded again?"
    assert indexer.stop(10)  # the waiting worker ends
    assert not run_lock.busy(settings.storage.db_path)


def test_a_worker_killed_while_embedding_is_finished_by_the_next(tmp_path: Path) -> None:
    """ROADMAP Phase 6 acceptance: kill the worker mid-indexing (as Task Manager would) and start
    it again: the work goes on, and ``deepsearch doctor`` finds no orphans."""
    folder = tmp_path / "מסמכים"
    folder.mkdir()
    for i in range(60):
        words = " ".join(f"word{(i * 7 + j) % 97}" for j in range(80))
        (folder / f"note-{i:02}.txt").write_text(f"Note {i}. {words}", encoding="utf-8")
    config = tmp_path / "config.yaml"
    config.write_text(
        f"index:\n  roots: ['{folder.as_posix()}']\n  pause_on_battery: false\n"
        "storage:\n  db_path: data/index.db\n"
        "  vectors_path: data/vectors.usearch\nvector_index:\n  save_every_minutes: 0.01\n",
        encoding="utf-8",
    )
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("DEEPSEARCH_")}
    env |= {"HF_HUB_OFFLINE": "1", "DEEPSEARCH_HOME": str(tmp_path / "home"), **TEST_MODEL}
    env["DEEPSEARCH_CONFIG"] = str(config)
    settings = load_settings(config, environ=env)

    worker = WorkerProcess(env)
    worker.send(CHECK)
    deadline = time.monotonic() + DEADLINE
    for message in worker.messages():
        assert time.monotonic() < deadline, "no file was embedded"
        assert message["type"] == "progress", message  # killed before it could finish
        if int(message["embedded"]) >= 5:
            break
    worker.kill()
    assert worker.wait(DEADLINE)

    worker = WorkerProcess(env)
    worker.send(CHECK)
    end = next(m for m in worker.messages() if m["type"] != "progress")
    worker.kill()  # done: it would wait two minutes for the next command
    assert worker.wait(DEADLINE)

    assert end["type"] == "done", end
    conn = connect(settings.storage.db_path)
    try:
        statuses = [row[0] for row in conn.execute("SELECT status FROM files")]
    finally:
        conn.close()
    assert statuses == [FileStatus.INDEXED] * 60
    checks = doctor.index_checks(settings)
    assert [check.status for check in checks] == [Status.OK, Status.OK], checks
