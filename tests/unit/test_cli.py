"""In-process tests of the CLI surface."""

from typer.testing import CliRunner

from deepsearch import __version__
from deepsearch.cli.app import app

runner = CliRunner()


def test_version_flag_prints_package_version() -> None:
    result = runner.invoke(app, ["--version"])

    assert result.exit_code == 0
    assert result.stdout == f"deepsearch {__version__}\n"


def test_help_mentions_version_option() -> None:
    result = runner.invoke(app, ["--help"])

    assert result.exit_code == 0
    assert "--version" in result.stdout
