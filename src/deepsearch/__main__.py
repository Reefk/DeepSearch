"""Allow ``python -m deepsearch``."""

import os
import sys
from pathlib import Path

# A windowless start (``pythonw``: the desktop icon, the portable build's Unbury.exe) has no
# standard streams, and anything that writes to them (the web server's logging, a library's
# warning) would fail. They go nowhere instead (ADR-025); the app logs to its own file.
if sys.stdout is None:
    sys.stdout = Path(os.devnull).open("w", encoding="utf-8")  # noqa: SIM115 - for the whole run
if sys.stderr is None:
    sys.stderr = Path(os.devnull).open("w", encoding="utf-8")  # noqa: SIM115 - for the whole run

from deepsearch.core import paths, store_package

if store_package.is_store():
    store_package.keep_models_in(paths.app_dir())

if sys.argv[1:] == ["mcp"]:  # started by an AI assistant, often: without loading the rest
    from deepsearch.mcp.tools import main

    main()
    sys.exit()

from deepsearch.desktop import installed, problem, setup, splash

if setup.handled(sys.argv[1:]):  # installed, updated or uninstalled
    sys.exit()
if sys.argv[1:] == [installed.INSTALL_ARGUMENT]:  # "Just try it without installing"
    sys.argv[1:] = ["app"]

splash.show_for(sys.argv[1:])  # before the import below, which takes seconds

try:
    from deepsearch.cli.app import app
except Exception:
    if sys.argv[1:2] == ["app"]:
        problem.show(problem.CANT_LOAD)
    raise

splash.reached(splash.PROGRAM)
app(prog_name="deepsearch")
