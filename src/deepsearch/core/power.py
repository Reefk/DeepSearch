"""Whether the computer runs on battery (Phase 9): background indexing pauses then
(``index.pause_on_battery``), since embedding keeps the processor busy and drains a laptop.

Asked from the system itself, with no extra package: Windows' ``GetSystemPowerStatus``, or
Linux's ``/sys/class/power_supply``. When the answer isn't known (another system, no battery
information, an error), the computer counts as plugged in: indexing never stops for a guess.
"""

import ctypes
import logging
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

log = logging.getLogger(__name__)

CHECK_EVERY = 5.0
"""Seconds an answer is kept: the worker asks after every file."""
LINUX_SUPPLIES = Path("/sys/class/power_supply")
MAINS_TYPES = frozenset({"Mains", "USB"})
"""Supplies that power the computer from a socket (a laptop's charger may report as USB-C)."""
AC_OFFLINE = 0
"""Windows' ``ACLineStatus``: 0 on battery, 1 plugged in, 255 unknown."""


class SystemPowerStatus(ctypes.Structure):
    """Windows' ``SYSTEM_POWER_STATUS``."""

    _fields_ = (
        ("ACLineStatus", ctypes.c_ubyte),
        ("BatteryFlag", ctypes.c_ubyte),
        ("BatteryLifePercent", ctypes.c_ubyte),
        ("SystemStatusFlag", ctypes.c_ubyte),
        ("BatteryLifeTime", ctypes.c_ulong),
        ("BatteryFullLifeTime", ctypes.c_ulong),
    )


def windows_on_battery(
    get_status: Callable[[SystemPowerStatus], bool] | None = None,
) -> bool | None:
    """Windows' answer; ``None`` if it gives none. ``get_status`` fills the structure (tests)."""
    status = SystemPowerStatus()
    if get_status is None:
        if sys.platform != "win32":
            return None
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        ok = bool(kernel32.GetSystemPowerStatus(ctypes.byref(status)))
    else:
        ok = get_status(status)
    if not ok or status.ACLineStatus not in (0, 1):
        return None
    return status.ACLineStatus == AC_OFFLINE


def linux_on_battery(supplies: Path = LINUX_SUPPLIES) -> bool | None:
    """Linux's answer from the power supplies; ``None`` if they don't say. Plugged in if any
    socket supply is online; on battery if none is and a battery is discharging."""
    if not supplies.is_dir():
        return None
    sockets: list[bool] = []
    discharging = False
    for supply in supplies.iterdir():
        kind = _read(supply / "type")
        if kind in MAINS_TYPES:
            online = _read(supply / "online")
            if online in ("0", "1"):
                sockets.append(online == "1")
        elif kind == "Battery" and _read(supply / "status") == "Discharging":
            discharging = True
    if any(sockets):
        return False
    if discharging:
        return True
    return False if sockets else None


def on_battery() -> bool:
    """Whether this computer runs on battery now; ``False`` when unknown. Never raises."""
    try:
        if sys.platform == "win32":
            answer = windows_on_battery()
        elif sys.platform.startswith("linux"):
            answer = linux_on_battery()
        else:
            answer = None
    except (OSError, ValueError, AttributeError) as exc:
        log.debug("The power status couldn't be read: %s", exc)
        answer = None
    return bool(answer)


class PowerCheck:
    """:func:`on_battery`, asked at most every :data:`CHECK_EVERY` seconds."""

    def __init__(
        self,
        ask: Callable[[], bool] = on_battery,
        clock: Callable[[], float] = time.monotonic,
        every: float = CHECK_EVERY,
    ) -> None:
        self._ask = ask
        self._clock = clock
        self._every = every
        self._lock = threading.Lock()
        self._answer = False
        self._asked_at: float | None = None

    def on_battery(self) -> bool:
        with self._lock:
            now = self._clock()
            if self._asked_at is None or now - self._asked_at >= self._every:
                self._answer = self._ask()
                self._asked_at = now
            return self._answer


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="ascii", errors="replace").strip()
    except OSError:
        return ""
