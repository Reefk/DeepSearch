"""The user's Documents and Desktop folders, indexed before the rest (ADR-023)."""

import sys
from pathlib import Path

import pytest

from deepsearch.ingest import user_folders


def test_elsewhere_the_folders_are_under_home(tmp_path: Path) -> None:
    (tmp_path / "Documents").mkdir()
    (tmp_path / "Desktop").mkdir()

    assert user_folders.first_folders(platform="linux", home=tmp_path) == (
        tmp_path / "Documents",
        tmp_path / "Desktop",
    )


def test_a_folder_that_is_not_there_is_left_out(tmp_path: Path) -> None:
    (tmp_path / "Desktop").mkdir()

    assert user_folders.first_folders(platform="linux", home=tmp_path) == (tmp_path / "Desktop",)


def test_on_windows_the_system_says_where_they_are(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """OneDrive often moves them out of the home folder."""
    moved = {"Documents": tmp_path / "OneDrive" / "Documents", "Desktop": tmp_path / "OneDrive"}
    for folder in moved.values():
        folder.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(user_folders, "_known_folder", moved.get)

    assert user_folders.first_folders(platform="win32", home=tmp_path / "home") == (
        moved["Documents"],
        moved["Desktop"],
    )


def test_on_windows_home_is_the_fallback_when_the_system_cant_say(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "Documents").mkdir()
    monkeypatch.setattr(user_folders, "_known_folder", lambda name: None)

    assert user_folders.first_folders(platform="win32", home=tmp_path) == (tmp_path / "Documents",)


@pytest.mark.skipif(sys.platform != "win32", reason="asks Windows")
def test_windows_knows_this_users_folders() -> None:
    """The real call: a path for each name (whether it exists depends on the PC)."""
    for name in user_folders.NAMES:
        folder = user_folders._known_folder(name)  # pyright: ignore[reportPrivateUsage]
        assert folder is not None and folder.is_absolute()
