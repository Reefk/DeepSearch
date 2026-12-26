"""The texts that connect an AI assistant (deepsearch/mcp/connect.py)."""

import json
import shlex
from pathlib import Path

import pytest

from deepsearch.mcp import connect


@pytest.fixture
def running(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The windowless Python the app runs on, in a folder with a space and Hebrew in its name."""
    monkeypatch.delenv("DEEPSEARCH_HOME", raising=False)
    folder = tmp_path / "my programs תוכנות"
    folder.mkdir()
    for name in ("python.exe", "pythonw.exe"):
        (folder / name).touch()
    return folder / "pythonw.exe"


def test_claude_code_starts_the_python_with_a_console(running: Path) -> None:
    command = connect.claude_code(running)
    words = shlex.split(command.replace("\\", "/"))
    assert words == [
        *("claude", "mcp", "add", "--scope", "user", "deepsearch", "--"),
        *(running.with_name("python.exe").as_posix(), "-m", "deepsearch", "mcp"),
    ]


def test_claude_desktop_gets_valid_settings(running: Path) -> None:
    server = json.loads(connect.claude_desktop(running))["mcpServers"]["deepsearch"]
    program = str(running.with_name("python.exe"))
    assert server == {"command": program, "args": ["-m", "deepsearch", "mcp"]}


def test_another_data_folder_goes_along(running: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEEPSEARCH_HOME", "D:/data")
    assert '--env "DEEPSEARCH_HOME=D:/data" -- ' in connect.claude_code(running)
    server = json.loads(connect.claude_desktop(running))["mcpServers"]["deepsearch"]
    assert server["env"] == {"DEEPSEARCH_HOME": "D:/data"}


def test_without_a_console_python_the_running_one_is_used(tmp_path: Path) -> None:
    assert connect.program(tmp_path / "bin" / "python3") == tmp_path / "bin" / "python3"
