"""Find the files to index under the indexed folders.

What is left out, and why:

* names matching ``sensitive``: files that usually hold keys, passwords or tokens;
* hidden files and folders: dot-names, and the Windows hidden or system attribute;
* names matching ``exclude`` (anywhere), and ``system_folders`` directly under a drive root;
* ``build_folders`` inside a code project: next to one of ``project_files``;
* symlinks and junctions: never followed, so a link back to a parent folder can't loop forever;
* OneDrive cloud-only placeholders: judged from the attributes alone, so nothing is downloaded;
* file types not in ``extensions``, and files over the size limit.

Only what listing a folder returns is used: no file is opened here. A folder that can't be read is
logged and skipped, and the scan goes on.
"""

import fnmatch
import logging
import os
import stat
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from deepsearch.core.config import IndexSettings
from deepsearch.ingest.fs import file_attributes, fs_path, is_cloud_only, is_hidden

logger = logging.getLogger(__name__)


class SkipReason(StrEnum):
    SENSITIVE = "may hold secrets (keys, passwords)"
    HIDDEN = "hidden"
    EXCLUDED = "excluded name"
    EXCLUDED_FOLDER = "excluded folder"
    SYSTEM_FOLDER = "system folder"
    BUILD_OUTPUT = "build output of a code project"
    LINK = "symlink or junction"
    CLOUD_ONLY = "cloud-only (not downloaded)"
    UNSUPPORTED = "unsupported type"
    TOO_LARGE = "too large"
    UNREADABLE = "unreadable"


@dataclass(frozen=True, slots=True)
class FoundFile:
    path: Path
    """Absolute path."""
    root: Path
    """The indexed folder it was found in."""
    ext: str
    """Lower case, without the dot."""
    size: int
    mtime_ns: int


@dataclass(frozen=True, slots=True)
class SkippedEntry:
    """A file or folder a rule left out (a folder that can't be read isn't reported)."""

    path: Path
    reason: SkipReason
    is_dir: bool
    size: int = 0
    """Bytes (from the folder listing: nothing is opened)."""
    mtime_ns: int = 0


@dataclass(frozen=True, slots=True)
class ScanRules:
    extensions: frozenset[str]
    exclude: tuple[str, ...]
    """Lower-case name patterns."""
    system_folders: frozenset[str]
    """Lower-case folder names."""
    max_file_size: int
    """Bytes."""
    sensitive: tuple[str, ...] = ()
    """Lower-case name patterns."""
    build_folders: frozenset[str] = frozenset()
    """Lower-case folder names."""
    project_files: tuple[str, ...] = ()
    """Lower-case name patterns."""
    excluded_folders: frozenset[str] = frozenset()
    """Full folder paths never scanned, compared as Windows does (``os.path.normcase``)."""

    @classmethod
    def from_settings(cls, settings: IndexSettings) -> "ScanRules":
        return cls(
            extensions=frozenset(ext.lower().removeprefix(".") for ext in settings.extensions),
            exclude=tuple(pattern.lower() for pattern in settings.exclude),
            system_folders=frozenset(name.lower() for name in settings.system_folders),
            max_file_size=int(settings.max_file_size_mb * 1024 * 1024),
            sensitive=tuple(pattern.lower() for pattern in settings.sensitive),
            build_folders=frozenset(name.lower() for name in settings.build_folders),
            project_files=tuple(pattern.lower() for pattern in settings.project_files),
            excluded_folders=frozenset(
                _compare_key(Path(os.path.abspath(folder.expanduser())))  # noqa: PTH100
                for folder in settings.exclude_folders
            ),
        )

    def is_excluded(self, name: str) -> bool:
        return _matches(name, self.exclude)

    def is_excluded_folder(self, path: Path) -> bool:
        return bool(self.excluded_folders) and _compare_key(path) in self.excluded_folders

    def is_sensitive(self, name: str) -> bool:
        return _matches(name, self.sensitive)

    def is_project(self, names: Iterable[str]) -> bool:
        """A folder holding one of these names is a code project's folder."""
        return any(_matches(name, self.project_files) for name in names)


