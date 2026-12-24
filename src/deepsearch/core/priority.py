"""How fast Windows lets our processes run: the indexing worker out of the user's way (ADR-023),
and the app that answers searches at full speed (:func:`full_speed`).

Only the CPU priority is lowered: other programs get the processor first, for every thread of the
worker, ONNX Runtime's included. On Windows the priority class becomes *below normal*; elsewhere
the usual ``nice`` value is raised. Either way it is a wish, not a need: if the system refuses,
indexing goes on at normal priority.

Not Windows' *background mode* (``PROCESS_MODE_BACKGROUND_BEGIN``), which ADR-023 first chose: it
lowers disk and memory priority to "very low" as well, and the worker then couldn't load the model
(measured 2026-12-15, e5-small: 18 s at normal priority, 20 s below normal, not done after 200 s
in background mode).

Windows 11 may also run a process without a visible window in its power-saving *efficiency mode*
(EcoQoS): slow clock, efficiency cores only. For indexing that is no small saving (measured
2026-12-22, the image model on an i7-13620H: 3.47 s a photo instead of 0.16 s), so the worker asks
not to be. It still gives way: that is what the priority is for. ``index.pause_on_battery`` is the
setting for a laptop on battery.

The app asks the same, at normal priority: its window is often behind others or closed, and a search
on the owner's index took 3.9 s in efficiency mode instead of 0.7 s (measured 2026-12-24).
"""

import logging
import os
import sys
from collections.abc import Callable
from typing import Any

log = logging.getLogger(__name__)

BELOW_NORMAL_PRIORITY_CLASS = 0x00004000
PROCESS_POWER_THROTTLING = 4
POWER_THROTTLING_EXECUTION_SPEED = 1
NICE_INCREMENT = 10
"""How much lower than normal a worker runs outside Windows (19 is the lowest)."""


def lower_priority(
    *, platform: str = sys.platform, windows: Callable[[], bool] | None = None
) -> bool:
    """Lower this process's CPU priority. Returns whether the system agreed."""
    try:
        if platform == "win32":
            agreed = (windows or _windows_below_normal)()
        else:
            nice: Callable[[int], int] | None = getattr(os, "nice", None)
            if nice is None:
                return False
            nice(NICE_INCREMENT)
            agreed = True
    except OSError as exc:
        log.warning("Couldn't lower the indexing priority (%s); it runs at normal priority", exc)
        return False
    if not agreed:
        log.warning("Windows refused a lower priority; indexing runs at normal priority")
    return agreed


def full_speed(*, platform: str = sys.platform, windows: Callable[[], bool] | None = None) -> bool:
    """Keep this process out of Windows' efficiency mode; its priority stays normal. Returns
    whether that is settled: other systems have no such mode. Never an error."""
    if platform != "win32":
        return True
    try:
        agreed = (windows or _windows_full_speed)()
    except OSError as exc:
        log.info("Couldn't turn efficiency mode off (%s); searches may be slower", exc)
        return False
    if not agreed:  # Windows 10 before 1709 doesn't know it
        log.info("Windows keeps the choice of speed; searches may be slower in the background")
    return agreed


def _windows_full_speed() -> bool:
    if sys.platform != "win32":  # also tells the type checker ctypes.WinDLL exists below
        return False
    import ctypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    return _full_speed(kernel32, kernel32.GetCurrentProcess())


def _windows_below_normal() -> bool:
    if sys.platform != "win32":  # also tells the type checker ctypes.WinDLL exists below
        return False
    import ctypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    kernel32.SetPriorityClass.argtypes = (ctypes.c_void_p, ctypes.c_uint32)
    kernel32.SetPriorityClass.restype = ctypes.c_int
    process = kernel32.GetCurrentProcess()
    if not _full_speed(kernel32, process):  # Windows 10 before 1709 doesn't know it
        log.info("Windows keeps the choice of speed for indexing; it may run in efficiency mode")
    return bool(kernel32.SetPriorityClass(process, BELOW_NORMAL_PRIORITY_CLASS))


def _full_speed(kernel32: Any, process: int | None) -> bool:
    """Turn Windows' efficiency mode off for this process, instead of leaving it the choice."""
    import ctypes

    class PowerThrottling(ctypes.Structure):  # PROCESS_POWER_THROTTLING_STATE
        _fields_ = [
            ("version", ctypes.c_uint32),
            ("control_mask", ctypes.c_uint32),  # what this process decides
            ("state_mask", ctypes.c_uint32),  # what it turns on: nothing
        ]

    state = PowerThrottling(1, POWER_THROTTLING_EXECUTION_SPEED, 0)
    kernel32.SetProcessInformation.argtypes = (
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_void_p,
        ctypes.c_uint32,
    )
    kernel32.SetProcessInformation.restype = ctypes.c_int
    return bool(
        kernel32.SetProcessInformation(
            process, PROCESS_POWER_THROTTLING, ctypes.byref(state), ctypes.sizeof(state)
        )
    )
