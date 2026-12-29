"""Whether this is the Microsoft Store's Unbury, and what is different there.

Windows installs, updates and removes a Store app itself, in a folder nobody may write to:

- the index, the settings and the search models go to the package's own data folder, which Windows
  deletes with the app. Written to the usual ``%LOCALAPPDATA%\\Unbury``, they would land in a
  private copy of it that other programs, such as Claude Desktop, can't see;
- shortcuts, the installer and "Start with Windows" are Windows' own;
- an AI assistant starts it by a command (:data:`ASSISTANT_COMMAND`), because the program's folder
  has the version in its name and changes with every update.
"""

import ctypes
import os
import sys
from functools import cache
from pathlib import Path

ASSISTANT_COMMAND = "unbury-mcp.exe"
"""Named in the package's manifest too (``scripts/build_store.py``)."""
NO_ROOM = 122  # ERROR_INSUFFICIENT_BUFFER


@cache
def family() -> str | None:
    """The package's family name, the same for every version; ``None`` outside a Store package."""
    if sys.platform != "win32":
        return None
    ask = ctypes.WinDLL("kernel32").GetCurrentPackageFamilyName
    length = ctypes.c_uint32(0)
    if ask(ctypes.byref(length), None) != NO_ROOM:
        return None
    name = ctypes.create_unicode_buffer(length.value)
    return name.value if ask(ctypes.byref(length), name) == 0 else None


def is_store() -> bool:
    return family() is not None


def data_folder(local: Path) -> Path | None:
    """The package's data folder in ``local`` (``%LOCALAPPDATA%``)."""
    name = family()
    return None if name is None else local / "Packages" / name / "LocalState"


def assistant_program(local: Path) -> Path:
    """Where Windows puts the command for AI assistants."""
    return local / "Microsoft" / "WindowsApps" / ASSISTANT_COMMAND


def keep_models_in(folder: Path) -> None:
    """Before anything loads the Hugging Face library, which reads these once: the
    models go to ``folder`` too, so that removing the Store's app removes them."""
    models = folder / "models"
    os.environ["HF_HOME"] = str(models)
    os.environ["HF_HUB_CACHE"] = str(models / "hub")
