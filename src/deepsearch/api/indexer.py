"""Indexing in the background, inside the service (owner, 2026-12-13): the app's Settings page
adds a folder, and the files are indexed while search keeps working.

One run at a time, on a thread of its own with its own database connection (SQLite connections
stay on their thread). It runs over all the folders in the settings and removes files of folders
taken off the list (``prune_outside_roots``). If the folders change during a run, one more run
follows it. ``stop`` asks the run to end after the current file; the work so far is saved.

The model is shared with search: ONNX Runtime and PyTorch both allow calls from two threads at
once, so a search during indexing just shares the CPU.

Progress keeps the current file's name in memory for the Settings page, which only the user sees;
it's never logged.
"""

import logging
import sqlite3
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal

from deepsearch.core.config import Settings
from deepsearch.ingest.pipeline import IndexingError, IndexingStopped, IndexReport, index_folders
from deepsearch.ingest.scanner import FoundFile
from deepsearch.models.embedder import Embedder
from deepsearch.models.registry import ModelError
from deepsearch.store.db import StoreError, connect

log = logging.getLogger(__name__)

State = Literal["idle", "running", "stopping", "done", "stopped", "failed"]


@dataclass(frozen=True, slots=True)
class Progress:
    state: State = "idle"
    checked: int = 0
    """Files looked at so far in this run."""
    embedded: int = 0
    """New or changed files read and embedded so far."""
    failed: int = 0
    current: str = ""
    """The name of the file just done (shown to the user only)."""
    message: str = ""
    """After a run: what it did, or why it failed, in plain words."""
    finished_at: float | None = None

    @property
    def active(self) -> bool:
        return self.state in ("running", "stopping")


class Indexer:
    """Runs ``index_folders`` in the background. ``settings`` and ``embedder`` are asked for at
    the start of each run, so a run always uses the current folder list."""

    def __init__(
        self,
        *,
        settings: Callable[[], Settings],
        embedder: Callable[[], Embedder],
    ) -> None:
        self._settings = settings
        self._embedder = embedder
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._again = False
        self._progress = Progress()

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def progress(self) -> Progress:
        with self._lock:
            return self._progress

    def start(self) -> bool:
        """Start a run. If one is running, another follows it (the folders may have changed);
        returns ``False`` then."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                self._again = True
                return False
            self._stop.clear()
            self._again = False
            self._progress = Progress(state="running")
            self._thread = threading.Thread(
                target=self._run, name="deepsearch-indexer", daemon=True
            )
            self._thread.start()
            return True

    def stop(self, timeout: float | None = None) -> bool:
        """Ask the run to stop after the current file; wait up to ``timeout`` seconds (``None``:
        don't wait). Returns whether no run is going on any more."""
        with self._lock:
            self._again = False
            if self._thread is None or not self._thread.is_alive():
                return True
            self._stop.set()
            self._progress = replace(self._progress, state="stopping")
            thread = self._thread
        if timeout is not None:
            thread.join(timeout)
        return not thread.is_alive()

    # --- the indexer's thread --------------------------------------------------------------------

    def _run(self) -> None:
        while True:
            final = self._once()
            with self._lock:
                if self._again and not self._stop.is_set():
                    self._again = False
                    self._progress = Progress(state="running")
                    continue
                self._progress = replace(final, finished_at=time.time())
                return

    def _once(self) -> Progress:
        settings = self._settings()
        roots = [Path(root).expanduser().resolve() for root in settings.index.roots]
        try:
            embedder = self._embedder()
            conn = connect(
                settings.storage.db_path, hebrew_prefixes=settings.search.hebrew_prefixes
            )
        except (ModelError, StoreError, sqlite3.Error, OSError) as exc:
            return Progress(state="failed", message=f"Indexing couldn't start: {exc}")
        try:
            report = index_folders(
                roots,
                conn=conn,
                embedder=embedder,
                settings=settings,
                on_file=self._on_file,
                on_embedded=self._on_embedded,
                should_stop=self._stop.is_set,
                prune_outside_roots=True,
            )
        except IndexingStopped:
            message = "Stopped. The files done so far are saved."
            return replace(self.progress(), state="stopped", current="", message=message)
        except (IndexingError, StoreError, sqlite3.Error, OSError) as exc:
            return Progress(state="failed", message=f"Indexing failed: {exc}")
        except Exception:
            log.exception("Indexing failed")
            return Progress(state="failed", message="Indexing failed unexpectedly; see the log.")
        finally:
            conn.close()
        return Progress(
            state="done",
            checked=report.found,
            embedded=report.embedded,
            failed=report.failed,
            message=summary(report),
        )

    def _on_file(self, found: FoundFile, report: IndexReport) -> None:
        with self._lock:
            self._progress = replace(
                self._progress,
                checked=self._progress.checked + 1,
                embedded=report.embedded,
                failed=report.failed,
                current=found.path.name,
            )

    def _on_embedded(self, path: Path, report: IndexReport) -> None:
        with self._lock:
            self._progress = replace(
                self._progress, embedded=report.embedded, failed=report.failed, current=path.name
            )


def summary(report: IndexReport) -> str:
    """One line on what a run did, for the Settings page."""
    parts = [f"{report.found:,} files checked"]
    if report.embedded:
        parts.append(f"{report.embedded:,} new or changed")
    if report.deleted:
        parts.append(f"{report.deleted:,} removed")
    if report.failed:
        parts.append(f"{report.failed:,} couldn't be read")
    if report.missing_roots:
        parts.append(f"{len(report.missing_roots)} folder(s) couldn't be reached")
    return "Up to date: " + ", ".join(parts) + "."
