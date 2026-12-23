"""A message window for a desktop app that can't start.

Opened from its icon, the app has no console: without this, an error would look like a
double-click that did nothing. Standard library only, so it works even when the rest of
DeepSearch can't be loaded (a file is missing, or Windows blocked one).
"""

import ctypes
import sys
from pathlib import Path

TITLE = "DeepSearch"
CANT_LOAD = (
    "DeepSearch couldn't start: Windows couldn't load one of its files.\n\n"
    "A file may be missing, or Windows may have blocked it. Extract the DeepSearch zip again into "
    "a new folder and open it from there. Your index and settings are kept."
)
CANT_START = (
    "DeepSearch couldn't start because of an unexpected error.\n\n"
    "Try again, or restart the computer. The details, without any of your files' names or text, "
    "are in:\n{log}"
)
STOPPED = (
    "DeepSearch closed because of an unexpected error. Your index is kept: open it again.\n\n"
    "The details, without any of your files' names or text, are in:\n{log}"
)
MB_ICONERROR, MB_SETFOREGROUND, MB_TOPMOST = 0x10, 0x10000, 0x40000


def windowless(executable: str | None = None) -> bool:
    """Whether this is the Python without a console (``pythonw``), which can print nothing."""
    program = sys.executable if executable is None else executable
    return sys.platform == "win32" and Path(program).stem.lower() == "pythonw"


def show(text: str) -> None:
    """Show ``text`` in a message window and wait for OK. In a terminal it does nothing: the error
    is printed there."""
    if not windowless():
        return
    from deepsearch.desktop import splash

    splash.close()  # it would cover the message
    _message_box(text)


def _message_box(text: str) -> None:
    if sys.platform == "win32":
        flags = MB_ICONERROR | MB_SETFOREGROUND | MB_TOPMOST
        ctypes.WinDLL("user32").MessageBoxW(None, text, TITLE, flags)
