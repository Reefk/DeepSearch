"""``deepsearch doctor`` warns about an SQLite with the WAL-reset bug (ADR-023)."""

import pytest

from deepsearch.cli.doctor import Status, has_wal_reset_bug, sqlite_version


@pytest.mark.parametrize(
    ("version", "affected"),
    [
        ("3.7.0", True),  # WAL arrived with the bug
        ("3.45.3", True),  # python.org's Python 3.12.8
        ("3.44.5", True),
        ("3.44.6", False),  # backport
        ("3.50.6", True),
        ("3.50.7", False),  # backport
        ("3.51.2", True),
        ("3.51.3", False),  # the fix
        ("3.54.1", False),  # uv's Python 3.12.16
        ("4.0.0", False),
    ],
)
def test_the_bug_is_found_by_version(version: str, affected: bool) -> None:
    assert has_wal_reset_bug(version) is affected


def test_an_affected_version_is_a_warning_with_a_fix() -> None:
    check = sqlite_version("3.45.3")

    assert check.status is Status.WARNING
    assert "3.45.3" in check.detail
    assert "uv python install" in check.fix


def test_a_fixed_version_is_ok() -> None:
    assert sqlite_version("3.54.1").status is Status.OK
