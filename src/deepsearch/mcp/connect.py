"""How an AI assistant starts ``deepsearch mcp``: the texts to copy in Settings (ADR-031).

Unbury doesn't write into other programs' settings itself: the user does that, once. The program
named is the Python that runs the app, so it goes on working after an update.
"""

import json
import os
import sys
from pathlib import Path

from deepsearch.core import store_package
from deepsearch.core.paths import ENV_HOME

NAME = "unbury"
ARGUMENTS = ["-m", "deepsearch", "mcp"]


def start(running: Path | None = None) -> tuple[Path, list[str]]:
    """The program to start, and its arguments. The Store's app has a command of its own."""
    if running is None and store_package.is_store():
        return store_package.assistant_program(Path(os.environ["LOCALAPPDATA"])), []
    return program(running), ARGUMENTS


def program(running: Path | None = None) -> Path:
    """The Python to start: ``python.exe``, not the ``pythonw.exe`` the app itself runs on."""
    current = Path(sys.executable) if running is None else running
    console = current.with_name("python.exe")
    return console if console.is_file() else current


def claude_code(running: Path | None = None) -> str:
    """The command that adds Unbury to Claude Code, for all of the user's projects."""
    home = os.environ.get(ENV_HOME)
    environment = f' --env "{ENV_HOME}={home}"' if home else ""
    command, arguments = start(running)
    line = " ".join([f'"{command}"', *arguments])
    return f"claude mcp add --scope user {NAME}{environment} -- {line}"


def claude_desktop(running: Path | None = None) -> str:
    """The text for ``claude_desktop_config.json``."""
    command, arguments = start(running)
    server: dict[str, object] = {"command": str(command), "args": arguments}
    home = os.environ.get(ENV_HOME)
    if home:
        server["env"] = {ENV_HOME: home}
    return json.dumps({"mcpServers": {NAME: server}}, indent=2, ensure_ascii=False)
