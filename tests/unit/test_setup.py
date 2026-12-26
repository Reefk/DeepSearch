"""Installing, updating and uninstalling (``desktop/setup.py``), in temporary folders. The real
Desktop, Start menu and list of programs are never touched: ``sandbox`` replaces them."""

import sys
import time
from dataclasses import dataclass
from pathlib import Path

import pytest
from program_folder import make_program

from deepsearch.core import paths
from deepsearch.desktop import installed, instance, program_files, setup, shortcut
from deepsearch.desktop.setup import Kind, Plan, Setup, plan_for

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="a Windows program")


@dataclass
class Sandbox:
    source: Path
    target: Path
    data: Path
    desktop: Path
    menu: Path
    startup: Path
    registered: list[tuple[str, str]]
    started: list[Path]

    @property
    def links(self) -> set[str]:
        folders = {"Desktop": self.desktop, "Programs": self.menu, "Startup": self.startup}
        return {name for name, at in folders.items() if (at / shortcut.LINK_NAME).exists()}


@pytest.fixture
def sandbox(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Sandbox:
    box = Sandbox(
        make_program(tmp_path / "הורדות" / "DeepSearch"),
        tmp_path / "Programs" / "DeepSearch",
        tmp_path / "data",
        tmp_path / "Desktop",
        tmp_path / "Menu",
        tmp_path / "Startup",
        registered=[],
        started=[],
    )
    for folder in (box.data, box.desktop, box.menu, box.startup):
        folder.mkdir()
    monkeypatch.setenv(paths.ENV_HOME, str(box.data))
    folders = {"Desktop": box.desktop, "Programs": box.menu, "Startup": box.startup}
    monkeypatch.setattr(shortcut, "special_folder", folders.__getitem__)
    monkeypatch.setattr(
        installed, "register", lambda folder, version, size: box.registered.append((version, "+"))
    )
    monkeypatch.setattr(installed, "unregister", lambda: box.registered.append(("", "-")))
    monkeypatch.setattr(installed, "start", box.started.append)
    monkeypatch.setattr(instance, "close_running", lambda folder: True)
    return box


def finish(work: Setup, option: bool) -> dict[str, object]:
    work.start(option)
    deadline = time.monotonic() + 20
    while work.state()["screen"] == "working":
        assert time.monotonic() < deadline
        time.sleep(0.01)
    return work.state()


@pytest.mark.parametrize("on_desktop", [True, False])
def test_an_install_makes_the_shortcuts_asked_for(sandbox: Sandbox, on_desktop: bool) -> None:
    (sandbox.desktop / shortcut.LINK_NAME).write_text("to the extracted folder", encoding="utf-8")
    plan = plan_for(sandbox.source, sandbox.target)
    assert plan.kind is Kind.INSTALL

    state = finish(Setup(plan), on_desktop)

    assert state["screen"] == "done"
    assert program_files.version(sandbox.target) == "0.14.0"
    # Without the tick, an old one goes too: it would open the folder the user then deletes.
    assert sandbox.links == ({"Desktop", "Programs"} if on_desktop else {"Programs"})
    assert sandbox.registered == [("0.14.0", "+")]
    record = (sandbox.data / shortcut.MADE_FOR).read_text(encoding="utf-8").strip()
    assert record == str(sandbox.target)  # its first start makes no others


def test_an_update_keeps_the_index_and_the_users_choice_of_shortcuts(sandbox: Sandbox) -> None:
    make_program(sandbox.target, "0.13.2")
    (sandbox.data / "deepsearch.db").write_text("index", encoding="utf-8")
    (sandbox.menu / shortcut.LINK_NAME).write_text("old", encoding="utf-8")
    (sandbox.startup / shortcut.LINK_NAME).write_text("old", encoding="utf-8")
    plan = plan_for(sandbox.source, sandbox.target)
    assert (plan.kind, plan.old_version) == (Kind.UPDATE, "0.13.2")

    assert finish(Setup(plan), True)["screen"] == "done"

    assert program_files.version(sandbox.target) == "0.14.0"
    assert sandbox.links == {"Programs", "Startup"}  # the user had deleted the Desktop one
    assert (sandbox.data / "deepsearch.db").read_text(encoding="utf-8") == "index"


@pytest.mark.parametrize("there", ["0.14.0", "0.15.0"])
def test_the_same_or_a_newer_version_is_never_replaced(sandbox: Sandbox, there: str) -> None:
    make_program(sandbox.target, there)
    plan = plan_for(sandbox.source, sandbox.target)
    assert (plan.kind, plan.version, plan.old_version) == (Kind.PRESENT, "0.14.0", there)

    Setup(plan).start(True)  # its main button only opens the app

    assert sandbox.started == [sandbox.target]
    assert program_files.version(sandbox.target) == there
    assert (sandbox.links, sandbox.registered) == (set(), [])


def test_an_open_app_that_cant_be_closed_changes_nothing(
    sandbox: Sandbox, monkeypatch: pytest.MonkeyPatch
) -> None:
    make_program(sandbox.target, "0.13.2")
    plan = plan_for(sandbox.source, sandbox.target)
    monkeypatch.setattr(instance, "close_running", lambda folder: False)
    work = Setup(plan)

    state = finish(work, True)

    assert state["screen"] == "failed"
    assert "Quit it" in str(state["error"])
    assert program_files.version(sandbox.target) == "0.13.2"
    monkeypatch.setattr(instance, "close_running", lambda folder: True)
    assert finish(work, True)["screen"] == "done"  # Try again


@pytest.mark.parametrize("delete_data", [True, False])
def test_an_uninstall_keeps_the_index_unless_asked(
    sandbox: Sandbox, delete_data: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    from deepsearch.cli import purge

    monkeypatch.setattr(purge, "model_items", list)  # never this computer's real models
    make_program(sandbox.target)
    installed.make_links(sandbox.target, desktop=True)
    for name in ("deepsearch.db", "vectors.usearch", "config.yaml", "config.yaml.bak"):
        (sandbox.data / name).write_text("", encoding="utf-8")
    (sandbox.data / "my own file.txt").write_text("mine", encoding="utf-8")

    plan = Plan(Kind.UNINSTALL, sandbox.target, sandbox.target, "0.14.0")
    assert finish(Setup(plan), delete_data)["screen"] == "done"

    assert not sandbox.target.exists()
    assert sandbox.links == set()
    assert sandbox.registered == [("", "-")]
    assert (sandbox.data / "my own file.txt").exists()
    kept = {path.name for path in sandbox.data.iterdir()}
    assert ("deepsearch.db" in kept) is not delete_data
    assert kept == {"my own file.txt"} or not delete_data


def test_running_without_installing_changes_nothing(sandbox: Sandbox) -> None:
    plan = plan_for(sandbox.source, sandbox.target)
    work = Setup(plan)

    work.skip()

    assert work.run_from_here
    assert not sandbox.target.exists()
    assert sandbox.links == set()


@pytest.fixture
def opened(sandbox: Sandbox, monkeypatch: pytest.MonkeyPatch) -> list[Setup]:
    """The portable build in ``sandbox.source`` is running; its setup windows, never shown."""
    shown: list[Setup] = []
    (sandbox.source / "python314._pth").write_text("", encoding="utf-8")
    monkeypatch.setattr(sys, "executable", str(sandbox.source / "pythonw.exe"))
    monkeypatch.setattr(installed, "program_folder", lambda: sandbox.target)
    monkeypatch.setattr(setup, "show", shown.append)
    return shown


def test_only_the_installer_offers_to_install(opened: list[Setup]) -> None:
    assert not setup.handled(["app"])  # the app from the extracted folder just opens
    assert opened == []

    assert setup.handled(["install"])
    assert setup.handled(["install"])  # and always asks
    assert [work.state()["kind"] for work in opened] == ["install", "install"]


def test_the_installer_of_the_installed_version_says_so(
    sandbox: Sandbox, opened: list[Setup]
) -> None:
    make_program(sandbox.target)

    assert setup.handled(["install"])

    assert [work.state()["kind"] for work in opened] == ["present"]
    assert sandbox.started == []  # not before the user asks
    opened[0].skip()  # Close
    assert sandbox.started == []


def test_not_now_opens_the_installed_version(sandbox: Sandbox) -> None:
    make_program(sandbox.target, "0.13.2")
    plan = plan_for(sandbox.source, sandbox.target)

    Setup(plan).skip()

    assert sandbox.started == [sandbox.target]


@pytest.mark.parametrize("arguments", [["app"], ["search", "x"], ["install"], ["uninstall"], []])
def test_nothing_is_offered_to_a_developer(arguments: list[str]) -> None:
    assert not setup.handled(arguments)  # not the portable build


def test_the_entry_in_windows_settings(sandbox: Sandbox, monkeypatch: pytest.MonkeyPatch) -> None:
    import winreg

    assert sys.platform == "win32"
    monkeypatch.undo()
    monkeypatch.setenv(paths.ENV_HOME, str(sandbox.data))
    name = f"DeepSearch-test-{time.time_ns()}"
    key_path = rf"{installed.UNINSTALL_KEY}\{name}"
    installed.register(sandbox.target, "0.14.0", 290_000_000, key_name=name)
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            command = winreg.QueryValueEx(key, "UninstallString")[0]
            assert command == f'"{sandbox.target}\\pythonw.exe" -m deepsearch uninstall'
            assert winreg.QueryValueEx(key, "DisplayVersion")[0] == "0.14.0"
    finally:
        installed.unregister(key_name=name)
    installed.unregister(key_name=name)  # already gone: fine
    with pytest.raises(FileNotFoundError):
        winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path)
