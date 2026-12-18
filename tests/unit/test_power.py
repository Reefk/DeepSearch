"""Whether the computer runs on battery (core/power.py): Windows' answer through a fake
structure, Linux's from fake power-supply folders, and the cached check. No real battery needed."""

from collections.abc import Callable
from pathlib import Path

import pytest

from deepsearch.core import power
from deepsearch.core.power import PowerCheck, SystemPowerStatus


def windows(ac_line: int, ok: bool = True) -> Callable[[SystemPowerStatus], bool]:
    def fill(status: SystemPowerStatus) -> bool:
        status.ACLineStatus = ac_line
        return ok

    return fill


@pytest.mark.parametrize(
    ("ac_line", "ok", "expected"),
    [
        (0, True, True),  # on battery
        (1, True, False),  # plugged in
        (255, True, None),  # Windows doesn't know (a desktop PC may say this)
        (0, False, None),  # the call failed
    ],
)
def test_windows_answer(ac_line: int, ok: bool, expected: bool | None) -> None:
    assert power.windows_on_battery(windows(ac_line, ok)) is expected


def supply(root: Path, name: str, **files: str) -> None:
    folder = root / name
    folder.mkdir(parents=True)
    for key, value in files.items():
        (folder / key).write_text(value + "\n", encoding="ascii")


def test_linux_plugged_in_laptop(tmp_path: Path) -> None:
    supply(tmp_path, "AC", type="Mains", online="1")
    supply(tmp_path, "BAT0", type="Battery", status="Charging")

    assert power.linux_on_battery(tmp_path) is False


def test_linux_laptop_on_battery(tmp_path: Path) -> None:
    supply(tmp_path, "AC", type="Mains", online="0")
    supply(tmp_path, "BAT0", type="Battery", status="Discharging")

    assert power.linux_on_battery(tmp_path) is True


def test_linux_charger_over_usb_c_counts_as_plugged_in(tmp_path: Path) -> None:
    supply(tmp_path, "AC", type="Mains", online="0")
    supply(tmp_path, "ucsi-source-psy-1", type="USB", online="1")
    supply(tmp_path, "BAT0", type="Battery", status="Discharging")  # not updated yet

    assert power.linux_on_battery(tmp_path) is False


def test_linux_battery_alone_says_by_its_status(tmp_path: Path) -> None:
    supply(tmp_path, "BAT0", type="Battery", status="Discharging")

    assert power.linux_on_battery(tmp_path) is True


def test_linux_without_power_information_is_unknown(tmp_path: Path) -> None:
    assert power.linux_on_battery(tmp_path / "missing") is None
    assert power.linux_on_battery(tmp_path) is None  # a desktop or a container: no supplies


def test_unknown_counts_as_plugged_in(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(power, "windows_on_battery", lambda: None)
    monkeypatch.setattr(power, "linux_on_battery", lambda: None)

    assert power.on_battery() is False


def test_an_error_counts_as_plugged_in(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken() -> bool | None:
        raise OSError("no power information")

    monkeypatch.setattr(power, "windows_on_battery", broken)
    monkeypatch.setattr(power, "linux_on_battery", broken)

    assert power.on_battery() is False


def test_the_check_asks_the_system_at_most_every_few_seconds() -> None:
    answers = iter([True, False])
    asked: list[bool] = []
    now = [100.0]

    def ask() -> bool:
        asked.append(True)
        return next(answers)

    check = PowerCheck(ask, clock=lambda: now[0], every=5.0)

    assert check.on_battery() is True
    now[0] += 4.9
    assert check.on_battery() is True  # kept
    now[0] += 0.1
    assert check.on_battery() is False  # asked again
    assert len(asked) == 2
