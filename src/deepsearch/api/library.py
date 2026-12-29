"""The Settings page's actions: which folders are searched, which are skipped, update or delete
the index (Phase 4 task 6).

Every change is checked first, saved to ``config.yaml`` (``core/settings_file.py``), given to the
running service (so "open" and "show in folder" follow the new list at once), and followed by a
background run (``api/indexer.py``) that indexes added folders and removes what left the list.

Folders are given as text (pasted in a browser, or picked in the desktop app's folder dialog),
so each is checked: a full path, an existing folder, not already covered.
"""

import logging
import os
import shutil
import sqlite3
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from pydantic import ValidationError

from deepsearch.api.checks import START_DELAY, Checks
from deepsearch.api.indexer import Indexer, Progress
from deepsearch.api.model_setup import ModelSetup
from deepsearch.api.security import inside_roots
from deepsearch.api.service import SearchService, ServiceError
from deepsearch.api.watcher import Change, Watcher
from deepsearch.core.config import AppearanceSettings, AssistantSettings, ConfigError
from deepsearch.core.settings_file import (
    save_appearance,
    save_assistants,
    save_folders,
    save_pause_on_battery,
)
from deepsearch.ingest.scanner import is_within
from deepsearch.models import installed
from deepsearch.store import disk_use, jobs, maintenance
from deepsearch.store.db import StoreError, connect
from deepsearch.store.jobs import NewJob, Priority
from deepsearch.store.run_lock import RunLockedError, run_lock

log = logging.getLogger(__name__)

MAX_PATH_CHARS = 1000
CLEAN_UP_ROOM = 2
"""Free disk space a clean-up needs, in sizes of the database: SQLite writes a tidy copy, then
copies it back through the write-ahead log."""


class FolderError(ServiceError):
    """A folder change that can't be made; the message says why, in plain words."""


