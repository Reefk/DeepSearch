"""Run the ``deepsearch`` CLI as a real process, the way a user starts it (used by tests/e2e/).

``python -m deepsearch`` rather than the ``deepsearch`` launcher: Smart App Control on the owner's
machine blocks unsigned launcher executables (CI checks the launcher separately).
"""

import os
import re
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

_ANSI_ESCAPE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")

TEST_MODEL = {"DEEPSEARCH_MODELS__EMBEDDER": "intfloat/multilingual-e5-small"}
"""Tests that load a real model use multilingual-e5-small, the small model CI keeps cached, not
the default (ADR-005: arctic, 2.3 GB and ~10x slower)."""


@dataclass(frozen=True)
class Finished:
    """A finished CLI run. The output is decoded as UTF-8 (the CLI always writes UTF-8 to a pipe),
    with Windows line ends and color codes removed."""

    code: int
    stdout: str
    stderr: str


def run_cli(
    *args: str,
    cwd: Path,
    env: Mapping[str, str] | None = None,
    python_flags: Sequence[str] = (),
) -> Finished:
    """Run ``deepsearch *args`` in ``cwd``, with ``cwd/data`` as the per-user folder (where the
    index goes). ``env`` is added to this process's environment, from which DEEPSEARCH_ overrides
    are removed."""
    environment = {
        name: value
        for name, value in os.environ.items()
        if not name.upper().startswith("DEEPSEARCH_")
    }
    environment["DEEPSEARCH_HOME"] = str(cwd / "data")
    environment.update(env or {})
    result = subprocess.run(
        [sys.executable, *python_flags, "-m", "deepsearch", *args],
        cwd=cwd,
        env=environment,
        capture_output=True,
        timeout=600,
        check=False,
    )
    return Finished(
        result.returncode,
        _clean(result.stdout.decode("utf-8")),
        _clean(result.stderr.decode("utf-8", errors="replace")),
    )


def _clean(text: str) -> str:
    return _ANSI_ESCAPE.sub("", text.replace("\r\n", "\n"))
