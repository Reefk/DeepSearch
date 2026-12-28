"""Unbury's installer taking over from DeepSearch, its old name (``desktop/takeover.py``). All in
temporary folders: ``old`` replaces this computer's own folders, shortcuts and list of programs."""

import sys
import time
from dataclasses import dataclass
from pathlib import Path

import pytest
import yaml
from program_folder import make_program

from deepsearch.core import paths
from deepsearch.core.config import load_settings
from deepsearch.desktop import installed, instance, program_files, setup, shortcut, takeover
from deepsearch.desktop.setup import Kind, Plan, Setup, plan_for

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="a Windows program")


@dataclass
class Computer:
    source: Path
    local: Path
    places: dict[str, Path]
    entries: list[str]
    """What Settings → Apps lists."""
    closed: list[str]

    @property
    def old_data(self) -> Path:
        return self.local / "DeepSearch"

    @property
    def data(self) -> Path:
        return self.local / "Unbury"

    @property
    def old_program(self) -> Path:
        return self.local / "Programs" / "DeepSearch"

    @property
    def program(self) -> Path:
        return self.local / "Programs" / "Unbury"

    def links(self, name: str) -> set[str]:
        return {place for place, folder in self.places.items() if (folder / name).exists()}

    def plan(self) -> Plan:
        return plan_for(self.source, self.program)


