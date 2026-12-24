"""The one running app of a per-user folder: the names other DeepSearch processes know it by, and
closing it for an update or an uninstall. Light: it is used before the app's libraries load."""

import hashlib
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path

APP_NAME = "DeepSearch"


@dataclass(frozen=True, slots=True)
class Names:
    """For one per-user folder: one app runs per folder (owner, 2026-12-13), so an app on another
    folder, like the Windows smoke test's, neither blocks nor opens the user's app."""

    lock: str
    """Held while the app runs."""
    open: str
    """The message a second start sends: "open your window"."""
    quit: str
    """The message an update sends: "close". Also a lock the app holds, which says that it knows
    this message: versions before v0.14.0 don't."""


def names(app_folder: Path) -> Names:
    folder = os.path.normcase(str(app_folder.resolve()))
    tag = hashlib.sha256(folder.encode("utf-8")).hexdigest()[:16]
    return Names(*(f"{APP_NAME}.{what}.{tag}" for what in ("App", "Open", "Quit")))


def is_held(name: str) -> bool:
    if sys.platform != "win32":
        return False
    from deepsearch.desktop import winapi

    lock = winapi.single_instance(name)
    if lock is None:
        return True
    lock.release()
    return False


def close_running(app_folder: Path, timeout: float = 90.0) -> bool:
    """Ask the running app to close, and wait: a run in progress saves its work first. ``True`` if
    none runs any more; ``False`` if it is too old to be asked, or didn't close in time."""
    if sys.platform != "win32":
        return True
    from deepsearch.desktop import winapi

    known = names(app_folder)
    if not is_held(known.lock):
        return True
    if not is_held(known.quit):
        return False
    winapi.send_to_running(known.quit)
    deadline = time.monotonic() + timeout
    while is_held(known.lock):
        if time.monotonic() > deadline:
            return False
        time.sleep(0.1)
    return True