def _matches(name: str, patterns: tuple[str, ...]) -> bool:
    lowered = name.lower()
    return any(fnmatch.fnmatchcase(lowered, pattern) for pattern in patterns)


def scan(
    roots: Iterable[Path],
    rules: ScanRules,
    skipped: Counter[SkipReason] | None = None,
    on_skip: Callable[[SkippedEntry], None] | None = None,
) -> Iterator[FoundFile]:
    """Yield every file to index under ``roots``, in a stable order (by name, depth first).

    ``skipped``, if given, counts what was left out and why; ``on_skip``, if given, is told about
    each file or folder a rule left out. A root inside another root is scanned once, so no file is
    found twice.
    """
    counts: Counter[SkipReason] = Counter() if skipped is None else skipped
    for root in outermost_roots(roots):
        if not Path(fs_path(root)).is_dir():
            raise NotADirectoryError(f"Not a folder: {root}")
        yield from _walk(root, rules, counts, on_skip)


def skip_reason(
    name: str,
    *,
    attributes: int,
    size: int,
    is_dir: bool,
    is_link: bool,
    at_drive_root: bool,
    rules: ScanRules,
    in_project: bool = False,
) -> SkipReason | None:
    """Why a folder entry is left out, or ``None`` to keep it. Decided from its listing alone:
    ``in_project`` says whether the folder it is listed in is a code project's folder."""
    if is_link:
        return SkipReason.LINK
    if rules.is_sensitive(name):
        return SkipReason.SENSITIVE
    if is_hidden(name, attributes):
        return SkipReason.HIDDEN
    if rules.is_excluded(name):
        return SkipReason.EXCLUDED
    if is_cloud_only(attributes):  # a folder too: listing it would make OneDrive fetch it
        return SkipReason.CLOUD_ONLY
    if is_dir:
        if at_drive_root and name.lower() in rules.system_folders:
            return SkipReason.SYSTEM_FOLDER
        if in_project and name.lower() in rules.build_folders:
            return SkipReason.BUILD_OUTPUT
        return None
    if _extension(name) not in rules.extensions:
        return SkipReason.UNSUPPORTED
    if size > rules.max_file_size:
        return SkipReason.TOO_LARGE
    return None


def _walk(
    root: Path,
    rules: ScanRules,
    skipped: Counter[SkipReason],
    on_skip: Callable[[SkippedEntry], None] | None,
) -> Iterator[FoundFile]:
    folders = [root]
    while folders:
        folder = folders.pop()
        try:
            with os.scandir(fs_path(folder)) as listing:
                entries = sorted(listing, key=lambda entry: entry.name)
        except OSError as exc:
            logger.warning("Skipping a folder that can't be read: %s (%s)", folder, exc.strerror)
            skipped[SkipReason.UNREADABLE] += 1
            continue

        at_drive_root = folder.parent == folder
        in_project = rules.is_project(entry.name for entry in entries)
        subfolders: list[Path] = []
        for entry in entries:
            path = folder / entry.name
            try:
                # On Windows this comes from the folder listing itself: no file is opened.
                st = entry.stat(follow_symlinks=False)
                is_dir = entry.is_dir(follow_symlinks=False)
                is_link = entry.is_symlink() or entry.is_junction()
            except OSError as exc:  # deleted or locked since the listing
                logger.warning("Skipping an entry that can't be read: %s (%s)", path, exc.strerror)
                skipped[SkipReason.UNREADABLE] += 1
                continue

            reason = skip_reason(
                entry.name,
                attributes=file_attributes(st),
                size=st.st_size,
                is_dir=is_dir,
                is_link=is_link,
                at_drive_root=at_drive_root,
                rules=rules,
                in_project=in_project,
            )
            if reason is None and is_dir and rules.is_excluded_folder(path):
                reason = SkipReason.EXCLUDED_FOLDER
            if reason is not None:
                logger.debug("Skipped (%s): %s", reason, path)
                skipped[reason] += 1
                if on_skip is not None:
                    on_skip(SkippedEntry(path, reason, is_dir, st.st_size, st.st_mtime_ns))
            elif is_dir:
                subfolders.append(path)
            else:
                yield FoundFile(path, root, _extension(entry.name), st.st_size, st.st_mtime_ns)

        folders.extend(reversed(subfolders))  # popped in name order


