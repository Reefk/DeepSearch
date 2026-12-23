"""A desktop app that can't start says why in a message window (it has no console)."""

import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from deepsearch.cli import app as cli_app
from deepsearch.core import crash_log
from deepsearch.desktop import problem

runner = CliRunner()


@pytest.fixture
def messages(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Started without a console; the message windows' texts, none of them really shown."""
    shown: list[str] = []
    monkeypatch.setenv("DEEPSEARCH_HOME", str(tmp_path))
    monkeypatch.setattr(crash_log, "install", lambda folder: None)
    monkeypatch.setattr(problem, "windowless", lambda: True)
    monkeypatch.setattr(problem, "_message_box", shown.append)
    return shown


def test_a_known_problem_is_shown_in_its_own_words(
    messages: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(hidden: bool, on_running: object) -> None:
        cli_app._fail(cli_app._consoles()[1], "The model isn't downloaded.")

    monkeypatch.setattr(cli_app, "_run_desktop_app", refuse)

    result = runner.invoke(cli_app.app, ["app"])

    assert result.exit_code == 1
    assert messages == ["DeepSearch couldn't start.\n\nThe model isn't downloaded."]


@pytest.mark.parametrize(("running", "says"), [(False, "couldn't start"), (True, "closed because")])
def test_an_unexpected_error_points_to_the_crash_log_without_its_text(
    messages: list[str], monkeypatch: pytest.MonkeyPatch, running: bool, says: str
) -> None:
    def crash(hidden: bool, on_running: object) -> None:
        if running and callable(on_running):
            on_running()
        raise RuntimeError("private-file-name.pdf")

    monkeypatch.setattr(cli_app, "_run_desktop_app", crash)

    result = runner.invoke(cli_app.app, ["app"])

    assert isinstance(result.exception, RuntimeError)  # still reaches the crash log
    assert len(messages) == 1
    assert says in messages[0] and crash_log.CRASH_LOG_NAME in messages[0]
    assert "private-file-name" not in messages[0]


def test_in_a_terminal_no_window_opens(monkeypatch: pytest.MonkeyPatch) -> None:
    shown: list[str] = []
    monkeypatch.setattr(problem, "windowless", lambda: False)
    monkeypatch.setattr(problem, "_message_box", shown.append)

    problem.show("text")

    assert shown == []


def test_only_the_python_without_a_console_counts(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    assert problem.windowless(str(Path("DeepSearch") / "pythonw.exe"))
    assert not problem.windowless(str(Path("DeepSearch") / "python.exe"))
