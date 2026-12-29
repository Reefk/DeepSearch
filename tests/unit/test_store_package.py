"""The Microsoft Store's Unbury: what it does differently, and its package's manifest."""

import importlib.util
import json
import os
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from types import ModuleType

import pytest

from deepsearch.core import paths, store_package
from deepsearch.desktop import setup, shortcut
from deepsearch.mcp import connect, extension

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
FAMILY = "Example.Unbury_8wekyb3d8bbwe"
MICROSOFT = "CN=Microsoft Corporation, O=Microsoft Corporation, L=Redmond, S=Washington, C=US"


@pytest.fixture
def in_store(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """As if started by the Store; the user's ``%LOCALAPPDATA%``."""
    monkeypatch.setattr(store_package, "family", lambda: FAMILY)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.delenv(paths.ENV_HOME, raising=False)
    return tmp_path


@pytest.fixture(scope="module")
def build() -> ModuleType:
    sys.path.insert(0, str(SCRIPTS))  # it uses build_portable, which is beside it
    try:
        spec = importlib.util.spec_from_file_location("build_store", SCRIPTS / "build_store.py")
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules["build_store"] = module  # dataclasses look their module up
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path.remove(str(SCRIPTS))


def test_outside_a_package_nothing_changes() -> None:
    assert store_package.family() is None
    assert store_package.data_folder(Path("local")) is None


def test_the_store_app_keeps_its_data_in_the_packages_folder(in_store: Path) -> None:
    folder = paths.app_dir(platform="win32")

    assert folder == in_store / "Packages" / FAMILY / "LocalState"


def test_models_go_with_the_app(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("HF_HOME", "elsewhere")
    monkeypatch.setenv("HF_HUB_CACHE", "elsewhere")

    store_package.keep_models_in(tmp_path)

    assert Path(os.environ["HF_HUB_CACHE"]) == tmp_path / "models" / "hub"


@pytest.mark.usefixtures("in_store")
def test_the_store_app_makes_no_shortcuts_and_has_no_installer(tmp_path: Path) -> None:
    for name in (shortcut.PORTABLE_EXE, "python314._pth", "pythonw.exe"):
        (tmp_path / name).touch()  # the same files as the portable build

    assert not shortcut.is_portable(tmp_path / "pythonw.exe")
    assert not setup.handled(["install"])


def test_claude_starts_the_store_app_by_a_command_that_updates_keep(in_store: Path) -> None:
    command = in_store / "Microsoft" / "WindowsApps" / "unbury-mcp.exe"

    desktop = json.loads(connect.claude_desktop())["mcpServers"]["unbury"]
    server = extension.manifest()["server"]

    assert desktop == {"command": str(command), "args": []}
    assert isinstance(server, dict) and server["mcp_config"] == desktop
    assert connect.claude_code().endswith(f'-- "{command}"')


def test_the_family_name_is_checked_against_the_publisher(
    build: ModuleType, tmp_path: Path
) -> None:
    values = {"name": "Example.Unbury", "publisher": MICROSOFT, "publisher_display_name": "Example"}
    file = tmp_path / "identity.json"
    file.write_text(json.dumps(values | {"package_family_name": FAMILY}), encoding="utf-8")
    assert build.read_identity(file).name == "Example.Unbury"

    wrong = values | {"package_family_name": FAMILY, "publisher": MICROSOFT.replace("US", "UK")}
    file.write_text(json.dumps(wrong), encoding="utf-8")
    with pytest.raises(SystemExit, match="not the family name"):
        build.read_identity(file)


def test_the_manifest_names_the_programs_the_package_has(build: ModuleType) -> None:
    identity = build.Identity("Example.Unbury", MICROSOFT, "Me & Co", FAMILY)

    root = ET.fromstring(build.manifest(identity, "1.2.3"))

    space = "{http://schemas.microsoft.com/appx/manifest/foundation/windows10}"
    found = root.find(f"{space}Identity")
    assert found is not None
    assert (found.get("Publisher"), found.get("Version")) == (MICROSOFT, "1.2.3.0")
    programs = {part.get("Executable") for part in root.iter() if part.get("Executable")}
    assert programs == {"Unbury.exe", build.STARTUP_EXE, store_package.ASSISTANT_COMMAND}


def test_a_version_the_store_refuses_is_not_built(build: ModuleType) -> None:
    with pytest.raises(SystemExit):
        build.store_version("1.2.3rc1")
