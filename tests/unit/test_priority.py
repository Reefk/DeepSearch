"""Background priority for the indexing worker (core/priority.py): a wish, never a need."""

import os
import subprocess
import sys

import pytest

from deepsearch.core.priority import NICE_INCREMENT, full_speed, lower_priority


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


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' efficiency mode")
def test_windows_may_not_choose_efficiency_mode_for_indexing() -> None:
    """In a process of its own: the settings hold for the whole process, here the tests'."""
    code = """
import ctypes
from deepsearch.core.priority import BELOW_NORMAL_PRIORITY_CLASS, lower_priority
assert lower_priority()
kernel32 = ctypes.WinDLL("kernel32")
kernel32.GetCurrentProcess.restype = ctypes.c_void_p
process = ctypes.c_void_p(kernel32.GetCurrentProcess())
state = (ctypes.c_uint32 * 3)(1, 0, 0)  # version, what the process decides, what it turned on
assert kernel32.GetProcessInformation(process, 4, state, 12)
print(state[1], state[2], kernel32.GetPriorityClass(process) == BELOW_NORMAL_PRIORITY_CLASS)
"""
    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=60, check=False
    )

    assert done.stdout.split() == ["1", "0", "True"], done.stderr


def test_full_speed_says_whether_windows_agreed() -> None:
    assert full_speed(platform="win32", windows=lambda: True) is True
    assert full_speed(platform="win32", windows=lambda: False) is False


def test_searching_goes_on_when_full_speed_cant_be_asked() -> None:
    def broken() -> bool:
        raise OSError("access denied")

    assert full_speed(platform="win32", windows=broken) is False


def test_elsewhere_there_is_no_efficiency_mode_to_turn_off() -> None:
    def never() -> bool:
        raise AssertionError("not on this system")

    assert full_speed(platform="linux", windows=never) is True


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' efficiency mode")
def test_full_speed_keeps_the_normal_priority() -> None:
    code = """
import ctypes
from deepsearch.core.priority import full_speed
kernel32 = ctypes.WinDLL("kernel32")
kernel32.GetCurrentProcess.restype = ctypes.c_void_p
process = ctypes.c_void_p(kernel32.GetCurrentProcess())
before = kernel32.GetPriorityClass(process)
assert full_speed()
state = (ctypes.c_uint32 * 3)(1, 0, 0)  # version, what the process decides, what it turned on
assert kernel32.GetProcessInformation(process, 4, state, 12)
print(state[1], state[2], kernel32.GetPriorityClass(process) == before)
"""
    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=60, check=False
    )

    assert done.stdout.split() == ["1", "0", "True"], done.stderr
