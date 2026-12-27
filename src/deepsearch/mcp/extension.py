"""The extension that adds DeepSearch to Claude Desktop in one click (ADR-031).

Claude Desktop installs extensions from an ``.mcpb`` file: a zip with a ``manifest.json``. Ours
holds no program, only how to start the installed one, so an update of DeepSearch needs no new
extension. Claude shows it and the user confirms there: DeepSearch never writes into Claude's
settings.
"""

import io
import json
import os
import subprocess
import zipfile
from pathlib import Path

from deepsearch import __version__
from deepsearch.core.paths import ENV_HOME
from deepsearch.desktop import icon
from deepsearch.mcp import connect
from deepsearch.mcp.tools import tools

FILE_NAME = "DeepSearch.mcpb"
ICON_SIZE = 128
ABOUT = "server/about.txt"
"""The manifest must name a file inside the extension; ours says where the real program is."""


def manifest(running: Path | None = None) -> dict[str, object]:
    server: dict[str, object] = {
        "command": str(connect.program(running)),
        "args": connect.ARGUMENTS,
    }
    home = os.environ.get(ENV_HOME)
    if home:
        server["env"] = {ENV_HOME: home}
    return {
        "manifest_version": "0.3",
        "name": connect.NAME,
        "display_name": "DeepSearch",
        "version": __version__,
        "description": "Search your documents and photos by their content, in English and Hebrew.",
        "long_description": (
            "Claude searches the folders you shared in DeepSearch (Settings, AI assistants) and "
            "answers from them. It finds documents by their content and photos by what they show. "
            "The text it finds is sent to Claude; of a photo, only the name. It can't open, change "
            "or delete anything. DeepSearch must be installed and running."
        ),
        "author": {"name": "DeepSearch", "url": "https://github.com/Reefk/DeepSearch"},
        "homepage": "https://github.com/Reefk/DeepSearch",
        "license": "MIT",
        "icon": "icon.png",
        "server": {"type": "binary", "entry_point": ABOUT, "mcp_config": server},
        "tools": [{"name": tool.name, "description": tool.title} for tool in tools()],
        "compatibility": {"platforms": ["win32"]},
    }


def build(running: Path | None = None) -> bytes:
    """The extension file, for the DeepSearch that is running."""
    about = f"This extension starts the DeepSearch installed here:\n{connect.program(running)}\n"
    file = io.BytesIO()
    with zipfile.ZipFile(file, "w", zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr(
            "manifest.json", json.dumps(manifest(running), indent=2, ensure_ascii=False)
        )
        bundle.writestr("icon.png", icon.png(ICON_SIZE))
        bundle.writestr(ABOUT, about)
    return file.getvalue()


def save(folder: Path) -> Path:
    """Write the extension into ``folder``; its path."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / FILE_NAME
    path.write_bytes(build())
    return path


def claude_program() -> Path | None:
    """Claude Desktop's program: the Store-style app's start command, or the older installer's."""
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        return None
    for place in ("Microsoft/WindowsApps/claude-desktop.exe", "AnthropicClaude/claude.exe"):
        # lexists: the first is a link that only Windows can follow.
        if os.path.lexists(program := Path(local, place)):
            return program
    return None


def open_in_claude(extension: Path) -> bool:
    """Start Claude Desktop with the extension, or hand it to the open one: it then asks the user
    whether to install it. ``False``: Claude Desktop wasn't found or didn't start."""
    program = claude_program()
    if program is None:
        return False
    try:
        subprocess.Popen(  # no shell; both paths are ours
            [str(program), str(extension)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        return False
    return True
