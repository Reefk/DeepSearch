"""DeepSearch as an installed program: its folder, its entry in Windows' Settings → Apps, and its
shortcuts. For this user only, so nothing needs an administrator.

- The program goes to ``%LOCALAPPDATA%\\Programs\\DeepSearch``, Windows' folder for programs a user
  installs for themselves. The index and settings stay where they are (``core/paths.py``).
- The entry in Settings → Apps is a key in the user's own part of the registry.
"""

import logging
import os
import subprocess
import sys
from pathlib import Path

from deepsearch.core import paths
from deepsearch.desktop import shortcut

log = logging.getLogger(__name__)

UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
KEY_NAME = "DeepSearch"
REMOVE_ARGUMENT = "uninstall"
WEBSITE = "https://github.com/Reefk/DeepSearch"
ALL_LINKS = ("Desktop", "Programs", shortcut.STARTUP)


def program_folder() -> Path:
    local = os.environ.get("LOCALAPPDATA")
    base = Path(local) if local else Path.home() / "AppData" / "Local"
    return base / "Programs" / "DeepSearch"


def running_from(folder: Path) -> bool:
    return os.path.normcase(Path(sys.executable).parent) == os.path.normcase(folder)


def register(folder: Path, version: str, size: int, *, key_name: str = KEY_NAME) -> None:
    """Add DeepSearch to Settings → Apps, or bring its entry up to date."""
    if sys.platform != "win32":
        return
    import winreg

    program = folder / "pythonw.exe"
    values: dict[str, str | int] = {
        "DisplayName": "DeepSearch",
        "DisplayVersion": version,
        "Publisher": "DeepSearch",
        "DisplayIcon": str(shortcut.write_icon(paths.app_dir())),
        "InstallLocation": str(folder),
        "URLInfoAbout": WEBSITE,
        "UninstallString": f'"{program}" -m deepsearch {REMOVE_ARGUMENT}',
        "EstimatedSize": size // 1024,  # in KB
        "NoModify": 1,
        "NoRepair": 1,
    }
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"{UNINSTALL_KEY}\{key_name}") as key:
        for name, value in values.items():
            kind = winreg.REG_DWORD if isinstance(value, int) else winreg.REG_SZ
            winreg.SetValueEx(key, name, 0, kind, value)


def unregister(*, key_name: str = KEY_NAME) -> None:
    if sys.platform != "win32":
        return
    import winreg

    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, rf"{UNINSTALL_KEY}\{key_name}")
    except FileNotFoundError:
        return


def make_links(folder: Path, *, desktop: bool | None) -> None:
    """Shortcuts to the program in ``folder``: always in the Start menu; on the Desktop if
    ``desktop``, and not if it is ``False`` (one left there would open the old folder).
    ``None``, an update: only where there is one already. "Start with Windows" stays as it was."""
    app_folder = paths.app_dir()
    python = folder / "pythonw.exe"
    on_desktop = shortcut.special_folder("Desktop") / shortcut.LINK_NAME
    in_menu = shortcut.special_folder("Programs") / shortcut.LINK_NAME
    wanted = {
        "Desktop": on_desktop.is_file() if desktop is None else desktop,
        "Programs": in_menu.is_file() if desktop is None else True,
    }
    if not wanted["Desktop"]:
        on_desktop.unlink(missing_ok=True)
    folders = tuple(name for name, on in wanted.items() if on)
    shortcut.make_links(app_folder, shortcut.launch(app_folder, python), folders)
    if shortcut.starts_with_windows():
        shortcut.set_start_with_windows(app_folder, True, python)
    # Else the program's first start would make both shortcuts itself.
    (app_folder / shortcut.MADE_FOR).write_text(f"{folder}\n", encoding="utf-8")


def delete_links() -> None:
    for name in ALL_LINKS:
        (shortcut.special_folder(name) / shortcut.LINK_NAME).unlink(missing_ok=True)


def start(folder: Path) -> None:
    """Open the installed app."""
    subprocess.Popen(
        [str(folder / "pythonw.exe"), "-m", "deepsearch", "app"], cwd=folder.parent, close_fds=True
    )


def delete_data() -> None:
    """The index, the settings and the search models: everything DeepSearch made. Files it doesn't
    know stay. ``PermissionError`` if a file is in use; the database goes first, so the index is
    then still whole."""
    from deepsearch.cli import purge
    from deepsearch.core.config import load_settings
    from deepsearch.core.settings_file import BACKUP_SUFFIX

    folder = paths.app_dir()
    config = folder / paths.CONFIG_NAME
    purge.delete([*purge.index_items(load_settings(), folder), *purge.model_items()])
    records = (
        config,
        config.with_name(config.name + BACKUP_SUFFIX),
        folder / shortcut.ICON_NAME,
        folder / shortcut.MADE_FOR,
        folder / NOT_WANTED,
    )
    for path in records:
        path.unlink(missing_ok=True)
    try:
        folder.rmdir()
    except OSError:
        log.info("Files of someone else are in DeepSearch's data folder; it stays")


NOT_WANTED = "run-without-installing.txt"
"""In the per-user folder: the extracted folder the user chose to run from, so that one doesn't ask
again at every start."""


def runs_without_installing(folder: Path) -> bool:
    try:
        return (paths.app_dir() / NOT_WANTED).read_text(encoding="utf-8").strip() == str(folder)
    except OSError:
        return False


def run_without_installing(folder: Path) -> None:
    paths.app_dir().mkdir(parents=True, exist_ok=True)
    (paths.app_dir() / NOT_WANTED).write_text(f"{folder}\n", encoding="utf-8")
