"""In-process tests of the CLI surface."""

import re

from typer.testing import CliRunner

from deepsearch import __version__
from deepsearch.cli.app import app

runner = CliRunner()

# Typer renders help with rich and forces colors on CI (GITHUB_ACTIONS), wrapping parts of
# option names in separate ANSI codes. Assert on the visible text only.
_ANSI_ESCAPE = re.compile(r"\x1b\[[0-9;]*m")


def visible_text(output: str) -> str:
    return _ANSI_ESCAPE.sub("", output)


def test_version_flag_prints_package_version() -> None:
    result = runner.invoke(app, ["--version"])

    assert result.exit_code == 0
    assert result.stdout == f"deepsearch {__version__}\n"


def test_help_mentions_version_option() -> None:
    result = runner.invoke(app, ["--help"])

    assert result.exit_code == 0
    assert "--version" in visible_text(result.stdout)
