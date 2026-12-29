"""Saving what the app's Settings panel changes (``index.roots``, ``index.exclude_folders``,
``index.pause_on_battery``, ``desktop.taskbar``, ``appearance`` and ``assistants``)
into ``config.yaml`` (owner, 2026-12-13: one file the app, the CLI and the user share).

Only those keys change; every other setting in the file is kept. The file is read and
written as YAML data, so comments in it are lost: the previous version is kept next to it as
``config.yaml.bak``. The new file is written beside the old one and then swapped in, so a crash
never leaves half a file.
"""

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import yaml

from deepsearch.core.config import AppearanceSettings, AssistantSettings, ConfigError

BACKUP_SUFFIX = ".bak"
HEADER = (
    "# Unbury settings. The app's Settings page rewrites index.roots,\n"
    "# index.exclude_folders, index.pause_on_battery, desktop.taskbar, appearance and\n"
    "# assistants here (comments are not kept); the previous version is in config.yaml.bak. See\n"
    "# config.yaml.example for every setting.\n"
)


def save_folders(config_file: Path, roots: Sequence[Path], exclude_folders: Sequence[Path]) -> None:
    """Write ``roots`` and ``exclude_folders`` into ``config_file`` (created if missing)."""
    data = _read(config_file)
    index = _section(data, "index", config_file)
    index["roots"] = [str(root) for root in roots]
    if exclude_folders:
        index["exclude_folders"] = [str(folder) for folder in exclude_folders]
    else:
        index.pop("exclude_folders", None)
    _write(config_file, data)


def save_pause_on_battery(config_file: Path, on: bool) -> None:
    """Write ``index.pause_on_battery`` into ``config_file`` (created if missing)."""
    data = _read(config_file)
    _section(data, "index", config_file)["pause_on_battery"] = on
    _write(config_file, data)


def save_taskbar(config_file: Path, on: bool) -> None:
    """Write ``desktop.taskbar`` into ``config_file`` (created if missing)."""
    data = _read(config_file)
    _section(data, "desktop", config_file)["taskbar"] = on
    _write(config_file, data)


def save_appearance(config_file: Path, chosen: AppearanceSettings) -> None:
    """Write how the window looks (``appearance``) into ``config_file`` (created if missing).
    Only what differs from the defaults: versions before this setting refuse a file that has it,
    so going back to the defaults makes the file fit them again."""
    data = _read(config_file)
    _section(data, "appearance", config_file)  # refuses a file where it isn't a section
    data["appearance"] = chosen.model_dump(exclude_defaults=True)
    if not data["appearance"]:
        del data["appearance"]
    _write(config_file, data)


def save_assistants(config_file: Path, chosen: AssistantSettings) -> None:
    """Write what AI assistants may see (``assistants``) into ``config_file`` (created if
    missing)."""
    data = _read(config_file)
    section = _section(data, "assistants", config_file)
    section["enabled"] = chosen.enabled
    section["folders"] = [str(folder) for folder in chosen.folders]
    _write(config_file, data)


def make_storage_relative(config_file: Path) -> None:
    """Before the folder of ``config_file`` moves: name the index's files in that folder by their
    place in it, so they are found after the move too. An index somewhere else keeps its place, and
    a file with nothing to change isn't rewritten."""
    data = _read(config_file)
    storage = data.get("storage")
    if not isinstance(storage, dict):
        return
    places: dict[str, Any] = storage  # pyright: ignore[reportUnknownVariableType]
    changed = False
    for name, value in places.items():
        if isinstance(value, str) and Path(value).is_relative_to(config_file.parent):
            places[name] = str(Path(value).relative_to(config_file.parent))
            changed = True
    if changed:
        _write(config_file, data)


def _section(data: dict[str, Any], name: str, config_file: Path) -> dict[str, Any]:
    section = data.setdefault(name, {})
    if not isinstance(section, dict):
        raise ConfigError(f"'{name}' in {config_file} isn't a section; fix the file by hand.")
    return section  # pyright: ignore[reportUnknownVariableType]


def _write(config_file: Path, data: dict[str, Any]) -> None:
    text = HEADER + yaml.safe_dump(data, allow_unicode=True, sort_keys=False)
    config_file.parent.mkdir(parents=True, exist_ok=True)
    if config_file.exists():
        backup = config_file.with_name(config_file.name + BACKUP_SUFFIX)
        backup.write_bytes(config_file.read_bytes())
    temporary = config_file.with_name(config_file.name + ".new")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(config_file)  # one step: the old file or the new one, never half


def _read(config_file: Path) -> dict[str, Any]:
    if not config_file.exists():
        return {}
    try:
        data = yaml.safe_load(config_file.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError(f"{config_file} isn't valid YAML, so it wasn't changed: {exc}") from exc
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ConfigError(f"{config_file} must hold settings (a mapping); it wasn't changed.")
    return data  # pyright: ignore[reportUnknownVariableType]
