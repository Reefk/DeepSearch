"""``deepsearch doctor``: checks that DeepSearch can work here, and says how to fix what can't.

Each check gives one :class:`Check`: ok, warning (works, but look at this), problem (something
doesn't work) or skipped (an earlier check failed, or it doesn't apply). The command fails if any
check finds a problem.

Doctor changes nothing: the database is opened read-only, the vector index is only loaded, and a
mismatch between them is reported, not repaired (the next indexing run repairs it, ADR-003). It
holds the indexing lock while it compares them, so a run can't change them half-way.
"""

import shutil
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from pathlib import Path

import numpy as np

from deepsearch.core import crash_log, paths
from deepsearch.core.config import ConfigError, Settings, find_config_file, load_settings
from deepsearch.models.registry import ModelError, get_model
from deepsearch.search import factory
from deepsearch.store import catalog, delta
from deepsearch.store.run_lock import RunLockedError, run_lock
from deepsearch.store.vectors import VectorIndexError

MIN_FREE_BYTES = 1_000_000_000
"""Below this much free space a warning: indexing grows the database, and saving the vector index
or compacting writes a full new copy before the old one goes."""
DOWNLOAD = "Run `deepsearch models download`."
REINDEX = "Run `deepsearch index` (or Update in the app's Settings): the run repairs this."
AGREE = "Index parts agree"


class Status(StrEnum):
    OK = "ok"
    WARNING = "warning"
    PROBLEM = "problem"
    SKIPPED = "skipped"


@dataclass(frozen=True, slots=True)
class Check:
    name: str
    status: Status
    detail: str
    fix: str = ""


def run_checks(
    *, model_check: Callable[[Settings], str | None] | None = None, app_folder: Path | None = None
) -> list[Check]:
    """Every check, in order. ``model_check`` (tests): says what is wrong with the model's files,
    or ``None`` if they are there."""
    folder = paths.app_dir() if app_folder is None else app_folder
    checks: list[Check] = []
    try:
        settings = load_settings()
    except ConfigError as exc:
        checks.append(Check("Settings", Status.PROBLEM, str(exc), "Fix config.yaml."))
        settings = None
    else:
        found = find_config_file()
        where = str(found) if found is not None else "the defaults (no config.yaml)"
        checks.append(Check("Settings", Status.OK, f"read from {where}"))
    checks.append(fts5())
    checks.append(sqlite_version())
    if settings is None:
        names = ("Model", "Database", AGREE, "Disk space")
        checks.extend(Check(name, Status.SKIPPED, "the settings can't be read") for name in names)
    else:
        checks.append(model(settings, model_check or model_problem))
        checks.extend(index_checks(settings))
        checks.append(disk_space(settings.storage.db_path))
    checks.append(crashes(folder))
    return checks


def fts5() -> Check:
    """SQLite's full-text search, which the search by words and by name uses."""
    name = "Full-text search (SQLite FTS5)"
    conn = sqlite3.connect(":memory:")
    try:
        conn.execute("CREATE VIRTUAL TABLE probe USING fts5(text)")
    except sqlite3.Error:
        return Check(
            name,
            Status.PROBLEM,
            f"SQLite {sqlite3.sqlite_version} here has no FTS5.",
            "Use uv's Python 3.12, whose SQLite has it: `uv python install 3.12`, then `uv sync`.",
        )
    finally:
        conn.close()
    return Check(name, Status.OK, f"SQLite {sqlite3.sqlite_version}")


WAL_RESET_FIXED = (3, 51, 3)
"""The first SQLite release with the WAL-reset fix: a rare race between a checkpoint and a write
from another connection could drop pages (present since 3.7.0, found in 2026)."""
WAL_RESET_BACKPORTS = ((3, 50, 7), (3, 44, 6))
"""Older release lines that got the fix too, from these patch releases on."""


def has_wal_reset_bug(version: str) -> bool:
    """Whether this SQLite version (``"3.45.3"``) has the WAL-reset bug."""
    parts = tuple(int(part) for part in version.split(".")[:3])
    if parts >= WAL_RESET_FIXED:
        return False
    return not any(parts[:2] == fixed[:2] and parts >= fixed for fixed in WAL_RESET_BACKPORTS)


def sqlite_version(version: str = sqlite3.sqlite_version) -> Check:
    """SQLite's version: the app and the indexing worker write to the database at the same time
    (ADR-023), which the WAL-reset bug of older versions can turn into a damaged index."""
    name = "SQLite version"
    if has_wal_reset_bug(version):
        return Check(
            name,
            Status.WARNING,
            f"SQLite {version} has a rare bug that can damage the index while indexing runs "
            f"(fixed in {'.'.join(map(str, WAL_RESET_FIXED))}).",
            "Use uv's Python 3.12, which has a newer SQLite: `uv python install 3.12`, "
            "then `uv sync`.",
        )
    return Check(name, Status.OK, f"SQLite {version}")


