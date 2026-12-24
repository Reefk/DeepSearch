"""Kill tests (ROADMAP Phase 6, Reliability): an indexing run killed at each risky moment leaves
an index the next run finishes, after which ``deepsearch doctor`` finds no orphans and search
answers exactly as on an index built in one clean run.

Each run happens in a process of its own (fixtures/crash_child.py), which dies with ``os._exit``
at its moment: nothing is cleaned up, as in a power cut. The fake model makes the runs quick and
the results comparable to the last decimal."""

import json
import random
import time
from pathlib import Path

import pytest
from crash_child import (
    CHILD,
    DEADLINE,
    DIED,
    DIMS,
    child,
    child_env,
    file_path,
    real_python,
    settings_for,
    text_for,
    write,
)

from deepsearch.cli import doctor
from deepsearch.cli.doctor import Status
from deepsearch.ingest.pipeline import index_folders
from deepsearch.ingest.worker import WorkerProcess
from deepsearch.models.fake import FakeEmbedder
from deepsearch.search.semantic import SemanticSearch
from deepsearch.store import catalog, delta
from deepsearch.store.db import connect

QUERIES = ["apricot basil cedar", "lantern meadow nutmeg", "willow yarrow zinnia", "granite"]


@pytest.fixture
def root(tmp_path: Path) -> Path:
    """40 files, a few long enough for several chunks, in Hebrew and English folders."""
    folder = tmp_path / "מסמכים"
    for i in range(40):
        write(file_path(folder, i), text_for(i, 120 if i % 7 == 0 else 25))
    return folder


@pytest.fixture
def data(tmp_path: Path) -> Path:
    return tmp_path / "נתונים"


def change_the_folder(root: Path) -> None:
    """What a later run finds: files edited, added, deleted and renamed."""
    for i in (1, 2, 3, 14, 21):
        write(file_path(root, i), text_for(100 + i, 30))
    for i in (40, 41, 42):
        write(root / "חדש" / f"file-{i:02}.txt", text_for(i, 40))
    file_path(root, 4).unlink()
    file_path(root, 5).unlink()
    file_path(root, 6).rename(file_path(root, 6).with_name("renamed-06.txt"))


def change_the_folder_again(root: Path) -> None:
    for i in (7, 8, 9):
        write(file_path(root, i), text_for(200 + i, 35))
    write(root / "חדש" / "file-43.txt", text_for(43, 30))
    (root / "חדש" / "file-40.txt").unlink()


def files(data: Path) -> dict[str, str]:
    conn = connect(settings_for(data).storage.db_path)
    try:
        return dict(conn.execute("SELECT path, status FROM files").fetchall())
    finally:
        conn.close()


def results(data: Path) -> list[list[tuple[str, float]]]:
    settings = settings_for(data)
    conn = connect(settings.storage.db_path)
    try:
        search = SemanticSearch.open(conn, FakeEmbedder(DIMS), settings)
        return [
            [(hit.path, round(hit.score, 5)) for hit in search.search(query, top=10)]
            for query in QUERIES
        ]
    finally:
        conn.close()


def clean_index(root: Path, data: Path) -> Path:
    """The same folder indexed in one run that nothing interrupted."""
    settings = settings_for(data)
    conn = connect(settings.storage.db_path)
    try:
        index_folders([root], conn=conn, embedder=FakeEmbedder(DIMS), settings=settings)
    finally:
        conn.close()
    return data


def assert_no_file_claims_vectors_it_lacks(data: Path) -> None:
    """Right after a kill: whatever is marked ``indexed`` has all its vectors saved. Vectors of
    chunks the database dropped may be left over; the next run removes them."""
    settings = settings_for(data)
    conn = connect(settings.storage.db_path)
    try:
        indexed, _ = catalog.indexed_chunks(conn)
    finally:
        conn.close()
    if not settings.storage.vectors_path.exists():
        assert indexed.size == 0
        return
    saved = set(delta.open_index(settings.storage.vectors_path, dims=DIMS)[0].chunk_ids())
    assert set(indexed.tolist()) <= saved


def assert_whole(root: Path, data: Path, tmp_path: Path) -> None:
    """``doctor`` passes, every file is indexed, no temporary file is left, and search answers
    exactly as on a clean index."""
    settings = settings_for(data)
    checks = doctor.index_checks(settings)
    assert [check.status for check in checks] == [Status.OK, Status.OK], checks
    vectors = settings.storage.vectors_path
    assert not vectors.with_name(vectors.name + ".tmp").exists()
    found = files(data)
    assert set(found.values()) == {"indexed"}
    clean = clean_index(root, tmp_path / "clean")
    assert found == files(clean)
    assert results(data) == results(clean)


