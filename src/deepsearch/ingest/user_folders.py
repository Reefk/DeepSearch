"""The user's own folders, Documents and Desktop: indexed before the rest (ADR-023).

Most of the files someone looks for are there, so the first indexing makes them searchable first.
On Windows the folders are asked of the system (:func:`deepsearch.desktop.shelllink.known_folder`),
because OneDrive often moves them (to ``C:\\Users\\me\\OneDrive\\Documents``, say); elsewhere
they are ``~/Documents`` and ``~/Desktop``. Pictures is left out until images are searched
(ROADMAP Phase 10).

A folder that can't be found is left out: the order is only a preference.
"""

import logging
import sys
from pathlib import Path

log = logging.getLogger(__name__)

NAMES = ("Documents", "Desktop")


def first_folders(platform: str | None = None, home: Path | None = None) -> tuple[Path, ...]:
    """The user's Documents and Desktop folders that exist."""
    home = Path.home() if home is None else home
    found: list[Path] = []
    for name in NAMES:
        folder = _known_folder(name) if (platform or sys.platform) == "win32" else None
        folder = folder or home / name
        if folder.is_dir():
            found.append(folder)
    return tuple(found)


def _known_folder(name: str) -> Path | None:
    """Where Windows keeps this folder, or ``None`` if it can't say."""
    if sys.platform != "win32":  # also tells the type checker to skip the rest elsewhere
        return None
    try:
        from deepsearch.desktop.shelllink import known_folder

        return known_folder(name)
    except OSError as exc:  # the call failed
        log.debug("Windows didn't say where %s is: %s", name, exc)
        return None
