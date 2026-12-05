"""Shared pytest configuration.

Every test gets its level marker from the folder it lives in, so a marker can't be forgotten:
``tests/unit/`` -> ``unit``, ``tests/integration/`` -> ``integration``, and so on.
A test outside these folders is a collection error instead of being silently skipped by ``-m``.
"""

from pathlib import Path

import pytest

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
