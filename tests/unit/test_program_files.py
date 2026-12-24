"""Copying, replacing and deleting the program folder (``desktop/program_files.py``): only
DeepSearch's own files, and all or nothing."""

import importlib.metadata
import sys
import zipfile
from pathlib import Path

import pytest
from program_folder import make_program

from deepsearch.desktop import program_files
from deepsearch.desktop.program_files import LIST_NAME, ProgramFilesError

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="a Windows program folder")


def ignore(share: float) -> None:
    pass


def names(folder: Path) -> set[str]:
    return {path.relative_to(folder).as_posix() for path in folder.rglob("*") if path.is_file()}


def test_a_first_install_copies_only_the_programs_own_files(tmp_path: Path) -> None:
    downloads = make_program(tmp_path / "הורדות")  # extracted straight into Downloads
    (downloads / "tax return.pdf").write_text("private", encoding="utf-8")
    target = tmp_path / "Programs" / "DeepSearch"
    shares: list[float] = []

    program_files.install(downloads, target, shares.append)

    assert names(target) == {*program_files.read_list(downloads), LIST_NAME}
    assert shares == sorted(shares)
    assert shares[-1] == 1.0
    assert program_files.version(target) == "0.14.0"


def test_an_update_replaces_the_old_version_and_leaves_nothing_of_it(tmp_path: Path) -> None:
    target = make_program(tmp_path / "DeepSearch", "0.13.2", **{"lib/old_module.py": "gone"})
    source = make_program(tmp_path / "new")

    program_files.install(source, target, ignore)

    assert program_files.version(target) == "0.14.0"
    assert not (target / "lib/old_module.py").exists()
    assert sorted(path.name for path in tmp_path.iterdir()) == ["DeepSearch", "new"]


@pytest.mark.parametrize("damage", ["missing", "cut short"])
def test_a_damaged_new_version_changes_nothing(tmp_path: Path, damage: str) -> None:
    target = make_program(tmp_path / "DeepSearch", "0.13.2")
    source = make_program(tmp_path / "new")
    broken = source / "lib/deepsearch/__init__.py"
    broken.unlink() if damage == "missing" else broken.write_text("", encoding="utf-8")

    with pytest.raises(ProgramFilesError, match="copied"):
        program_files.install(source, target, ignore)

    assert program_files.version(target) == "0.13.2"
    assert (target / "DeepSearch.exe").read_text(encoding="utf-8") == "program 0.13.2"
    assert sorted(path.name for path in tmp_path.iterdir()) == ["DeepSearch", "new"]


def test_the_old_version_comes_back_if_the_new_one_cant_take_its_place(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = make_program(tmp_path / "DeepSearch", "0.13.2")
    source = make_program(tmp_path / "new")
    real = program_files._rename  # pyright: ignore[reportPrivateUsage]

    def refuse_the_new_one(folder: Path, to: Path) -> None:
        if folder.name.endswith(program_files.NEW):
            raise PermissionError("in use")
        real(folder, to)

    monkeypatch.setattr(program_files, "_rename", refuse_the_new_one)

    with pytest.raises(ProgramFilesError, match="Another program"):
        program_files.install(source, target, ignore)

    assert program_files.version(target) == "0.13.2"
    assert sorted(path.name for path in tmp_path.iterdir()) == ["DeepSearch", "new"]


def test_after_a_power_cut_between_the_renames_the_old_version_is_put_back(tmp_path: Path) -> None:
    make_program(tmp_path / "DeepSearch.old", "0.13.2")

    program_files.recover(tmp_path / "DeepSearch")

    assert program_files.version(tmp_path / "DeepSearch") == "0.13.2"


def test_a_folder_with_someone_elses_files_is_never_replaced(tmp_path: Path) -> None:
    target = tmp_path / "DeepSearch"
    target.mkdir()
    (target / "my notes.txt").write_text("mine", encoding="utf-8")

    with pytest.raises(ProgramFilesError, match="other files"):
        program_files.install(make_program(tmp_path / "new"), target, ignore)

    assert names(target) == {"my notes.txt"}


def test_deleting_leaves_the_users_own_files(tmp_path: Path) -> None:
    folder = make_program(tmp_path / "DeepSearch")
    (folder / "lib" / "my notes.txt").write_text("mine", encoding="utf-8")

    assert program_files.delete(folder) == []

    assert names(folder) == {"lib/my notes.txt"}


def test_deleting_an_untouched_program_removes_its_folder(tmp_path: Path) -> None:
    folder = make_program(tmp_path / "DeepSearch")

    program_files.delete(folder)

    assert not folder.exists()


def test_a_program_deletes_itself_though_python_keeps_its_zip_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = make_program(tmp_path / "DeepSearch")
    with zipfile.ZipFile(folder / "lib.zip", "w") as packed:
        packed.writestr("some_package/__init__.py", "")
    with (folder / LIST_NAME).open("a", encoding="utf-8") as file:
        file.write(f"{(folder / 'lib.zip').stat().st_size}\tlib.zip\n")
    monkeypatch.syspath_prepend(str(folder / "lib.zip"))
    with pytest.raises(importlib.metadata.PackageNotFoundError):
        importlib.metadata.version("not-there")  # looks in every zip on the path
    with pytest.raises(PermissionError):
        (folder / "lib.zip").rename(folder / "moved.zip")

    program_files.delete(folder)

    assert not folder.exists()


@pytest.mark.parametrize("name", ["../outside.txt", "C:/outside.txt", "/outside.txt", "a:stream"])
def test_a_list_that_names_a_file_outside_the_folder_is_refused(tmp_path: Path, name: str) -> None:
    outside = tmp_path / "outside.txt"
    outside.write_text("mine", encoding="utf-8")
    folder = make_program(tmp_path / "DeepSearch")
    with (folder / LIST_NAME).open("a", encoding="utf-8") as file:
        file.write(f"4\t{name}\n")

    assert not program_files.is_ours(folder)
    program_files.delete(folder)
    assert outside.exists()
    assert (folder / "DeepSearch.exe").exists()


def test_a_link_to_another_folder_is_not_ours(tmp_path: Path) -> None:
    assert sys.platform == "win32"
    import _winapi

    real = make_program(tmp_path / "elsewhere")
    _winapi.CreateJunction(str(real), str(tmp_path / "DeepSearch"))

    assert not program_files.is_ours(tmp_path / "DeepSearch")
    with pytest.raises(ProgramFilesError, match="link"):
        program_files.delete(tmp_path / "DeepSearch")
    assert (real / "DeepSearch.exe").exists()


@pytest.mark.parametrize(
    ("a", "b", "newer"),
    [("0.14.0", "0.13.2", True), ("0.9.0", "0.10.0", False), ("1.0.0", "1.0.0", False)],
)
def test_versions_are_compared_as_numbers(a: str, b: str, newer: bool) -> None:
    assert program_files.is_newer(a, b) is newer
