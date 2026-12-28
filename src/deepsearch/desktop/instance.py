"""The one running app of a per-user folder: the names other Unbury processes know it by, and
closing it for an update or an uninstall. Light: it is used before the app's libraries load."""

import hashlib
import os
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

APP_NAME = "Unbury"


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
    assistants: str
    """The signal that ends every ``deepsearch mcp``: AI assistants keep it running for as long as
    they are open, and Windows won't replace a program that runs."""


def names(app_folder: Path, app_name: str = APP_NAME) -> Names:
    """``app_name``: what the app was called, to reach one from before v1.2.0."""
    folder = os.path.normcase(str(app_folder.resolve()))
    tag = hashlib.sha256(folder.encode("utf-8")).hexdigest()[:16]
    return Names(*(f"{app_name}.{what}.{tag}" for what in ("App", "Open", "Quit", "Assistants")))


def is_held(name: str) -> bool:
    if sys.platform != "win32":
        return False
    from deepsearch.desktop import winapi

    lock = winapi.single_instance(name)
    if lock is None:
        return True
    lock.release()
    return False


def close_running(app_folder: Path, timeout: float = 90.0, app_name: str = APP_NAME) -> bool:
    """Ask the running app to close, and wait: a run in progress saves its work first. ``True`` if
    none runs any more; ``False`` if it is too old to be asked, or didn't close in time."""
    if sys.platform != "win32":
        return True
    from deepsearch.desktop import winapi

    known = names(app_folder, app_name)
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


def end_when_asked(app_folder: Path) -> None:
    """For ``deepsearch mcp``: end this process when an update or an uninstall asks for it."""
    if sys.platform != "win32":
        return
    from deepsearch.desktop import winapi

    signal = winapi.Signal(names(app_folder).assistants)

    def wait() -> None:
        if signal.wait():
            os._exit(0)  # the main thread is blocked, reading what the assistant sends next

    threading.Thread(target=wait, name="end-when-asked", daemon=True).start()


@contextmanager
def assistants_ended(app_folder: Path, app_name: str = APP_NAME) -> Iterator[None]:
    """End every ``deepsearch mcp``, and any that an assistant starts again meanwhile."""
    if sys.platform != "win32":
        yield
        return
    from deepsearch.desktop import winapi

    signal = winapi.Signal(names(app_folder, app_name).assistants)
    signal.set()
    try:
        yield
    finally:
        signal.reset()
        signal.close()