class Library:
    def __init__(
        self,
        service: SearchService,
        indexer: Indexer,
        config_file: Path,
        model: ModelSetup | None = None,
    ) -> None:
        """``model``: the model's download on a first run (ADR-025); ``None`` when it is there."""
        self._service = service
        self._indexer = indexer
        self.config_file = config_file
        self._model = model
        self._checks: Checks | None = None
        self._watcher: Watcher | None = None
        self._cleaning = False
        """A clean-up holds the run lock: the page shouldn't take it for a run."""
        self._held: Literal["stopped", "deleted"] | None = None
        """Runs the user didn't ask for wait: after Stop, until the next scheduled check (else
        the next saved file would start again what was just stopped); after the index was
        deleted, until the user asks. Update or a change of the folders ends both."""

    @property
    def indexer(self) -> Indexer:
        return self._indexer

    def progress(self) -> Progress:
        """What the page shows: the model's download or load while it goes on (a first run),
        its failure until a run is asked for, else the indexing run's progress."""
        now = Progress() if self._cleaning else self._indexer.progress()
        if self._model is None:
            return now
        setup = self._model.status()
        if setup.active:
            return Progress(
                state="model",
                model_done=setup.done,
                model_total=setup.total,
                model_loading=setup.state == "loading",
            )
        if setup.state == "failed" and not now.active:
            return Progress(state="model_failed", message=setup.message)
        return now

    def retry_model(self) -> str:
        """ "Try again" after the model's download failed."""
        self._held = None
        if self._model is not None:
            self._model.start()
        if self.roots:
            self._indexer.start(again=False)  # waits for the model, then indexes
        return "Downloading the search model again."

    @property
    def roots(self) -> list[Path]:
        return list(self._service.settings.index.roots)

    def offline_roots(self) -> list[Path]:
        """The folders that can't be reached right now (an unplugged drive)."""
        return self._service.offline_roots()

    @property
    def excluded(self) -> list[Path]:
        return list(self._service.settings.index.exclude_folders)

    @property
    def pause_on_battery(self) -> bool:
        return self._service.settings.index.pause_on_battery

    def set_pause_on_battery(self, on: bool) -> str:
        """Saved in config.yaml, where the indexing worker reads it within seconds, even while
        it is paused."""
        try:
            save_pause_on_battery(self.config_file, on)
        except (ConfigError, OSError) as exc:
            raise FolderError(f"Couldn't save the settings to {self.config_file}: {exc}") from exc
        current = self._service.settings.index
        self._service.update_index_settings(current.model_copy(update={"pause_on_battery": on}))
        if on:
            return "Indexing now pauses while this computer runs on battery."
        return "Indexing now goes on on battery too."

    @property
    def appearance(self) -> AppearanceSettings:
        return self._service.settings.appearance

    def set_appearance(self, name: str, value: str) -> None:
        """Change one choice of how the window looks: ``theme``, ``text_size`` or ``accent``."""
        try:
            chosen = AppearanceSettings.model_validate(
                {**self.appearance.model_dump(), name: value}
            )
        except ValidationError as exc:
            raise FolderError("That isn't one of the choices.") from exc
        try:
            save_appearance(self.config_file, chosen)
        except (ConfigError, OSError) as exc:
            raise FolderError(f"Couldn't save the settings to {self.config_file}: {exc}") from exc
        self._service.update_appearance(chosen)

    @property
    def always_skipped(self) -> list[str]:
        """Names skipped wherever they are (``index.exclude``), shown on the Settings page."""
        return list(self._service.settings.index.exclude)

    # --- searched folders ------------------------------------------------------------------------

    def add_folder(self, text: str) -> str:
        folder = parse_folder(text)
        roots = self.roots
        for root in roots:
            if _same(folder, root):
                raise FolderError(f"{folder} is already in the list.")
            if is_within(folder, root):
                raise FolderError(f"{folder} is already searched: it's inside {root}.")
        inside = [root for root in roots if is_within(root, folder)]
        kept = [root for root in roots if root not in inside]
        excluded = [path for path in self.excluded if not _same(path, folder)]
        self._save([*kept, folder], excluded)
        message = f"Added {folder}. Indexing it now."
        if inside:
            message += " It holds " + ", ".join(str(root) for root in inside) + ", now part of it."
        return message

    def remove_folder(self, text: str) -> str:
        folder = _known(text, self.roots, "isn't in the list of searched folders")
        roots = [root for root in self.roots if not _same(root, folder)]
        # Skipped folders inside it mean nothing any more.
        excluded = [path for path in self.excluded if not is_within(path, folder)]
        self._save(roots, excluded)
        return f"Removed {folder}. Its files are leaving the index (your files aren't touched)."

    # --- skipped folders -------------------------------------------------------------------------

    def exclude_folder(self, text: str) -> str:
        folder = parse_folder(text)
        roots = self.roots
        if any(_same(folder, root) for root in roots):
            raise FolderError(f"{folder} is a searched folder: remove it from that list instead.")
        if not any(is_within(folder, root) for root in roots):
            raise FolderError(f"{folder} isn't inside a searched folder, so it isn't indexed.")
        excluded = self.excluded
        if any(_same(folder, path) or is_within(folder, path) for path in excluded):
            raise FolderError(f"{folder} is already skipped.")
        excluded = [path for path in excluded if not is_within(path, folder)]
        self._save(roots, [*excluded, folder])
        return f"{folder} will be skipped. Its files are leaving the index."

    def include_folder(self, text: str) -> str:
        folder = _known(text, self.excluded, "isn't in the list of skipped folders")
        self._save(self.roots, [path for path in self.excluded if not _same(path, folder)])
        return f"{folder} is searched again. Indexing it now."

    # --- what AI assistants may see (ADR-031) ----------------------------------------------------

    @property
    def assistants(self) -> AssistantSettings:
        return self._service.settings.assistants

    def set_assistants(self, on: bool) -> str:
        self._save_assistants(self.assistants.model_copy(update={"enabled": on}))
        if not on:
            return "AI assistants can no longer search your files."
        if not self.assistants.folders:
            return "Turned on. Now choose the folders AI assistants may search."
        return "AI assistants can now search the folders below."

    def share_folder(self, text: str) -> str:
        folder = parse_folder(text)
        shared = self.assistants.folders
        if any(is_within(folder, there) for there in shared):
            raise FolderError(f"{folder} is already shared.")
        if not inside_roots(folder, self.roots):
            raise FolderError(f"{folder} isn't inside a searched folder. Add it there first.")
        if inside_roots(folder, self.excluded):
            raise FolderError(f"{folder} is skipped, so there's nothing in it to share.")
        kept = [there for there in shared if not is_within(there, folder)]
        self._save_assistants(self.assistants.model_copy(update={"folders": [*kept, folder]}))
        return f"AI assistants may now search {folder}."

    def unshare_folder(self, text: str) -> str:
        folder = _known(text, self.assistants.folders, "isn't shared")
        kept = [there for there in self.assistants.folders if not _same(there, folder)]
        self._save_assistants(self.assistants.model_copy(update={"folders": kept}))
        return f"AI assistants can no longer search {folder}."

    def _save_assistants(self, chosen: AssistantSettings) -> None:
        try:
            save_assistants(self.config_file, chosen)
        except (ConfigError, OSError) as exc:
            raise FolderError(f"Couldn't save the settings to {self.config_file}: {exc}") from exc
        self._service.update_assistant_settings(chosen)

    # --- the index -------------------------------------------------------------------------------

    def update(self) -> str:
        if not self.roots:
            raise FolderError("Add a folder first: there's nothing to index.")
        self._held = None
        if self._indexer.start():
            return "Indexing: new and changed files are read; unchanged ones are skipped."
        return "Indexing is already running; it will run once more when it finishes."

    def check(self) -> bool:
        """A scheduled check of the folders (:mod:`deepsearch.api.checks`): starts a run if there
        are folders and none goes on. Returns whether it started one."""
        if not self.roots or self._held == "deleted":
            return False
        self._held = None
        return self._indexer.start(again=False)

    def keep_up_to_date(self, first_check_after: float = START_DELAY) -> None:
        """Keep the index up to date while the app runs (ADR-023): check the folders shortly
        after it starts and every few hours, and watch them for changes (settings).

        If the files must be embedded again (the model changed, or such a run was cut short),
        that run starts at once, even with the start-up check turned off (step 9)."""
        if self._model is not None:
            self._model.start()  # a first run: the model downloads while folders are added
        if self._checks is None:
            self._start_rebuild()
            self._checks = Checks(
                self.check, lambda: self._service.settings.index, first_after=first_check_after
            )
            self._checks.start()
        if self._watcher is None and self._service.settings.index.watch:
            self._watcher = Watcher(lambda: self._service.settings, self.changed, self._check_all)
            self._watcher.start()

    def _start_rebuild(self) -> None:
        try:
            needed = self._service.needs_rebuild()  # not the service's connection: another thread
        except (StoreError, sqlite3.Error) as exc:
            log.warning("Couldn't tell whether the index needs new vectors: %s", exc)
            return
        if needed and self.roots:
            log.info("Every file needs new vectors: embedding them again now")
            self._indexer.start(again=False)

    def changed(self, changes: Sequence[Change]) -> None:
        """Files the watcher saw change: queued first in line, and a run of the queued files
        starts (or follows the run going on). While runs are held, nothing is queued: the run that
        ends the hold checks every folder."""
        if self._held is not None:
            return
        settings = self._service.settings
        queued = [
            NewJob(
                str(change.path),
                Priority.WATCHER,
                _size(change.path),
                from_path=None if change.from_path is None else str(change.from_path),
            )
            for change in changes
        ]
        try:
            conn = connect(
                settings.storage.db_path, hebrew_prefixes=settings.search.hebrew_prefixes
            )
            try:
                jobs.add(conn, queued)
            finally:
                conn.close()
        except (StoreError, sqlite3.Error, OSError) as exc:
            log.warning("Couldn't queue the changed files (%s); checking every folder", exc)
            self._indexer.start()
            return
        self._indexer.start(only_queued=True)

    def _check_all(self) -> None:
        """The watcher saw a folder change: check every folder, after the run going on too (it
        may have listed that folder already)."""
        if self.roots and self._held is None:
            self._indexer.start()

    def quit(self, timeout: float | None = None) -> bool:
        """The app or service ends: end the scheduled checks, the watcher and the run, and a model
        download that goes on (a Stop on the page leaves these be, except the run)."""
        if self._model is not None:
            self._model.stop()
        if self._checks is not None:
            self._checks.stop()
        if self._watcher is not None:
            self._watcher.stop()
            self._watcher = None
        return self._indexer.stop(timeout)

    def stop(self, timeout: float | None = None) -> bool:
        """The user's Stop: end the run going on. The app keeps watching the folders and checking
        them on schedule; saved files alone start no run until then (``_held``)."""
        self._held = "stopped"
        return self._indexer.stop(timeout)

    def index_size(self) -> disk_use.IndexSize | None:
        """What each part of the index takes on the disk; ``None`` without an index."""
        storage = self._service.settings.storage
        return disk_use.measure(storage.db_path, storage.vectors_path)

    def clean_up(self) -> str:
        """Give the space the index no longer uses back to the disk (``deepsearch compact``).
        Search goes on meanwhile. It holds the run lock, so no run writes the index during it; a
        run asked for meanwhile follows it. Takes a while: call it on a thread of its own."""
        storage = self._service.settings.storage
        db_path = storage.db_path
        if not db_path.exists():
            raise FolderError("There is no index yet, so there's nothing to clean up.")
        needed = CLEAN_UP_ROOM * maintenance.size_on_disk(db_path)
        if shutil.disk_usage(db_path.parent).free < needed:
            raise FolderError(
                f"Cleaning up needs about {needed / 1_000_000:,.0f} MB of free disk space while "
                "it works, and there is less. Nothing was changed."
            )
        try:
            with run_lock(db_path):
                self._cleaning = True
                try:
                    conn = connect(
                        db_path, hebrew_prefixes=self._service.settings.search.hebrew_prefixes
                    )
                    try:
                        done = maintenance.compact(conn, db_path)
                    finally:
                        conn.close()
                finally:
                    self._cleaning = False
        except RunLockedError:
            raise FolderError(
                "Indexing is running. Clean up when it's done, or press Stop first."
            ) from None
        except (StoreError, sqlite3.Error, OSError) as exc:
            raise FolderError(f"Couldn't clean up: {exc}. The index is as it was.") from exc
        self._indexer.progress()  # starts a run that was asked for meanwhile
        if done.freed < 100_000:
            return "The index is already tidy: there was nothing to give back."
        return f"Cleaned up: {done.freed / 1_000_000:,.1f} MB given back to the disk."

    def remove_old_models(self) -> str:
        """Delete Unbury's models that the settings don't use (:meth:`models`)."""
        removed, freed = installed.remove_old(self._service.settings)
        left = self.models().old
        if left:
            names = ", ".join(model.name for model in left)
            raise FolderError(
                f"Couldn't remove {names}: another program may be using it. "
                f"{freed / 1_000_000:,.0f} MB were given back."
            )
        if not removed:
            return "There are no old models to remove."
        count = "1 old model" if len(removed) == 1 else f"{len(removed)} old models"
        return f"Removed {count}: {freed / 1_000_000:,.0f} MB given back to the disk."

    def models(self) -> installed.Models:
        """Unbury's models on this computer, in use and old (slow the first time)."""
        return installed.find(self._service.settings)

    def delete_index(self) -> str:
        """Delete everything the index holds; the folder lists stay. The caller stops indexing
        first (it can take a moment), on another thread than the service's."""
        if self._indexer.running:
            raise FolderError("Indexing is still stopping; try again in a moment.")
        self._held = "deleted"  # before the files go: no run may start in between
        try:
            self._service.delete_index()
        except ServiceError:
            self._held = "stopped"  # the index is still there
            raise
        return "The index is deleted (your files aren't touched). Press Update to build it again."

    # ---------------------------------------------------------------------------------------------

    def _save(self, roots: Sequence[Path], excluded: Sequence[Path]) -> None:
        try:
            save_folders(self.config_file, roots, excluded)
        except (ConfigError, OSError) as exc:
            raise FolderError(f"Couldn't save the settings to {self.config_file}: {exc}") from exc
        current = self._service.settings.index
        self._service.update_index_settings(
            current.model_copy(update={"roots": list(roots), "exclude_folders": list(excluded)})
        )
        # A folder that is no longer searched stops being shared for good: searched again one day,
        # it must not be shared without the user choosing it.
        shared = self.assistants.folders
        kept = [f for f in shared if inside_roots(f, roots) and not inside_roots(f, excluded)]
        if kept != shared:
            self._save_assistants(self.assistants.model_copy(update={"folders": kept}))
        self._held = None
        if self._watcher is not None:
            self._watcher.refresh()
        if roots or current.roots:
            self._indexer.start()


