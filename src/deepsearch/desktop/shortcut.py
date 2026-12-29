"""``deepsearch desktop-icon``: a Unbury icon on the Desktop and in the Start menu, which starts
the desktop app with a double-click (and, when it already runs, opens its window).

- The icon picture is the tray icon (``icon.py``) saved as a ``.ico`` file in the per-user folder.
- The shortcut runs ``pythonw.exe -m deepsearch app``: ``pythonw`` is the Python that opens no
  console window, from the same environment as this command, so it finds the same Unbury.
- Windows makes the ``.lnk`` files itself, through its Unicode API (``shelllink.py``), so any
  folder name works.
- The portable build (ADR-025) makes them itself on its first start (:func:`first_start`): its
  users never open a terminal.
"""

import logging
import struct
import sys
from dataclasses import dataclass, replace
from functools import cache
from pathlib import Path

from deepsearch.core import store_package
from deepsearch.desktop import icon

log = logging.getLogger(__name__)

ICON_NAME = "Unbury-page.ico"
"""A new drawing needs a new file name. The taskbar keeps the picture it has for an app until its
shortcut names another file, so with the same name it went on showing the old one."""
OLD_ICON_NAMES = ("Unbury.ico", "Unbury-blue.ico")
LINK_NAME = "Unbury.lnk"
ICON_SIZES = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)
"""Windows picks the size it needs for the screen's scaling and the view (small to extra large)."""
APP_ARGUMENTS = "-m deepsearch app"
DESCRIPTION = "Search your files with Unbury"
PORTABLE_EXE = "Unbury.exe"
PORTABLE_PATH_FILE = "python3*._pth"
"""Both beside the running Python only in the portable build (``scripts/build_portable.py``).
The ``._pth`` file is needed too: Windows names ignore case, and a developer's environment has
the ``deepsearch.exe`` launcher beside its Python."""
MADE_FOR = "shortcuts-made-for.txt"
"""In the per-user folder: the portable folder the shortcuts were made for."""
FOLDERS = ("Desktop", "Programs")
STARTUP = "Startup"
"""Windows opens the shortcuts in this folder when the user signs in."""
APP_ID = "Unbury.App"
"""The app's ID for Windows (AppUserModelID): the running app and its shortcuts share it, so the
taskbar shows Unbury's name and icon instead of Python's."""


class ShortcutError(Exception):
    """A shortcut couldn't be made; the message says why."""


@dataclass(frozen=True, slots=True)
class Launch:
    """What the shortcut runs."""

    program: Path
    arguments: str
    folder: Path
    """The folder it starts in."""


@cache  # drawing it takes seconds, and an install needs it several times
def ico_file(sizes: tuple[int, ...] = ICON_SIZES) -> bytes:
    """A ``.ico`` file holding the icon at each of ``sizes``: a directory of images, then the
    images (each a 32-bit bitmap with alpha, as ``icon.icon_resource`` makes them)."""
    images = [icon.icon_resource(size) for size in sizes]
    header = struct.pack("<HHH", 0, 1, len(images))  # reserved, type 1 = icon, count
    offset = len(header) + 16 * len(images)
    entries = b""
    for size, image in zip(sizes, images, strict=True):
        side = 0 if size >= 256 else size  # one byte: 0 means 256
        # width, height, colours (0 = more than 256), reserved, planes, bits per pixel, size, where
        entries += struct.pack("<BBBBHHII", side, side, 0, 0, 1, 32, len(image), offset)
        offset += len(image)
    return header + entries + b"".join(images)


def launch(app_folder: Path, python: Path | None = None) -> Launch:
    """``pythonw.exe -m deepsearch app`` from the Python running now; plain ``python.exe`` if
    there is no ``pythonw.exe`` beside it (then a console window shows too)."""
    current = Path(sys.executable) if python is None else python
    windowless = current.with_name("pythonw.exe")
    program = windowless if windowless.is_file() else current
    return Launch(program, APP_ARGUMENTS, app_folder)


def make_links(app_folder: Path, target: Launch, folders: tuple[str, ...] = FOLDERS) -> list[Path]:
    """The icon file and a shortcut in each of ``folders``; ``ShortcutError`` or ``OSError``."""
    icon_file = write_icon(app_folder)
    return [create_link(special_folder(name) / LINK_NAME, target, icon_file) for name in folders]


