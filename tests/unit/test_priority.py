"""Background priority for the indexing worker (core/priority.py): a wish, never a need."""

import os

import pytest

from deepsearch.core.priority import NICE_INCREMENT, lower_priority


def test_a_lower_priority_when_windows_agrees() -> None:
    assert lower_priority(platform="win32", windows=lambda: True) is True


def test_indexing_goes_on_when_windows_refuses() -> None:
    assert lower_priority(platform="win32", windows=lambda: False) is False


def test_indexing_goes_on_when_the_call_fails() -> None:
    def broken() -> bool:
        raise OSError("access denied")

    assert lower_priority(platform="win32", windows=broken) is False


def test_elsewhere_the_nice_value_is_raised(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[int] = []

    def nice(increment: int) -> int:
        asked.append(increment)
        return increment

    monkeypatch.setattr(os, "nice", nice, raising=False)

    assert lower_priority(platform="linux") is True
    assert asked == [NICE_INCREMENT]


def test_a_refused_nice_is_no_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def nice(increment: int) -> int:
        raise PermissionError("not allowed")

    monkeypatch.setattr(os, "nice", nice, raising=False)

    assert lower_priority(platform="linux") is False
