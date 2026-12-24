"""Where DeepSearch keeps its own files: one per-user folder (ADR-020).

The index and the per-user ``config.yaml`` live there, so every command, the local service and the
desktop window find the same index wherever they are started from:

- Windows: ``%LOCALAPPDATA%\\DeepSearch``
- elsewhere: ``$XDG_DATA_HOME/deepsearch``, else ``~/.local/share/deepsearch``
- ``$DEEPSEARCH_HOME`` overrides both (tests, portable installs).

It is read from the process environment, never from a config file: the config file may itself be
in this folder.
"""

import os
import sys
from collections.abc import Mapping
from pathlib import Path

ENV_HOME = "DEEPSEARCH_HOME"
DB_NAME = "deepsearch.db"
VECTORS_NAME = "vectors.usearch"
CONFIG_NAME = "config.yaml"
OLD_DATA_DIR = Path("data")
"""Where the index was before v0.4.0: ``data/`` under the folder a command ran from."""


def app_dir(environ: Mapping[str, str] | None = None, platform: str | None = None) -> Path:
    """The per-user folder. It isn't created here: a command that writes creates it."""
    env = os.environ if environ is None else environ
    if env.get(ENV_HOME):
        return Path(env[ENV_HOME])
    if (platform or sys.platform) == "win32":
        local = env.get("LOCALAPPDATA")
        base = Path(local) if local else Path.home() / "AppData" / "Local"
        return base / "DeepSearch"
    xdg = env.get("XDG_DATA_HOME")
    base = Path(xdg) if xdg else Path.home() / ".local" / "share"
    return base / "deepsearch"


def has_own_folder() -> bool:
    """Someone chose the per-user folder (``DEEPSEARCH_HOME``): a test or a developer."""
    return bool(os.environ.get(ENV_HOME))


def old_index(cwd: Path, db_path: Path) -> Path | None:
    """The database of an index from before v0.4.0 in ``cwd/data/``, if there is one and the
    settings don't already point at it (then it is simply in use)."""
    old = (cwd / OLD_DATA_DIR / DB_NAME).resolve()
    if old.is_file() and old != db_path.resolve():
        return old
    return None