def model(settings: Settings, problem_of: Callable[[Settings], str | None]) -> Check:
    name = "Model"
    try:
        problem = problem_of(settings)
    except ModelError as exc:
        problem = str(exc)
    if problem is None:
        return Check(name, Status.OK, f"{settings.models.embedder} is downloaded")
    if factory.needs_model(settings.search):
        return Check(name, Status.PROBLEM, problem, DOWNLOAD)
    # Search by words alone works without it; indexing still needs it.
    return Check(name, Status.WARNING, f"{problem} Indexing needs it.", DOWNLOAD)


def model_problem(settings: Settings) -> str | None:
    """What is missing from the model's files in the local cache, without loading the model."""
    models = settings.models
    spec = get_model(models.embedder)
    if models.backend == "onnx":
        from deepsearch.models.onnx import local_folder

        local_folder(spec, models.onnx_path)  # raises ModelError if a file is missing
        return None
    from huggingface_hub import snapshot_download

    try:
        snapshot_download(spec.name, revision=spec.revision, local_files_only=True)
    except Exception:  # the library raises several kinds for "not in the cache"
        return f"{spec.name} (version {spec.revision[:7]}) is not downloaded."
    return None


def index_checks(settings: Settings) -> list[Check]:
    """The database's own check, and whether the database and the vector index agree."""
    db_path = settings.storage.db_path
    if not db_path.is_file():
        detail = "nothing is indexed yet"
        hint = "Add folders in the app's Settings, or run `deepsearch index <folder>`."
        return [
            Check("Database", Status.SKIPPED, detail, hint),
            Check(AGREE, Status.SKIPPED, detail),
        ]
    try:
        conn = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True)
    except sqlite3.Error as exc:
        return [
            Check("Database", Status.PROBLEM, f"can't open {db_path}: {exc}"),
            Check(AGREE, Status.SKIPPED, "the database can't be opened"),
        ]
    try:
        return [integrity(conn, db_path), agreement(conn, settings)]
    finally:
        conn.close()


def integrity(conn: sqlite3.Connection, db_path: Path) -> Check:
    name = "Database"
    try:
        found = [str(row[0]) for row in conn.execute("PRAGMA integrity_check")]
    except sqlite3.Error as exc:
        found = [str(exc)]
    if found == ["ok"]:
        return Check(name, Status.OK, f"{db_path} passed SQLite's integrity check")
    return Check(
        name,
        Status.PROBLEM,
        f"{db_path} is damaged ({len(found)} problems, first: {found[0]})",
        "Run `deepsearch purge`, then index again.",
    )


def agreement(conn: sqlite3.Connection, settings: Settings) -> Check:
    """Every vector belongs to a chunk, and every indexed chunk has its vector: a read-only
    version of the check at the start of each indexing run (``ingest/pipeline.py``)."""
    try:
        with run_lock(settings.storage.db_path):
            return _compare(conn, settings.storage.vectors_path)
    except RunLockedError:
        return Check(AGREE, Status.SKIPPED, "an indexing run is in progress; check again after it")
    except (sqlite3.Error, VectorIndexError, OSError) as exc:
        return Check(AGREE, Status.PROBLEM, f"can't read the index: {exc}", REINDEX)


def _compare(conn: sqlite3.Connection, vectors_path: Path) -> Check:
    stored = catalog.index_model(conn)
    if stored is None:
        return Check(AGREE, Status.SKIPPED, "no file has been embedded yet")
    if not vectors_path.is_file():
        return Check(AGREE, Status.PROBLEM, f"the vector index is missing: {vectors_path}", REINDEX)
    index, _ = delta.open_index(vectors_path, dims=stored.dims)  # with its saved changes
    in_index = np.asarray(index.chunk_ids(), dtype=np.int64)
    leftovers = np.setdiff1d(in_index, catalog.chunk_ids(conn)).size
    needed, _ = catalog.indexed_chunks(conn)
    without = np.setdiff1d(needed, in_index).size
    if leftovers == 0 and without == 0:
        return Check(AGREE, Status.OK, f"{len(index):,} vectors, one for each indexed chunk")
    detail = f"{leftovers:,} vectors of deleted chunks, {without:,} chunks without a vector"
    return Check(AGREE, Status.WARNING, detail, REINDEX)


def disk_space(db_path: Path) -> Check:
    name = "Disk space"
    folder = next((p for p in (db_path.parent, *db_path.parents) if p.exists()), None)
    if folder is None:
        return Check(name, Status.SKIPPED, f"no folder of {db_path} exists")
    free = shutil.disk_usage(folder).free
    detail = f"{free / 1e9:,.1f} GB free where the index is"
    if free < MIN_FREE_BYTES:
        return Check(name, Status.WARNING, detail, "Free some space: indexing needs room to grow.")
    return Check(name, Status.OK, detail)


def crashes(app_folder: Path) -> Check:
    name = "Crash log"
    when = crash_log.last_entry(app_folder)
    if when is None:
        return Check(name, Status.OK, "no errors recorded")
    path = app_folder / crash_log.CRASH_LOG_NAME
    return Check(
        name,
        Status.WARNING,
        f"errors were recorded, the last on {_when(when)}: {path}",
        "It holds no file contents or searches, so it can go in a bug report.",
    )


def _when(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%d %H:%M")
