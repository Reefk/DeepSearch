"""The portable build's start (ADR-025, ADR-030): ``scripts/build_portable.py`` puts it in the zip's
``app/runtime`` folder, and Python runs it at every start.

``Unbury Installer.exe`` and ``app/Unbury.exe`` are copies of Python's signed
``pythonw.exe``, so Smart App Control lets them run. Started with no arguments (a double-click), the
first starts the installer and the second the app, in a normal ``pythonw -m deepsearch ...``
process, and ends. Neither runs here: during this start-up hook a windowless Python has no
``sys.stdout``, which the web server's logging needs (measured). Every other start
(``python -m deepsearch ...``, the indexing worker) goes on as usual.
"""

import os
import subprocess
import sys
from pathlib import Path

PACKAGE = "deepsearch"


def assistant(orig_argv: list[str], executable: str) -> list[str] | None:
    """For ``unbury-mcp.exe``, the command by which an AI assistant starts the Store's app.
    Windows runs it from its own folder of commands, where ``python.exe`` is Microsoft's stand-in,
    so the program is found from this file's place, not from ``executable``."""
    if len(orig_argv) != 1 or Path(executable).stem.lower() != "unbury-mcp":
        return None
    return [str(Path(__file__).resolve().parents[1] / "python.exe"), "-m", PACKAGE, "mcp"]


def command(orig_argv: list[str], executable: str) -> list[str] | None:
    """What a double-click on this program starts; ``None`` if this start is something else."""
    program = Path(executable)
    if len(orig_argv) != 1:
        return None
    match program.stem.lower():
        case "unbury installer":
            return [str(program.with_name("app") / "pythonw.exe"), "-m", PACKAGE, "install"]
        case "unbury":
            return [str(program.with_name("pythonw.exe")), "-m", PACKAGE, "app"]
        case "unbury startup":  # the Store's app, when Windows starts it at sign-in
            return [str(program.with_name("pythonw.exe")), "-m", PACKAGE, "app", "--hidden"]
        case _:
            return None


if (start := assistant(sys.orig_argv, sys.executable)) is not None:
    # The assistant talks to it over this process's input and output, so this one waits.
    os._exit(subprocess.run(start).returncode)
if (start := command(sys.orig_argv, sys.executable)) is not None:
    subprocess.Popen(start, close_fds=True)
    os._exit(0)  # nothing else to do; skips the rest of a start-up that would load nothing
