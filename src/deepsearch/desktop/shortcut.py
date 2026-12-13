"""``deepsearch desktop-icon``: a DeepSearch icon on the Desktop and in the Start menu, which starts
the desktop app with a double-click (and, when it already runs, opens its window).

- The icon picture is the tray icon (``icon.py``) saved as a ``.ico`` file in the per-user folder.
- The shortcut runs ``pythonw.exe -m deepsearch app``: ``pythonw`` is the Python that opens no
  console window, from the same environment as this command, so it finds the same DeepSearch.
- Windows makes ``.lnk`` files through a COM object (``WScript.Shell``); PowerShell, which every
  Windows has, talks to it, so no extra library is needed. The paths go to PowerShell in
  environment variables, never inside the script text, so any folder name is safe.
"""

import os
import struct
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from deepsearch.desktop import icon

ICON_NAME = "DeepSearch.ico"
LINK_NAME = "DeepSearch.lnk"
ICON_SIZES = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)
"""Windows picks the size it needs for the screen's scaling and the view (small to extra large)."""
APP_ARGUMENTS = "-m deepsearch app"
DESCRIPTION = "Search your files with DeepSearch"
POWERSHELL_TIMEOUT = 30.0


class ShortcutError(Exception):
    """A shortcut couldn't be made; the message says why."""


@dataclass(frozen=True, slots=True)
class Launch:
    """What the shortcut runs."""

    program: Path
    arguments: str
    folder: Path
    """The folder it starts in."""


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


def write_icon(app_folder: Path) -> Path:
    """Save the icon in the per-user folder, where it stays as long as DeepSearch's data does."""
    app_folder.mkdir(parents=True, exist_ok=True)
    path = app_folder / ICON_NAME
    path.write_bytes(ico_file())
    return path


def special_folder(name: str) -> Path:
    """A Windows folder by its .NET name: ``Desktop`` (moved by OneDrive on some PCs, so it is
    asked for, not guessed), or ``Programs`` (the Start menu's)."""
    script = (
        "[Console]::OutputEncoding = [Text.Encoding]::UTF8; "
        "[Environment]::GetFolderPath([Environment+SpecialFolder]$env:DEEPSEARCH_FOLDER)"
    )
    folder = _powershell(script, {"DEEPSEARCH_FOLDER": name}).strip()
    if not folder:
        raise ShortcutError(f"Windows didn't say where the {name} folder is.")
    return Path(folder)


def create_link(link: Path, target: Launch, icon_file: Path) -> Path:
    """Make (or replace) the shortcut ``link``."""
    script = (
        "$link = (New-Object -ComObject WScript.Shell).CreateShortcut($env:DEEPSEARCH_LINK); "
        "$link.TargetPath = $env:DEEPSEARCH_PROGRAM; "
        "$link.Arguments = $env:DEEPSEARCH_ARGUMENTS; "
        "$link.WorkingDirectory = $env:DEEPSEARCH_START_IN; "
        "$link.IconLocation = $env:DEEPSEARCH_ICON + ',0'; "
        "$link.Description = $env:DEEPSEARCH_DESCRIPTION; "
        "$link.Save()"
    )
    link.parent.mkdir(parents=True, exist_ok=True)
    _powershell(
        script,
        {
            "DEEPSEARCH_LINK": str(link),
            "DEEPSEARCH_PROGRAM": str(target.program),
            "DEEPSEARCH_ARGUMENTS": target.arguments,
            "DEEPSEARCH_START_IN": str(target.folder),
            "DEEPSEARCH_ICON": str(icon_file),
            "DEEPSEARCH_DESCRIPTION": DESCRIPTION,
        },
    )
    if not link.is_file():
        raise ShortcutError(f"Windows didn't make the shortcut {link}.")
    return link


def _powershell(script: str, values: dict[str, str]) -> str:
    if sys.platform != "win32":
        raise ShortcutError("Desktop shortcuts are made on Windows only.")
    try:
        done = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
            env={**os.environ, **values},
            capture_output=True,
            timeout=POWERSHELL_TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ShortcutError(f"PowerShell couldn't run: {exc}") from exc
    if done.returncode != 0:
        why = done.stderr.decode("utf-8", errors="replace").strip().splitlines()
        raise ShortcutError(f"PowerShell failed: {why[0] if why else done.returncode}")
    return done.stdout.decode("utf-8", errors="replace")