# --- kills at each risky moment (every push) -------------------------------------------------


@pytest.mark.parametrize(("die_at", "after"), [("keyword", 5), ("embedding", 3), ("mid_merge", 1)])
def test_a_first_run_killed_is_finished_by_the_next(
    root: Path, data: Path, tmp_path: Path, die_at: str, after: int
) -> None:
    assert child(root, data, die_at=die_at, after=after) == DIED
    assert_no_file_claims_vectors_it_lacks(data)

    assert child(root, data) == 0

    assert_whole(root, data, tmp_path)


@pytest.mark.parametrize(
    ("die_at", "merge_percent"),
    [
        ("keyword", 1000),
        ("embedding", 1000),
        ("mid_append", 1000),
        ("after_append", 1000),
        ("mid_merge", 1e-6),
        ("after_merge", 1e-6),
    ],
)
def test_a_later_run_killed_is_finished_by_the_next(
    root: Path, data: Path, tmp_path: Path, die_at: str, merge_percent: float
) -> None:
    assert child(root, data) == 0
    change_the_folder(root)
    assert child(root, data) == 0  # a changes file exists from here on
    change_the_folder_again(root)

    assert child(root, data, die_at=die_at, after=2, merge_percent=merge_percent) == DIED
    assert_no_file_claims_vectors_it_lacks(data)

    assert child(root, data) == 0

    assert_whole(root, data, tmp_path)


def test_a_run_killed_twice_in_a_row_is_finished_by_the_third(
    root: Path, data: Path, tmp_path: Path
) -> None:
    assert child(root, data) == 0
    change_the_folder(root)
    assert child(root, data, die_at="mid_append", after=1) == DIED
    assert child(root, data, die_at="embedding", after=1) == DIED

    assert child(root, data) == 0

    assert_whole(root, data, tmp_path)


def test_a_file_that_kills_every_run_is_given_up_and_the_rest_is_indexed(
    root: Path, data: Path
) -> None:
    bad = file_path(root, 10)
    assert child(root, data, poison=bad.name) == DIED
    assert child(root, data, poison=bad.name) == DIED

    assert child(root, data, poison=bad.name) == 0

    found = files(data)
    assert found.pop(str(bad)) == "failed"
    assert len(found) == 39 and set(found.values()) == {"indexed"}
    assert child(root, data, poison=bad.name) == 0  # not read again while it is unchanged

    write(bad, text_for(500, 30))
    assert child(root, data) == 0  # changed: read again
    assert files(data)[str(bad)] == "indexed"


# --- kills at random moments (nightly, owner's choice) ----------------------------------------

KILLS = 30
MID_RUN = 5
"""At least this many kills must leave files unfinished, or the test proves little (17 of 30 on
the owner's laptop, 2026-12-15); a much faster computer would need more work per run."""


@pytest.mark.slow
def test_runs_killed_at_random_moments_leave_a_whole_index(
    root: Path, data: Path, tmp_path: Path
) -> None:
    """Each run is killed from outside (as by Task Manager) 0.5 to 4 s after it starts, while
    the folder keeps changing between runs (12 files a round); saves come every second and merges
    now and then, so kills land in them too. Then one run to the end."""
    rng = random.Random(6)
    mid_run = 0
    for kill in range(KILLS):
        for _ in range(12):
            target = file_path(root, rng.randrange(60))
            if rng.random() < 0.2 and target.exists():
                target.unlink()
            else:
                write(target, text_for(1000 * kill + rng.randrange(60), rng.choice((20, 40, 120))))
        task = {
            "root": str(root),
            "data": str(data),
            "slow_ms": 150,
            "save_every": 1 / 60,
            "merge_percent": rng.choice((1e-6, 20, 1000)),
        }
        env = child_env(tmp_path)
        python = real_python(env)
        worker = WorkerProcess(env, command=[python, str(CHILD), json.dumps(task)])
        time.sleep(rng.uniform(0.5, 4.0))
        worker.kill()
        assert worker.wait(DEADLINE)
        assert_no_file_claims_vectors_it_lacks(data)
        mid_run += "pending" in files(data).values()

    assert mid_run >= MID_RUN, f"only {mid_run} of {KILLS} kills landed in the middle of a run"
    assert child(root, data) == 0

    assert_whole(root, data, tmp_path)
