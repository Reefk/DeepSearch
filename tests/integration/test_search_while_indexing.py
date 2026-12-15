"""Searching while another process indexes (ROADMAP Phase 6, Reliability): the app's search keeps
answering, in every mode, while the worker reads, embeds, saves its changes and merges the
vector index; and once the run is over it answers as a freshly opened search does."""

import json
import subprocess
import sys
import time
from pathlib import Path

from crash_child import CHILD, DIMS, child, child_env, file_path, settings_for, text_for, write

from deepsearch.api import schemas
from deepsearch.api.service import SearchService
from deepsearch.models.fake import FakeEmbedder

MODES = ("semantic", "lexical", "hybrid")
QUERIES = ("apricot basil", "lantern meadow", "granite willow")


def answers(service: SearchService) -> list[list[str]]:
    return [
        [r.path for r in service.search(schemas.SearchRequest(query=q, mode=mode)).results]
        for mode in MODES
        for q in QUERIES
    ]


def test_search_answers_while_another_process_indexes(tmp_path: Path) -> None:
    root, data = tmp_path / "מסמכים", tmp_path / "נתונים"
    for i in range(30):
        write(file_path(root, i), text_for(i, 40))
    assert child(root, data) == 0
    for i in range(30, 90):  # the work of the next run: 60 new files, 20 changed
        write(file_path(root, i), text_for(i, 60))
    for i in range(0, 20):
        write(file_path(root, i), text_for(500 + i, 60))
    service = SearchService(settings_for(data), FakeEmbedder(DIMS))
    task = {"root": str(root), "data": str(data), "slow_ms": 40, "save_every": 1 / 60}
    task["merge_percent"] = 20  # merges during the run too

    indexing = subprocess.Popen(
        [sys.executable, str(CHILD), json.dumps(task)],
        env=child_env(tmp_path),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    searches = 0
    try:
        while indexing.poll() is None:
            for paths in answers(service):
                assert all(Path(path).is_relative_to(root) for path in paths)
            searches += 1
            time.sleep(0.01)
    finally:
        _, error = indexing.communicate(timeout=120)
    assert indexing.returncode == 0, error.decode("utf-8", "replace")
    assert searches >= 10, "the run ended before search was tried during it"

    fresh = SearchService(settings_for(data), FakeEmbedder(DIMS))
    try:
        assert answers(service) == answers(fresh)
    finally:
        fresh.close()
        service.close()