def check_file(path: Path, root: Path, rules: ScanRules) -> FoundFile | SkippedEntry | None:
    """What :func:`scan` of ``root`` would make of the file at ``path``, without listing the
    folders: the same rules, applied to the file and to each folder between it and ``root``
    (the watcher's jobs, ADR-023). ``None``: no file is there (gone, a folder now, or not under
    ``root``). A :class:`SkippedEntry` for a folder: a folder on the way is left out, and with it
    everything inside."""
    try:
        parts = path.relative_to(root).parts  # case-insensitive on Windows
    except ValueError:
        return None
    if not parts:
        return None
    folder = root
    for name in parts[:-1]:
        entry = folder / name
        try:
            st = os.lstat(fs_path(entry))
        except OSError:
            return None
        is_link = stat.S_ISLNK(st.st_mode) or entry.is_junction()
        if not is_link and not stat.S_ISDIR(st.st_mode):
            return None
        reason = skip_reason(
            name,
            attributes=file_attributes(st),
            size=st.st_size,
            is_dir=True,
            is_link=is_link,
            at_drive_root=folder.parent == folder,
            rules=rules,
            in_project=name.lower() in rules.build_folders and _in_project(folder, rules),
        )
        if reason is None and rules.is_excluded_folder(entry):
            reason = SkipReason.EXCLUDED_FOLDER
        if reason is not None:
            return SkippedEntry(entry, reason, True, st.st_size, st.st_mtime_ns)
        folder = entry
    try:
        st = os.lstat(fs_path(path))
    except OSError:
        return None
    is_link = stat.S_ISLNK(st.st_mode) or path.is_junction()
    if not is_link and stat.S_ISDIR(st.st_mode):
        return None
    reason = skip_reason(
        path.name,
        attributes=file_attributes(st),
        size=st.st_size,
        is_dir=False,
        is_link=is_link,
        at_drive_root=folder.parent == folder,
        rules=rules,
    )
    if reason is not None:
        return SkippedEntry(path, reason, False, st.st_size, st.st_mtime_ns)
    return FoundFile(path, root, _extension(path.name), st.st_size, st.st_mtime_ns)


def _in_project(folder: Path, rules: ScanRules) -> bool:
    """Whether ``folder`` is a code project's folder, from its listing."""
    try:
        with os.scandir(fs_path(folder)) as listing:
            return rules.is_project(entry.name for entry in listing)
    except OSError:
        return False


def _extension(name: str) -> str:
    return Path(name).suffix.lower().removeprefix(".")


def outermost_roots(roots: Iterable[Path]) -> list[Path]:
    """The roots as absolute paths, without those inside another root, in a stable order."""
    # abspath, not resolve(): a root that is itself a link stays as the user gave it.
    absolute = sorted({Path(os.path.abspath(root)) for root in roots}, key=_compare_key)  # noqa: PTH100
    kept: list[Path] = []
    for root in absolute:
        if not any(is_within(root, outer) for outer in kept):
            kept.append(root)
    return kept


def _compare_key(path: Path) -> str:
    return os.path.normcase(path)  # Windows paths are case-insensitive


def is_within(path: Path, folder: Path) -> bool:
    """``path`` is ``folder`` or inside it (case-insensitive on Windows). Absolute paths only."""
    inner, outer = _compare_key(path), _compare_key(folder)
    return inner == outer or inner.startswith(outer.rstrip(os.sep) + os.sep)