@pytest.fixture
def computer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Computer:
    """DeepSearch 1.1.0 is installed and used, with a Desktop and a Start menu shortcut."""
    local = tmp_path / "משתמש" / "Local"
    places = {name: tmp_path / name for name in installed.ALL_LINKS}
    box = Computer(
        make_program(tmp_path / "Downloads" / "Unbury", "1.2.0"), local, places, ["DeepSearch"], []
    )
    monkeypatch.delenv(paths.ENV_HOME, raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.chdir(tmp_path)  # no config.yaml of the developer's
    monkeypatch.setattr(shortcut, "special_folder", places.__getitem__)

    def register(folder: Path, version: str, size: int) -> None:
        box.entries.append("Unbury")

    def unregister(*, key_name: str) -> None:
        box.entries.remove(key_name)

    def close(folder: Path, timeout: float = 0, app_name: str = "Unbury") -> bool:
        box.closed.append(f"{app_name}: {folder.name}")
        return True

    monkeypatch.setattr(installed, "register", register)
    monkeypatch.setattr(installed, "unregister", unregister)
    monkeypatch.setattr(instance, "close_running", close)

    for folder in places.values():
        folder.mkdir()
    for name in ("Desktop", "Programs"):
        (places[name] / "DeepSearch.lnk").write_text("old", encoding="utf-8")
    make_program(box.old_program, "1.1.0", program="DeepSearch.exe")
    box.old_data.mkdir()
    for name in ("deepsearch.db", "deepsearch.db-wal", "vectors.usearch", "DeepSearch-blue.ico"):
        (box.old_data / name).write_text(f"old {name}", encoding="utf-8")
    (box.old_data / "config.yaml").write_text(
        yaml.safe_dump({"index": {"roots": [str(tmp_path / "Documents")]}}), encoding="utf-8"
    )
    return box


def finish(work: Setup) -> dict[str, object]:
    work.start(False)
    deadline = time.monotonic() + 40
    while work.state()["screen"] == "working":
        assert time.monotonic() < deadline
        time.sleep(0.01)
    return work.state()


def test_unbury_takes_the_place_of_deepsearch(computer: Computer, tmp_path: Path) -> None:
    plan = computer.plan()
    assert (plan.kind, plan.old_version, plan.version) == (Kind.MOVE, "1.1.0", "1.2.0")

    assert finish(Setup(plan))["screen"] == "done"

    settings = load_settings()
    assert settings.index.roots == [tmp_path / "Documents"]
    assert settings.storage.db_path == computer.data / "deepsearch.db"
    for name in ("deepsearch.db", "deepsearch.db-wal", "vectors.usearch"):
        assert (computer.data / name).read_text(encoding="utf-8") == f"old {name}"
    assert not (computer.data / "DeepSearch-blue.ico").exists()
    assert program_files.version(computer.program) == "1.2.0"
    assert not computer.old_program.exists()
    assert not computer.old_data.exists()
    assert computer.links("Unbury.lnk") == {"Desktop", "Programs"}
    assert computer.links("DeepSearch.lnk") == set()
    assert computer.entries == ["Unbury"]
    assert computer.closed == ["Unbury: Unbury", "DeepSearch: DeepSearch"]
    assert computer.plan().kind is Kind.PRESENT  # opening the installer again: nothing to do


def test_shortcuts_are_made_where_the_old_ones_were(computer: Computer) -> None:
    (computer.places["Desktop"] / "DeepSearch.lnk").unlink()
    (computer.places["Startup"] / "DeepSearch.lnk").write_text("old", encoding="utf-8")

    assert finish(Setup(computer.plan()))["screen"] == "done"

    assert computer.links("Unbury.lnk") == {"Programs", "Startup"}
    assert computer.links("DeepSearch.lnk") == set()


def test_an_index_kept_somewhere_else_stays_there(computer: Computer, tmp_path: Path) -> None:
    elsewhere = tmp_path / "Big disk" / "deepsearch.db"
    storage = {
        "db_path": str(elsewhere),
        "vectors_path": str(computer.old_data / "vectors.usearch"),
    }
    config = computer.old_data / "config.yaml"
    config.write_text(yaml.safe_dump({"storage": storage}), encoding="utf-8")

    assert finish(Setup(computer.plan()))["screen"] == "done"

    settings = load_settings()
    assert settings.storage.db_path == elsewhere
    # Named in full in the old folder: it has to be found in the new one.
    assert settings.storage.vectors_path == computer.data / "vectors.usearch"
    assert settings.storage.vectors_path.is_file()


def test_an_index_in_use_leaves_deepsearch_working_and_try_again_goes_on(
    computer: Computer, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = program_files.rename
    monkeypatch.setattr(program_files, "rename", lambda path, to: real(path, to, timeout=0.3))
    work = Setup(computer.plan())

    with (computer.old_data / "deepsearch.db").open(encoding="utf-8"):
        state = finish(work)

    assert state["screen"] == "failed"
    assert "try again" in str(state["error"])
    assert (computer.old_data / "deepsearch.db").is_file()
    assert program_files.is_ours(computer.old_program)
    assert computer.links("DeepSearch.lnk") == {"Desktop", "Programs"}
    assert computer.entries == ["DeepSearch"]

    assert finish(work)["screen"] == "done"
    assert (computer.data / "deepsearch.db").is_file()
    assert computer.entries == ["Unbury"]


def test_an_open_deepsearch_that_cant_be_closed_changes_nothing(
    computer: Computer, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        instance, "close_running", lambda folder, app_name="Unbury": app_name == "Unbury"
    )

    state = finish(Setup(computer.plan()))

    assert state["screen"] == "failed"
    assert "DeepSearch is still open" in str(state["error"])
    assert not computer.program.exists()
    assert (computer.old_data / "deepsearch.db").is_file()


def test_the_rest_is_done_after_the_computer_went_off(computer: Computer) -> None:
    old = takeover.find()
    assert old is not None
    takeover.move_data(old)  # and then nothing more

    plan = computer.plan()
    assert plan.kind is Kind.MOVE
    assert finish(Setup(plan))["screen"] == "done"

    assert (computer.data / "deepsearch.db").is_file()
    assert not computer.old_program.exists()
    assert computer.entries == ["Unbury"]


def test_an_extracted_deepsearch_that_was_never_installed(computer: Computer) -> None:
    program_files.delete(computer.old_program)

    plan = computer.plan()
    assert (plan.kind, plan.old_version) == (Kind.MOVE, "")


def test_two_used_indexes_are_both_left_alone(computer: Computer) -> None:
    computer.data.mkdir()
    (computer.data / "config.yaml").write_text("{}", encoding="utf-8")

    plan = computer.plan()
    assert (plan.kind, plan.old) == (Kind.INSTALL, None)


def test_a_file_of_someone_else_in_the_new_folder_is_never_deleted(computer: Computer) -> None:
    computer.data.mkdir()
    mine = computer.data / "my own file.txt"
    mine.write_text("mine", encoding="utf-8")

    state = finish(Setup(computer.plan()))

    assert state["screen"] == "failed"
    assert "holds other files" in str(state["error"])
    assert mine.read_text(encoding="utf-8") == "mine"
    assert (computer.old_data / "deepsearch.db").is_file()


def test_not_now_changes_nothing(computer: Computer) -> None:
    work = Setup(computer.plan())

    work.skip()

    assert not work.run_from_here  # it would start with an empty index
    assert not computer.program.exists()
    assert computer.links("DeepSearch.lnk") == {"Desktop", "Programs"}


def test_a_data_folder_of_the_users_own_is_never_taken_over(
    computer: Computer, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv(paths.ENV_HOME, str(tmp_path / "home"))

    assert computer.plan().kind is Kind.INSTALL


def test_without_deepsearch_nothing_is_offered(
    computer: Computer, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "new computer"))

    assert takeover.find() is None


def test_the_window_has_texts_for_every_kind() -> None:
    page = setup.PAGE.read_text(encoding="utf-8")
    assert all(f"\n  {kind}: {{" in page for kind in Kind)


def test_the_old_app_is_asked_by_its_old_name(tmp_path: Path) -> None:
    assert instance.names(tmp_path, "DeepSearch").quit.startswith("DeepSearch.Quit.")
    assert instance.names(tmp_path).quit.startswith("Unbury.Quit.")
