"""The extension that adds Unbury to Claude Desktop (deepsearch/mcp/extension.py)."""

import io
import json
import subprocess
import zipfile
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from deepsearch import __version__
from deepsearch.desktop import icon
from deepsearch.mcp import extension
from deepsearch.mcp.tools import tools


@pytest.fixture
def running(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The windowless Python the app runs on, in a folder with a space and Hebrew in its name."""
    monkeypatch.delenv("DEEPSEARCH_HOME", raising=False)
    folder = tmp_path / "my programs תוכנות"
    folder.mkdir()
    for name in ("python.exe", "pythonw.exe"):
        (folder / name).touch()
    return folder / "pythonw.exe"


@pytest.fixture
def local(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An empty folder of programs, so no test starts the real Claude."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    return tmp_path / "local"


def opened(data: bytes) -> tuple[dict[str, Any], zipfile.ZipFile]:
    bundle = zipfile.ZipFile(io.BytesIO(data))
    return json.loads(bundle.read("manifest.json")), bundle


def program(local: Path, place: str) -> Path:
    path = local / place
    path.parent.mkdir(parents=True)
    path.touch()
    return path


def test_the_extension_starts_the_installed_program(running: Path) -> None:
    manifest, bundle = opened(extension.build(running))
    assert manifest["server"]["mcp_config"] == {
        "command": str(running.with_name("python.exe")),
        "args": ["-m", "deepsearch", "mcp"],
    }
    assert manifest["version"] == __version__
    assert [tool["name"] for tool in manifest["tools"]] == [tool.name for tool in tools()]
    # Every file the manifest names is in the extension.
    assert {manifest["icon"], manifest["server"]["entry_point"]} < set(bundle.namelist())


def test_the_manifest_has_every_field_the_format_requires(running: Path) -> None:
    manifest, _ = opened(extension.build(running))
    required = {"manifest_version", "name", "version", "description", "author", "server"}
    assert required <= manifest.keys()
    assert manifest["author"]["name"]


def test_the_icon_is_a_picture(running: Path) -> None:
    _, bundle = opened(extension.build(running))
    picture = Image.open(io.BytesIO(bundle.read("icon.png")))
    picture.load()
    assert (picture.format, picture.size, picture.mode) == ("PNG", (128, 128), "RGBA")
    assert picture.getpixel((64, 8)) == (*icon.SKY, 255)
    assert picture.getchannel("A").getpixel((0, 0)) == 0  # rounded corner


def test_another_data_folder_goes_along(running: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEEPSEARCH_HOME", "D:/data")
    manifest, _ = opened(extension.build(running))
    assert manifest["server"]["mcp_config"]["env"] == {"DEEPSEARCH_HOME": "D:/data"}


def test_saving_again_replaces_the_file(tmp_path: Path) -> None:
    folder = tmp_path / "data"
    first = extension.save(folder)
    first.write_bytes(b"old")
    assert extension.save(folder) == first == folder / "Unbury.mcpb"
    assert zipfile.is_zipfile(first)


@pytest.mark.parametrize(
    "place", ["Microsoft/WindowsApps/claude-desktop.exe", "AnthropicClaude/claude.exe"]
)
def test_claude_is_started_with_the_file(
    local: Path, place: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    claude = program(local, place)
    started: list[list[str]] = []
    monkeypatch.setattr(subprocess, "Popen", lambda command, **_: started.append(command))
    file = local / "with space" / "Unbury.mcpb"
    assert extension.open_in_claude(file)
    assert started == [[str(claude), str(file)]]


def test_no_claude_on_this_computer(local: Path) -> None:
    assert not extension.open_in_claude(local / "Unbury.mcpb")


def test_claude_that_does_not_start(local: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    program(local, "AnthropicClaude/claude.exe")

    def refuse(*_: object, **__: object) -> None:
        raise OSError("blocked")

    monkeypatch.setattr(subprocess, "Popen", refuse)
    assert not extension.open_in_claude(local / "Unbury.mcpb")
