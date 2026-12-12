"""Where DeepSearch keeps its own files (core/paths.py, ADR-020), and how config.yaml is found."""

from pathlib import Path

import pytest

from deepsearch.core import paths
from deepsearch.core.config import load_settings


@pytest.fixture(autouse=True)
def _empty_cwd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An empty folder, so a developer's real ./config.yaml can't leak in."""
    monkeypatch.chdir(tmp_path)


def test_windows_uses_local_app_data() -> None:
    env = {"LOCALAPPDATA": "C:/Users/me/AppData/Local"}

    assert paths.app_dir(env, "win32") == Path("C:/Users/me/AppData/Local/DeepSearch")


def test_other_systems_use_the_xdg_data_folder() -> None:
    assert paths.app_dir({"XDG_DATA_HOME": "/data"}, "linux") == Path("/data/deepsearch")
    assert paths.app_dir({}, "linux") == Path.home() / ".local" / "share" / "deepsearch"


def test_deepsearch_home_overrides_the_system_folder() -> None:
    env = {"DEEPSEARCH_HOME": "D:/portable", "LOCALAPPDATA": "C:/x"}

    assert paths.app_dir(env, "win32") == Path("D:/portable")


def test_the_index_lives_in_the_per_user_folder_by_default() -> None:
    home = paths.app_dir()  # the per-test folder (tests/conftest.py)

    storage = load_settings(environ={}).storage

    assert storage.db_path == home / "deepsearch.db"
    assert storage.vectors_path == home / "vectors.usearch"
    assert not home.joinpath("deepsearch.db").exists()  # nothing is created by loading


def test_config_in_the_per_user_folder_is_used() -> None:
    (paths.app_dir() / "config.yaml").write_text("search:\n  mode: semantic\n", encoding="utf-8")

    assert load_settings(environ={}).search.mode == "semantic"


def test_config_in_the_current_folder_comes_first(tmp_path: Path) -> None:
    (paths.app_dir() / "config.yaml").write_text("search:\n  mode: semantic\n", encoding="utf-8")
    (tmp_path / "config.yaml").write_text("search:\n  mode: lexical\n", encoding="utf-8")

    assert load_settings(environ={}).search.mode == "lexical"


def test_a_relative_storage_path_counts_from_the_config_file(tmp_path: Path) -> None:
    folder = tmp_path / "settings"
    folder.mkdir()
    config = folder / "config.yaml"
    config.write_text("storage:\n  db_path: index/my.db\n", encoding="utf-8")

    settings = load_settings(config, environ={})

    assert settings.storage.db_path == folder / "index" / "my.db"
    assert settings.storage.vectors_path == paths.app_dir() / "vectors.usearch"  # not set: default


def test_an_absolute_storage_path_is_kept(tmp_path: Path) -> None:
    config = tmp_path / "config.yaml"
    target = tmp_path / "elsewhere" / "x.db"
    config.write_text(f"storage:\n  db_path: {target.as_posix()}\n", encoding="utf-8")

    assert load_settings(config, environ={}).storage.db_path == target


def test_deepsearch_home_is_not_read_as_a_setting() -> None:
    """DEEPSEARCH_<SECTION>__<KEY> names a setting; DEEPSEARCH_HOME names a place."""
    settings = load_settings(environ={"DEEPSEARCH_HOME": "D:/elsewhere"})

    assert settings.search.mode == "hybrid"


def test_an_old_index_in_data_is_found(tmp_path: Path) -> None:
    old = tmp_path / "data" / "deepsearch.db"
    old.parent.mkdir()
    old.write_bytes(b"")

    assert paths.old_index(tmp_path, tmp_path / "new" / "deepsearch.db") == old.resolve()
    assert paths.old_index(tmp_path, old) is None  # the settings use it: nothing to move
    assert paths.old_index(tmp_path / "data", old) is None  # no data/ under that folder
