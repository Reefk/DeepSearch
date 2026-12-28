"""Taking over from DeepSearch, as Unbury was called before v1.2.0 (ADR-032).

The two names use different folders, shortcuts and entries in Settings → Apps, so to Windows they
are two programs. The installer makes them one: Unbury gets the index and settings, nothing is
indexed again, and the old program goes. In this order, so that a step that fails leaves a
DeepSearch that works, and "Try again" goes on from there:

1. Unbury's program is installed (``setup.py``);
2. :func:`move_data`: the old data folder is renamed, in one step, never copied file by file. An
   index the user keeps somewhere else stays there: the settings name its place;
3. Unbury's shortcuts are made, where the old ones were;
4. :func:`remove_program`: the old shortcuts, program and entry in Settings → Apps.

With ``DEEPSEARCH_HOME`` set (tests, a data folder of the user's own) nothing is taken over: an
index there has the same place under both names.
"""

import os
import sys
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

from deepsearch.core import crash_log, paths
from deepsearch.desktop import installed, program_files, shortcut
from deepsearch.desktop.program_files import ProgramFilesError

OLD_NAME = "DeepSearch"
"""The old program's folders, its entry in Settings → Apps, and its names in ``instance.py``."""
OLD_LINK = "DeepSearch.lnk"
OLD_FILES = ("DeepSearch-blue.ico", "DeepSearch.ico", "DeepSearch.mcpb")
"""What the old program made in its data folder that only it can use."""


@dataclass(frozen=True, slots=True)
class OldVersion:
    """What there is of DeepSearch on this computer."""

    data: Path
    """Its data folder, whether or not it exists."""
    has_data: bool
    """There is an index or settings in it to move."""
    program: Path | None
    """Its program folder, if it was installed (some only extracted the zip)."""
    version: str


def find() -> OldVersion | None:
    """The DeepSearch to take over from. ``None`` if there is none, or if both it and Unbury have
    been used here: then neither index may replace the other, and DeepSearch is left alone."""
    if sys.platform != "win32" or os.environ.get(paths.ENV_HOME):
        return None
    data = paths.app_dir().with_name(OLD_NAME)
    program = installed.program_folder().with_name(OLD_NAME)
    has_data = _is_used(data) and not program_files.is_link(data)
    if has_data and _is_used(paths.app_dir()):
        return None
    is_installed = program_files.is_ours(program)
    if not has_data and not is_installed:
        return None
    version = program_files.version(program) if is_installed else None
    return OldVersion(data, has_data, program if is_installed else None, version or "")


def _is_used(folder: Path) -> bool:
    return any((folder / name).is_file() for name in (paths.CONFIG_NAME, paths.DB_NAME))


def move_data(old: OldVersion) -> None:
    """Make DeepSearch's data folder Unbury's. Nothing has changed if it raises."""
    from deepsearch.core.config import ConfigError
    from deepsearch.core.settings_file import make_storage_relative

    new = paths.app_dir()
    if not _is_used(old.data) or _is_used(new):
        return  # an earlier try did it
    try:
        # Before the move: relative places are right in the old folder and in the new one.
        make_storage_relative(old.data / paths.CONFIG_NAME)
    except ConfigError as exc:
        raise ProgramFilesError(str(exc)) from exc
    _delete_records(new)  # this installer's own icon file is there already
    try:
        if new.exists():
            new.rmdir()
    except OSError as exc:
        raise ProgramFilesError(
            f"{new} holds other files. Move them to another folder, then press Try again."
        ) from exc
    try:
        program_files.rename(old.data, new)
    except OSError as exc:
        raise ProgramFilesError(
            "Another program is using DeepSearch's index. DeepSearch may still be indexing in the "
            "background: try again when it has finished."
        ) from exc
    for name in OLD_FILES:
        (new / name).unlink(missing_ok=True)


def _delete_records(folder: Path) -> None:
    """The files a program that was never used leaves in its data folder."""
    names = (shortcut.ICON_NAME, shortcut.MADE_FOR, *shortcut.OLD_ICON_NAMES, *OLD_FILES)
    logs = (crash_log.CRASH_LOG_NAME, f"{crash_log.CRASH_LOG_NAME}.1")
    for name in (*names, *logs):
        (folder / name).unlink(missing_ok=True)


def had_link(folder: str) -> bool:
    """Whether DeepSearch has a shortcut in this Windows folder (``shortcut.special_folder``)."""
    return (shortcut.special_folder(folder) / OLD_LINK).is_file()


def remove_program(old: OldVersion) -> list[Path]:
    """The last step. Returns the Temp folders that hold files still in use, as
    ``program_files.delete`` does."""
    for name in installed.ALL_LINKS:
        (shortcut.special_folder(name) / OLD_LINK).unlink(missing_ok=True)
    moved = program_files.delete(old.program) if old.program is not None else []
    installed.unregister(key_name=OLD_NAME)
    if old.data.is_dir() and not _is_used(old.data) and not program_files.is_link(old.data):
        _delete_records(old.data)
        with suppress(OSError):  # someone else's file is in it: it stays
            old.data.rmdir()
    return moved
