"""Copying, replacing and deleting Unbury's own program folder.

The portable zip holds a list of its files (:data:`LIST_NAME`, written by
``scripts/build_portable.py``). Only files on that list are ever copied or deleted: someone may have
extracted the zip straight into Downloads, or saved a file of their own in the program's folder.
"""

import gc
import importlib
import os
import shutil
import tempfile
import time
from collections.abc import Callable, Iterable
from pathlib import Path, PureWindowsPath

LIST_NAME = "files.txt"
"""One line per file: its size in bytes, a tab, and its path in the folder."""
PROGRAM = "Unbury.exe"
OLD_PROGRAM = "DeepSearch.exe"
"""Before v1.2.0, when Unbury was called DeepSearch."""
NEW, OLD = ".new", ".old"
"""Added to the program folder's name while a new version is copied, and to the version it
replaces until the new one is in place."""


class ProgramFilesError(Exception):
    """The files can't be copied or replaced; the message says why, in plain words."""


def list_text(files: Iterable[tuple[str, int]]) -> str:
    return "".join(f"{size}\t{path}\n" for path, size in files)


def read_list(folder: Path) -> dict[str, int]:
    """The folder's own files and their sizes. ``ProgramFilesError`` if this isn't Unbury's
    folder, or the list names anything outside it."""
    files: dict[str, int] = {}
    try:
        for line in (folder / LIST_NAME).read_text(encoding="utf-8").splitlines():
            size, _, name = line.partition("\t")
            path = PureWindowsPath(name)
            if not name or path.drive or path.root or ".." in path.parts or ":" in name:
                raise ValueError(name)
            files[path.as_posix()] = int(size)
    except (OSError, ValueError) as exc:
        raise ProgramFilesError(f"{folder} isn't a complete Unbury folder.") from exc
    if PROGRAM not in files and OLD_PROGRAM not in files:
        raise ProgramFilesError(f"{folder} isn't a complete Unbury folder.")
    return files


def is_ours(folder: Path) -> bool:
    try:
        read_list(folder)
    except ProgramFilesError:
        return False
    return not is_link(folder)


def is_link(folder: Path) -> bool:
    """A link to another folder: deleting "in" it would delete there."""
    return folder.is_symlink() or folder.is_junction()


def version(folder: Path) -> str | None:
    """The version of Unbury in a program folder, from its package's own record."""
    found = sorted((folder / "lib").glob("deepsearch-*.dist-info"))
    return found[-1].name.removeprefix("deepsearch-").removesuffix(".dist-info") if found else None


def is_newer(a: str, b: str) -> bool:
    return _numbers(a) > _numbers(b)


def _numbers(version: str) -> tuple[int, ...]:
    parts: list[int] = []
    for part in version.split("."):
        digits = part[: len(part) - len(part.lstrip("0123456789"))]
        parts.append(int(digits or 0))
    return tuple(parts)


def install(source: Path, target: Path, on_share: Callable[[float], None]) -> None:
    """Copy ``source``'s files to ``target``, replacing the version there. ``on_share`` hears how
    much is done, 0 to 1. The new version is copied beside the old one first, so a full disk or a
    missing file changes nothing; then the folders change places, and back if that fails."""
    files = read_list(source)
    if target.exists() and not is_ours(target) and any(target.iterdir()):
        raise ProgramFilesError(f"{target} holds other files, so Unbury wasn't put there.")
    new, old = _beside(target, NEW), _beside(target, OLD)
    for leftover in (new, old):  # of an attempt that was cut off
        if leftover.exists():
            delete(leftover)
    try:
        _copy(source, new, files, on_share)
    except OSError as exc:
        delete(new)
        raise ProgramFilesError(f"The files couldn't be copied: {exc.strerror or exc}") from exc
    replaced = target.exists()
    try:
        if replaced:
            rename(target, old)
        try:
            rename(new, target)
        except OSError:
            if replaced:
                rename(old, target)
            raise
    except OSError as exc:
        delete(new)
        raise ProgramFilesError(
            "Another program is using Unbury's files. Unbury may still be indexing in the "
            "background: try again when it has finished."
        ) from exc
    if replaced:
        delete(old)


def recover(target: Path) -> None:
    """If the computer went off between the two renames, put the old version back."""
    old = _beside(target, OLD)
    if not target.exists() and is_ours(old):
        old.rename(target)


def delete(folder: Path) -> list[Path]:
    """Delete the folder's own files, and the folders that are empty after it. A file that is in
    use, such as the running program itself, is moved out to a new folder in Temp instead, which
    Windows allows. Files of anyone else stay. Returns the Temp folder if one was needed."""
    if is_link(folder):
        raise ProgramFilesError(f"{folder} is a link to another folder.")
    try:
        names = list(read_list(folder))
    except ProgramFilesError:
        names = []  # the copying stopped before the list, which is copied first: nothing is there
    moved: Path | None = None
    _let_go()
    for name in [*names, LIST_NAME]:
        path = folder / name
        try:
            path.unlink(missing_ok=True)
        except PermissionError:
            if moved is None:
                moved = Path(tempfile.mkdtemp(prefix="deepsearch-removed-"))
            rename(path, moved / name.replace("/", "-"))
    _delete_empty(folder)
    return [] if moved is None else [moved]


def _let_go() -> None:
    """Close the zips that Python keeps open to look up packages (``importlib.metadata``): when the
    program uninstalls itself, its own ``lib.zip`` is one, and Windows won't move an open file."""
    importlib.invalidate_caches()
    gc.collect()


def _delete_empty(folder: Path) -> None:
    for path, _, _ in os.walk(folder, topdown=False):
        try:
            Path(path).rmdir()
        except OSError:  # not empty: someone else's file is in it
            continue


def _beside(target: Path, suffix: str) -> Path:
    return target.with_name(target.name + suffix)


def _copy(
    source: Path, new: Path, files: dict[str, int], on_share: Callable[[float], None]
) -> None:
    new.mkdir(parents=True)
    shutil.copyfile(source / LIST_NAME, new / LIST_NAME)  # first: delete() goes by it
    total, done = sum(files.values()) or 1, 0
    made = {new}
    for name, size in files.items():
        destination = new / name
        if destination.parent not in made:
            destination.parent.mkdir(parents=True, exist_ok=True)
            made.add(destination.parent)
        shutil.copy2(source / name, destination)
        if destination.stat().st_size != size:
            raise OSError(f"{name} is damaged. Extract the zip again.")
        done += size
        on_share(done / total)


def rename(path: Path, to: Path, timeout: float = 20.0) -> None:
    """Windows refuses while a program in the folder still runs, or has the file open: one that is
    closing gets time."""
    deadline = time.monotonic() + timeout
    while True:
        try:
            path.rename(to)
            return
        except PermissionError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.2)
