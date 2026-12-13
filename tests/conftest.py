"""Shared pytest configuration.

Every test gets its level marker from the folder it lives in, so a marker can't be forgotten:
``tests/unit/`` -> ``unit``, ``tests/integration/`` -> ``integration``, and so on.
A test outside these folders is a collection error instead of being silently skipped by ``-m``.
"""

from collections.abc import Iterator
from pathlib import Path

import pytest

from deepsearch.core import crash_log

_TESTS_ROOT = Path(__file__).parent
_LEVEL_FOLDERS = ("unit", "integration", "e2e", "e2e_ui")


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        folder = item.path.relative_to(_TESTS_ROOT).parts[0]
        if folder not in _LEVEL_FOLDERS:
            raise pytest.UsageError(
                f"{item.nodeid}: tests must live under one of tests/{{{','.join(_LEVEL_FOLDERS)}}}/"
            )
        item.add_marker(folder)


@pytest.fixture(autouse=True)
def _own_app_dir(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> Iterator[None]:
    """Every test gets its own per-user folder (ADR-020), so no test can read or write the
    developer's real index or config in %LOCALAPPDATA%\\DeepSearch. A crash log a command
    started (``core/crash_log.py``) stops with the test."""
    monkeypatch.setenv("DEEPSEARCH_HOME", str(tmp_path_factory.mktemp("app_dir")))
    yield
    crash_log.uninstall()
