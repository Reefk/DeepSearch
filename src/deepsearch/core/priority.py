"""Run the indexing worker out of the user's way (ADR-023).

Only the CPU priority is lowered: other programs get the processor first, for every thread of the
worker, ONNX Runtime's included. On Windows the priority class becomes *below normal*; elsewhere
the usual ``nice`` value is raised. Either way it is a wish, not a need: if the system refuses,
indexing goes on at normal priority.

Not Windows' *background mode* (``PROCESS_MODE_BACKGROUND_BEGIN``), which ADR-023 first chose: it
lowers disk and memory priority to "very low" as well, and the worker then couldn't load the model
(measured 2026-12-15, e5-small: 18 s at normal priority, 20 s below normal, not done after 200 s
in background mode).
"""

import logging
import os
import sys
from collections.abc import Callable

log = logging.getLogger(__name__)

BELOW_NORMAL_PRIORITY_CLASS = 0x00004000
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


def _windows_below_normal() -> bool:
    if sys.platform != "win32":  # also tells the type checker ctypes.WinDLL exists below
        return False
    import ctypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    kernel32.SetPriorityClass.argtypes = (ctypes.c_void_p, ctypes.c_uint32)
    kernel32.SetPriorityClass.restype = ctypes.c_int
    process = kernel32.GetCurrentProcess()
    return bool(kernel32.SetPriorityClass(process, BELOW_NORMAL_PRIORITY_CLASS))