def is_portable(executable: Path | None = None) -> bool:
    """Running from the portable build's folder. Not in the Store's app, which has the same files:
    Windows makes its shortcuts, and installs and removes it."""
    if store_package.is_store():
        return False
    current = Path(sys.executable) if executable is None else executable
    folder = current.parent
    return (folder / PORTABLE_EXE).is_file() and any(folder.glob(PORTABLE_PATH_FILE))


def first_start(app_folder: Path, executable: Path | None = None) -> list[Path]:
    """The portable build's shortcuts, made on its first start, and again after its folder
    moved (the old ones would point nowhere). Made once per folder: a shortcut the user
    deleted stays deleted. Never fails the start: a problem is logged. Returns what it made."""
    current = Path(sys.executable) if executable is None else executable
    if sys.platform != "win32" or not is_portable(current):
        return []
    record = app_folder / MADE_FOR
    folder = str(current.parent)
    try:
        folders = FOLDERS
        if record.is_file() and record.read_text(encoding="utf-8").strip() == folder:
            if (app_folder / ICON_NAME).is_file():
                return []
            # A new version unpacked over the old one, with a new icon: only the shortcuts there.
            folders = tuple(n for n in FOLDERS if (special_folder(n) / LINK_NAME).is_file())
        made = make_links(app_folder, launch(app_folder, current), folders)
        if starts_with_windows():
            set_start_with_windows(app_folder, True, current)  # the new folder's program
        delete_old_icons(app_folder)
        record.write_text(folder + "\n", encoding="utf-8")
    except (ShortcutError, OSError) as exc:
        log.warning("Couldn't make the Unbury shortcuts: %s", exc)
        return []
    log.info("Made the Unbury shortcuts on the Desktop and in the Start menu")
    return made


def starts_with_windows() -> bool:
    """Whether Windows opens Unbury at sign-in: its shortcut is in the Startup folder. The
    folder is the only record, so removing the shortcut by hand counts too."""
    return (special_folder(STARTUP) / LINK_NAME).is_file()


def set_start_with_windows(app_folder: Path, on: bool, python: Path | None = None) -> None:
    """Put Unbury's shortcut in the Startup folder, or take it out. It starts without opening
    its window. ``ShortcutError`` or ``OSError`` if Windows refuses."""
    link = special_folder(STARTUP) / LINK_NAME
    if not on:
        link.unlink(missing_ok=True)
        return
    target = replace(launch(app_folder, python), arguments=f"{APP_ARGUMENTS} --hidden")
    create_link(link, target, write_icon(app_folder))


def write_icon(app_folder: Path) -> Path:
    """Save the icon in the per-user folder, where it stays as long as Unbury's data does."""
    app_folder.mkdir(parents=True, exist_ok=True)
    path = app_folder / ICON_NAME
    path.write_bytes(ico_file())
    return path


def delete_old_icons(app_folder: Path) -> None:
    """Earlier versions' icon files. Only once every shortcut names the new one."""
    for name in OLD_ICON_NAMES:
        (app_folder / name).unlink(missing_ok=True)


def special_folder(name: str) -> Path:
    """A Windows folder: ``Desktop`` (moved by OneDrive on some PCs, so it is asked for, not
    guessed), ``Programs`` (the Start menu's) or ``Startup``."""
    if sys.platform != "win32":
        raise ShortcutError("Desktop shortcuts are made on Windows only.")
    from deepsearch.desktop import shelllink

    try:
        return shelllink.known_folder(name)
    except OSError as exc:
        raise ShortcutError(f"Windows didn't say where the {name} folder is: {exc}") from exc


def create_link(link: Path, target: Launch, icon_file: Path) -> Path:
    """Make (or replace) the shortcut ``link``."""
    if sys.platform != "win32":
        raise ShortcutError("Desktop shortcuts are made on Windows only.")
    from deepsearch.desktop import shelllink

    link.parent.mkdir(parents=True, exist_ok=True)
    try:
        shelllink.save_link(
            link,
            program=target.program,
            arguments=target.arguments,
            folder=target.folder,
            icon=icon_file,
            description=DESCRIPTION,
            app_id=APP_ID,
        )
    except OSError as exc:
        raise ShortcutError(f"Windows couldn't make the shortcut {link}: {exc}") from exc
    return link
