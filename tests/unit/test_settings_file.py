"""Saving the folder lists and the taskbar and battery switches into config.yaml
(core/settings_file.py)."""

from pathlib import Path
from typing import Any

import pytest
import yaml

from deepsearch.core.config import (
    AppearanceSettings,
    AssistantSettings,
    ConfigError,
    Settings,
    load_settings,
)
from deepsearch.core.settings_file import (
    save_appearance,
    save_assistants,
    save_folders,
    save_pause_on_battery,
    save_taskbar,
)


def read(path: Path) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def test_roots_and_exclude_folders_are_written_under_index(tmp_path: Path) -> None:
    config = tmp_path / "config.yaml"
    docs, private = tmp_path / "docs", tmp_path / "docs" / "private"

    save_folders(config, [docs], [private])

    assert read(config) == {"index": {"roots": [str(docs)], "exclude_folders": [str(private)]}}


def test_other_keys_and_sections_in_the_file_are_kept(tmp_path: Path) -> None:
    config = tmp_path / "config.yaml"
    config.write_text(
        "search:\n  mode: hybrid\nindex:\n  exclude: ['.git']\n  roots: ['old']\n",
        encoding="utf-8",
    )

    save_folders(config, [tmp_path / "docs"], [])

    data = read(config)
    assert data["search"] == {"mode": "hybrid"}
    assert data["index"]["exclude"] == [".git"]
    assert data["index"]["roots"] == [str(tmp_path / "docs")]


def test_an_empty_exclude_list_removes_the_key(tmp_path: Path) -> None:
    config = tmp_path / "config.yaml"
    save_folders(config, [tmp_path / "docs"], [tmp_path / "docs" / "private"])

    save_folders(config, [tmp_path / "docs"], [])

    assert "exclude_folders" not in read(config)["index"]


def test_a_missing_file_and_its_folder_are_created(tmp_path: Path) -> None:
    config = tmp_path / "new" / "folder" / "config.yaml"

    save_folders(config, [tmp_path], [])

    assert read(config)["index"]["roots"] == [str(tmp_path)]
    assert not config.with_name("config.yaml.bak").exists()  # nothing to back up


def test_the_previous_file_is_kept_as_a_backup(tmp_path: Path) -> None:
    config = tmp_path / "config.yaml"
    old_text = "# my comment\nsearch:\n  mode: hybrid\n"
    config.write_text(old_text, encoding="utf-8")

    save_folders(config, [tmp_path / "docs"], [])

    backup = tmp_path / "config.yaml.bak"
    assert backup.read_text(encoding="utf-8") == old_text
    assert "roots" in config.read_text(encoding="utf-8")


def test_a_hebrew_path_survives_a_round_trip(tmp_path: Path) -> None:
    config = tmp_path / "הגדרות" / "config.yaml"
    folder = tmp_path / "מסמכים" / "עבודה"
    skipped = folder / "פרטי"

    save_folders(config, [folder], [skipped])

    assert "מסמכים" in config.read_text(encoding="utf-8")  # written as text, not \u escapes
    settings = load_settings(config)
    assert settings.index.roots == [folder]
    assert settings.index.exclude_folders == [skipped]


def test_invalid_yaml_is_refused_and_the_file_is_left_alone(tmp_path: Path) -> None:
    config = tmp_path / "config.yaml"
    broken = "index: [unclosed\n  roots: : :\n"
    config.write_text(broken, encoding="utf-8")

    with pytest.raises(ConfigError, match="valid YAML"):
        save_folders(config, [tmp_path], [])

    assert config.read_text(encoding="utf-8") == broken
    assert not (tmp_path / "config.yaml.bak").exists()


def test_a_file_that_is_not_a_mapping_is_refused(tmp_path: Path) -> None:
    config = tmp_path / "config.yaml"
    config.write_text("- just\n- a list\n", encoding="utf-8")

    with pytest.raises(ConfigError, match="mapping"):
        save_folders(config, [tmp_path], [])

    assert config.read_text(encoding="utf-8") == "- just\n- a list\n"


def test_an_index_that_is_not_a_section_is_refused(tmp_path: Path) -> None:
    config = tmp_path / "config.yaml"
    config.write_text("index: 5\n", encoding="utf-8")

    with pytest.raises(ConfigError, match="isn't a section"):
        save_folders(config, [tmp_path], [])

    assert config.read_text(encoding="utf-8") == "index: 5\n"


# --- the taskbar switch -----------------------------------------------------------------------


def test_the_taskbar_switch_is_written_under_desktop_and_the_rest_is_kept(tmp_path: Path) -> None:
    config = tmp_path / "config.yaml"
    config.write_text("desktop:\n  hotkey: ctrl+alt+k\nindex:\n  roots: []\n", encoding="utf-8")

    save_taskbar(config, False)

    assert read(config) == {
        "desktop": {"hotkey": "ctrl+alt+k", "taskbar": False},
        "index": {"roots": []},
    }
    assert load_settings(config, environ={}).desktop.taskbar is False


def test_the_taskbar_switch_is_on_by_default_and_can_be_saved_into_a_new_file(
    tmp_path: Path,
) -> None:
    config = tmp_path / "new" / "config.yaml"
    assert Settings().desktop.taskbar is True

    save_taskbar(config, True)

    assert read(config) == {"desktop": {"taskbar": True}}


def test_a_desktop_that_is_not_a_section_is_refused(tmp_path: Path) -> None:
    config = tmp_path / "config.yaml"
    config.write_text("desktop: 3\n", encoding="utf-8")

    with pytest.raises(ConfigError, match="'desktop'"):
        save_taskbar(config, False)
    assert config.read_text(encoding="utf-8") == "desktop: 3\n"


# --- the battery switch ----------------------------------------------------------------------


def test_the_battery_switch_is_written_under_index_and_the_rest_is_kept(tmp_path: Path) -> None:
    config = tmp_path / "config.yaml"
    config.write_text("index:\n  roots: [docs]\nsearch:\n  mode: hybrid\n", encoding="utf-8")
    assert Settings().index.pause_on_battery is True  # on by default

    save_pause_on_battery(config, False)

    assert read(config) == {
        "index": {"roots": ["docs"], "pause_on_battery": False},
        "search": {"mode": "hybrid"},
    }
    assert load_settings(config, environ={}).index.pause_on_battery is False


def test_only_the_looks_that_differ_from_the_defaults_are_saved(tmp_path: Path) -> None:
    config = tmp_path / "config.yaml"
    config.write_text("index:\n  roots: []\n", encoding="utf-8")

    save_appearance(config, AppearanceSettings(theme="dark"))

    assert read(config) == {"index": {"roots": []}, "appearance": {"theme": "dark"}}
    assert load_settings(config, environ={}).appearance == AppearanceSettings(theme="dark")

    save_appearance(config, AppearanceSettings())  # older versions can read the file again

    assert read(config) == {"index": {"roots": []}}


def test_what_assistants_may_see_is_saved_and_read_back(tmp_path: Path) -> None:
    config = tmp_path / "config.yaml"
    config.write_text("search:\n  mode: lexical\n", encoding="utf-8")
    chosen = AssistantSettings(enabled=True, folders=[tmp_path / "מסמכים"])

    save_assistants(config, chosen)

    settings = load_settings(config, {})
    assert settings.assistants == chosen
    assert settings.search.mode == "lexical"
