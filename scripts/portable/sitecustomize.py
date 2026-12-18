"""The portable build's start (ADR-025): copied to the top of the zip's folder by
``scripts/build_portable.py``, where Python runs it at every start.

``DeepSearch.exe`` is a copy of Python's signed ``pythonw.exe``, so Smart App Control lets it run.
Started with no arguments (a double-click), it starts the desktop app in a normal
``pythonw -m deepsearch app`` process and ends. The app isn't run here: during this start-up hook
a windowless Python has no ``sys.stdout``, which the web server's logging needs (measured).
Every other start (``python -m deepsearch ...``, the indexing worker) goes on as usual.
"""

import os
import subprocess
import sys
from pathlib import Path

APP_NAME = "deepsearch"


def is_double_click(orig_argv: list[str], executable: str) -> bool:
    """Started as ``DeepSearch.exe`` with nothing after it."""
    return len(orig_argv) == 1 and Path(executable).stem.lower() == APP_NAME


def app_command(executable: str) -> list[str]:
    return [str(Path(executable).with_name("pythonw.exe")), "-m", APP_NAME, "app"]


if is_double_click(sys.orig_argv, sys.executable):
    subprocess.Popen(app_command(sys.executable), close_fds=True)
    os._exit(0)  # nothing else to do; skips the rest of a start-up that would load nothing
