"""Allow ``python -m deepsearch``."""

import os
import sys
from pathlib import Path

# A windowless start (``pythonw``: the desktop icon, the portable build's DeepSearch.exe) has no
# standard streams, and anything that writes to them (the web server's logging, a library's
# warning) would fail. They go nowhere instead (ADR-025); the app logs to its own file.
if sys.stdout is None:
    sys.stdout = Path(os.devnull).open("w", encoding="utf-8")  # noqa: SIM115 - for the whole run
if sys.stderr is None:
    sys.stderr = Path(os.devnull).open("w", encoding="utf-8")  # noqa: SIM115 - for the whole run

from deepsearch.cli.app import app  # after the streams exist

app(prog_name="deepsearch")