def parse_folder(text: str) -> Path:
    """A folder from text the user typed or pasted: quotes and spaces around it are dropped,
    ``~`` is the home folder. It must be a full path to an existing folder."""
    cleaned = text.strip().strip('"').strip("'").strip()
    if not cleaned:
        raise FolderError("Write or paste a folder's full path.")
    if len(cleaned) > MAX_PATH_CHARS:
        raise FolderError("That path is too long.")
    path = Path(cleaned).expanduser()
    if not path.is_absolute():
        raise FolderError(f"Write the full path, like {_example()}.")
    try:
        if not path.is_dir():
            reason = "isn't a folder" if path.exists() else "doesn't exist"
            raise FolderError(f"{path} {reason}.")
        return path.resolve()
    except OSError as exc:
        raise FolderError(f"Can't open {path}: {exc.strerror or exc}") from exc


def _known(text: str, folders: Sequence[Path], missing: str) -> Path:
    """One of ``folders``, named by text (it may no longer exist on disk, e.g. an unplugged
    drive, and can still be removed)."""
    cleaned = text.strip().strip('"').strip()
    for folder in folders:
        if _same(Path(cleaned), folder):
            return folder
    raise FolderError(f"{cleaned} {missing}.")


def _size(path: Path) -> int:
    """Bytes, for the queue's order (smallest first); 0 for a file that is gone."""
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _same(a: Path, b: Path) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))  # noqa: PTH100


def _example() -> str:
    return r"C:\Users\me\Documents" if os.name == "nt" else "/home/me/Documents"
