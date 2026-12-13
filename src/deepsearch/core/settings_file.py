"""Saving the folder lists the app's settings change (``index.roots`` and
``index.exclude_folders``) into ``config.yaml`` (owner, 2026-12-13: one file the app, the CLI and
the user share).

Only those two keys change; every other setting in the file is kept. The file is read and
written as YAML data, so comments in it are lost: the previous version is kept next to it as
``config.yaml.bak``. The new file is written beside the old one and then swapped in, so a crash
never leaves half a file.
"""

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import yaml

from deepsearch.core.config import ConfigError

BACKUP_SUFFIX = ".bak"
HEADER = (
    "# DeepSearch settings. The app's Settings page rewrites index.roots and\n"
    "# index.exclude_folders here (comments are not kept); the previous version is in\n"
    "# config.yaml.bak. See config.yaml.example for every setting.\n"
)


def save_folders(config_file: Path, roots: Sequence[Path], exclude_folders: Sequence[Path]) -> None:
    """Write ``roots`` and ``exclude_folders`` into ``config_file`` (created if missing)."""
    data = _read(config_file)
    index = data.setdefault("index", {})
    if not isinstance(index, dict):
        raise ConfigError(f"'index' in {config_file} isn't a section; fix the file by hand.")
    index["roots"] = [str(root) for root in roots]
    if exclude_folders:
        index["exclude_folders"] = [str(folder) for folder in exclude_folders]
    else:
        index.pop("exclude_folders", None)  # pyright: ignore[reportUnknownMemberType]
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
