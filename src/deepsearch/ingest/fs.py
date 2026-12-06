"""File-system helpers shared by the scanner, the extractors and hashing.

Two Windows details live here:

* **Long paths.** Classic Windows APIs stop at 260 characters unless long paths are switched on in
  the registry (they aren't by default). The extended-length form ``\\\\?\\C:\\...`` has no such
  limit, so every path handed to the OS goes through :func:`fs_path`.
* **File attributes.** Hidden/system files and OneDrive cloud-only placeholders are recognised from
  the attributes Windows returns while listing a folder, without opening the file, because opening
  a placeholder would make OneDrive download it.
"""

import os
import sys
from pathlib import Path

# Windows file attribute bits (winnt.h). Python's `stat` module doesn't define the cloud ones.
FILE_ATTRIBUTE_HIDDEN = 0x2
FILE_ATTRIBUTE_SYSTEM = 0x4
FILE_ATTRIBUTE_OFFLINE = 0x1000
FILE_ATTRIBUTE_RECALL_ON_OPEN = 0x40000
FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS = 0x400000

_HIDDEN_BITS = FILE_ATTRIBUTE_HIDDEN | FILE_ATTRIBUTE_SYSTEM
# Set on files whose content isn't on this disk: reading them would trigger a download.
_CLOUD_ONLY_BITS = (
    FILE_ATTRIBUTE_OFFLINE | FILE_ATTRIBUTE_RECALL_ON_OPEN | FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS
)


def fs_path(path: Path | str) -> str:
    """The string to give the OS for ``path``: absolute, and in long-path form on Windows."""
    # abspath cleans up ".." without following links; Path.resolve() would follow junctions.
    absolute = os.path.abspath(path)  # noqa: PTH100
    return extended_length(absolute) if sys.platform == "win32" else absolute


def extended_length(windows_path: str) -> str:
    """``C:\\a`` -> ``\\\\?\\C:\\a`` and ``\\\\server\\share`` -> ``\\\\?\\UNC\\server\\share``.

    The input must be absolute and normalized: Windows doesn't clean up ``..`` or ``/`` in this
    form. Already-extended paths are returned unchanged.
    """
    if windows_path.startswith("\\\\?\\"):
        return windows_path
    if windows_path.startswith("\\\\"):
        return "\\\\?\\UNC\\" + windows_path[2:]
    return "\\\\?\\" + windows_path


def file_attributes(st: os.stat_result) -> int:
    """Windows file attribute bits from a stat result; always 0 on Linux and macOS."""
    return getattr(st, "st_file_attributes", 0)


def is_hidden(name: str, attributes: int) -> bool:
    """Dot-names on every OS, plus the Windows hidden or system attribute."""
    return name.startswith(".") or bool(attributes & _HIDDEN_BITS)


def is_cloud_only(attributes: int) -> bool:
    """A placeholder whose content is still in the cloud (OneDrive "files on demand")."""
    return bool(attributes & _CLOUD_ONLY_BITS)
