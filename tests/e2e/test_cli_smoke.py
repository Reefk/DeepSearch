"""Smoke test: the CLI runs as a real process, the way a user starts it.

Uses ``python -m deepsearch`` rather than the ``deepsearch`` launcher: on the owner's Windows
machine Smart App Control blocks unsigned launcher executables. CI checks the launcher separately.
"""

import subprocess
import sys

from deepsearch import __version__


def test_version_runs_in_a_subprocess() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "deepsearch", "--version"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == f"deepsearch {__version__}"
