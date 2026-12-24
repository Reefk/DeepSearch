"""The portable build's start (ADR-025, ADR-030): ``scripts/build_portable.py`` puts it in the zip's
``app/runtime`` folder, and Python runs it at every start.

``DeepSearch Installer.exe`` and ``app/DeepSearch.exe`` are copies of Python's signed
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


def command(orig_argv: list[str], executable: str) -> list[str] | None:
    """What a double-click on this program starts; ``None`` if this start is something else."""
    program = Path(executable)
    if len(orig_argv) != 1:
        return None
    match program.stem.lower():
        case "deepsearch installer":
            return [str(program.with_name("app") / "pythonw.exe"), "-m", PACKAGE, "install"]
        case "deepsearch":
            return [str(program.with_name("pythonw.exe")), "-m", PACKAGE, "app"]
        case _:
            return None


if (start := command(sys.orig_argv, sys.executable)) is not None:
    subprocess.Popen(start, close_fds=True)
    os._exit(0)  # nothing else to do; skips the rest of a start-up that would load nothing
