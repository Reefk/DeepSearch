"""``deepsearch purge``: delete what DeepSearch made, to start again from zero. Never the user's
own files.

What goes (owner's decision, 2026-12-13): the index (database with its side files, the vector
index, the indexing lock), the crash log, and a ``service.json`` left by a service that stopped.
What stays: ``config.yaml`` (the folders chosen, the settings) and the desktop icon.

The downloaded models go only with ``--models``: they take minutes to download again. They live in
the Hugging Face cache, which other programs share, so only the folders of the models DeepSearch
knows (``models/installed.py``) are deleted, never the rest of that cache.
"""

import shutil
from dataclasses import dataclass
from pathlib import Path

from deepsearch.api import service_file
from deepsearch.core import crash_log
from deepsearch.core.config import Settings
from deepsearch.models.installed import known
from deepsearch.store import maintenance


@dataclass(frozen=True, slots=True)
class Item:
    """One thing purge deletes: a file, or a model's folder in the Hugging Face cache."""

    path: Path
    size: int
    model: str = ""
    """The model's name, for a model's folder."""


def index_items(settings: Settings, app_folder: Path) -> list[Item]:
    """The index's files and the app's records that exist now, the database first."""
    storage = settings.storage
    records = [
        app_folder / crash_log.CRASH_LOG_NAME,
        app_folder / f"{crash_log.CRASH_LOG_NAME}.1",
        service_file.service_file(),
    ]
    found = [*maintenance.index_files(storage.db_path, storage.vectors_path), *records]
    return [Item(path, path.stat().st_size) for path in found if path.is_file()]


def model_items(cache: Path | None = None) -> list[Item]:
    """The folders of DeepSearch's models in the Hugging Face cache (``models--<org>--<name>``)."""
    if cache is None:
        from huggingface_hub import constants

        cache = Path(constants.HF_HUB_CACHE)
    items: list[Item] = []
    for name in dict.fromkeys(version.name for version in known()):
        folder = cache / f"models--{name.replace('/', '--')}"
        if folder.is_dir():
            items.append(Item(folder, _folder_size(folder), model=name))
    return items


def delete(items: list[Item]) -> int:
    """Delete ``items``, in order; returns the bytes freed. On Windows a file in use can't be
    deleted (``PermissionError``): the database goes first, so a refusal leaves the index whole."""
    freed = 0
    for item in items:
        if item.model:
            shutil.rmtree(item.path)
        else:
            item.path.unlink(missing_ok=True)
        freed += item.size
    return freed


def _folder_size(folder: Path) -> int:
    """Bytes in the folder's files. The cache links snapshots to blobs; a link counts as nothing."""
    files = (path for path in folder.rglob("*") if path.is_file() and not path.is_symlink())
    return sum(path.stat().st_size for path in files)
