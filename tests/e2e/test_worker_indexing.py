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
from deepsearch.core.config import load_settings
from deepsearch.ingest.worker import WorkerProcess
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
        f"index:\n  roots: ['{folder.as_posix()}']\nstorage:\n  db_path: data/index.db\n"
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
