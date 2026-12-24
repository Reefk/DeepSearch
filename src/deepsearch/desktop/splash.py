"""The small "DeepSearch is starting" window, on screen while the app loads.

Loading the libraries and the search models takes from 10 seconds to about a minute on a busy PC,
and until then the app has nothing to show: a double-click looked like it did nothing.
``__main__`` calls :func:`show_for` before it imports the rest of DeepSearch, and the app calls
:func:`close` once its own window is up. A start that fails or ends early takes it along: its
thread is a daemon.

A green bar shows how far the start is. The start tells it when a real step ends (:func:`reached`);
in between it creeps towards the next step, slower and slower, and never gets there by itself.

Plain Windows API calls like ``winapi``: anything bigger (pywebview) is part of the wait. It never
takes the keyboard focus, and a problem here never stops the start.
"""

import ctypes
import logging
import math
import sys
import threading
import time
from collections.abc import Callable
from ctypes import wintypes

log = logging.getLogger(__name__)

TITLE = "DeepSearch is starting"
"""Not the app window's title, so the two can be told apart."""
NAME_TEXT = "DeepSearch"
STATUS_TEXT = "Starting"
HINT_TEXT = "This can take up to a minute"
WIDTH, HEIGHT = 340, 128
"""At 100% screen scaling."""

PROGRAM, MODEL, READY = 0.15, 0.70, 1.0
"""How full the bar is when each step ends: DeepSearch's own code is loaded, the search model is
loaded, the page is ready to show. Shares of a measured start (2 s, 7 s and 4 s)."""
STEPS = ((PROGRAM, 2.0), (MODEL, 7.0), (READY, 4.0))
"""Each step's end and its usual seconds, for the creeping."""
FULL_BAR_SECONDS = 0.3
"""How long the full bar stays on the screen."""

_current: Splash | None = None


def wanted(arguments: list[str], platform: str = sys.platform) -> bool:
    """Only the desktop app's own start, and not one that stays in the tray (``--hidden``)."""
    return platform == "win32" and arguments == ["app"]


def show_for(arguments: list[str]) -> None:
    """Show it if ``deepsearch`` was started with these arguments to open the app's window."""
    global _current
    if not wanted(arguments):
        return
    try:
        splash = Splash()
        splash.start()
        _current = splash
    except Exception:  # only a courtesy: the app starts without it
        log.warning("The starting window couldn't show", exc_info=True)


def close() -> None:
    """Take it off the screen. Safe to call when it never showed, and twice."""
    global _current
    splash, _current = _current, None
    if splash is not None:
        splash.stop()


def reached(mark: float) -> None:
    """The start got this far (``PROGRAM``, ``MODEL``). Safe to call when it never showed."""
    if _current is not None:
        _current.progress.reached(mark)


def finish() -> None:
    """Fill the bar, and leave it on the screen for a moment. ``close`` takes it away."""
    if _current is not None:
        _current.progress.reached(READY)
        time.sleep(FULL_BAR_SECONDS)


class Progress:
    """How full the bar is. It never goes back, and is full only once ``READY`` is reached."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._state = (0.0, clock())  # how full at the last step's end, and when that was

    def reached(self, mark: float) -> None:
        start, _ = self._state
        if mark > start:
            self._state = (mark, self._clock())

    def share(self) -> float:
        start, since = self._state
        for end, seconds in STEPS:
            if start < end:
                return start + (end - start) * 0.95 * (
                    1 - math.exp((since - self._clock()) / seconds)
                )
        return 1.0


class Splash:
    """The window, on a thread of its own that draws it and moves its bar."""

    def __init__(self) -> None:
        self.progress = Progress()
        self._thread = threading.Thread(target=self._run, name="deepsearch-splash", daemon=True)
        self._ready = threading.Event()
        self.hwnd: int | None = None

    def start(self, timeout: float = 3.0) -> None:
        self._thread.start()
        self._ready.wait(timeout)

    def stop(self, timeout: float = 3.0) -> None:
        if self.hwnd is not None and self._thread.is_alive() and sys.platform == "win32":
            from deepsearch.desktop import winapi

            winapi.user32.PostMessageW(self.hwnd, winapi.WM_CLOSE, 0, 0)
            self._thread.join(timeout)

    def _run(self) -> None:
        try:
            if sys.platform == "win32":
                self._show()
        except Exception:
            log.warning("The starting window failed", exc_info=True)
        finally:
            self._ready.set()

    def _show(self) -> None:
        assert sys.platform == "win32"
        from deepsearch.desktop import winapi

        user32, gdi32 = winapi.user32, _gdi()
        # As pywebview does later: Windows wants it before the process's first window, or the
        # app's own window would be blurry on a scaled screen.
        user32.SetProcessDPIAware()
        scale = (user32.GetDpiForSystem() or 96) / 96

        def px(value: int) -> int:
            return round(value * scale)

        icon_size = px(48)
        picture = winapi.make_icon(icon_size)
        cream = gdi32.CreateSolidBrush(0xF5F9FA)  # colours are 0xBBGGRR; the page's background
        big = gdi32.CreateFontW(-px(20), 0, 0, 0, 600, 0, 0, 0, 1, 0, 0, 5, 0, "Segoe UI")
        small = gdi32.CreateFontW(-px(13), 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 5, 0, "Segoe UI")
        green, track = gdi32.CreateSolidBrush(0x5A9A3E), gdi32.CreateSolidBrush(0xDDE4E6)
        width, height = px(WIDTH), px(HEIGHT)
        # Drawn in memory and copied to the screen in one call. Drawn straight on the screen, the
        # window was empty between wiping it and writing the text, and with Python busy loading
        # that took long enough to see: it flashed white twice a second.
        screen = user32.GetDC(None)
        canvas = gdi32.CreateCompatibleDC(screen)
        bitmap = gdi32.CreateCompatibleBitmap(screen, width, height)
        user32.ReleaseDC(None, screen)
        blank = gdi32.SelectObject(canvas, bitmap)

        def draw() -> None:
            dc, share = canvas, self.progress.share()
            left, top, right, bottom = px(92), px(100), px(WIDTH - 24), px(106)
            filled = left + round((right - left) * share)
            for box, brush in (
                ((0, 0, width, height), cream),
                ((left, top, right, bottom), track),
                ((left, top, filled, bottom), green),
            ):
                user32.FillRect(dc, ctypes.byref(wintypes.RECT(*box)), brush)
            gdi32.SetBkMode(dc, 1)  # text without a box behind it
            if picture:
                top = px((HEIGHT - 48) // 2)
                user32.DrawIconEx(dc, px(24), top, picture, icon_size, icon_size, 0, None, 3)
            for text, y, font, colour in (
                (NAME_TEXT, 24, big, 0x1A1F1F),
                (f"{STATUS_TEXT}... {int(share * 100)}%", 53, small, 0x1A1F1F),
                (HINT_TEXT, 74, small, 0x6B7373),
            ):
                gdi32.SelectObject(dc, font)
                gdi32.SetTextColor(dc, colour)
                gdi32.TextOutW(dc, px(92), px(y), text, len(text))

        def paint(hwnd: int) -> None:
            page = PAINTSTRUCT()
            dc = user32.BeginPaint(hwnd, ctypes.byref(page))
            gdi32.BitBlt(dc, 0, 0, width, height, canvas, 0, 0, SRCCOPY)
            user32.EndPaint(hwnd, ctypes.byref(page))

        def window_proc(hwnd: int, message: int, wparam: int, lparam: int) -> int:
            if message == WM_PAINT:
                paint(hwnd)
                return 0
            if message == WM_TIMER:
                draw()
                user32.InvalidateRect(hwnd, None, False)  # False: don't wipe it first
                return 0
            if message == winapi.WM_CLOSE:
                user32.DestroyWindow(hwnd)
                return 0
            if message == winapi.WM_DESTROY:
                user32.PostQuitMessage(0)
                return 0
            return user32.DefWindowProcW(hwnd, message, wparam, lparam)

        instance = winapi.kernel32.GetModuleHandleW(None)
        window_class = winapi.WNDCLASSW()
        proc = winapi.WNDPROC(window_proc)  # kept until the loop below ends: Windows calls it
        window_class.lpfnWndProc = proc
        window_class.hInstance = instance
        window_class.lpszClassName = f"DeepSearchSplash-{id(self)}"
        if not user32.RegisterClassW(ctypes.byref(window_class)):
            raise ctypes.WinError(ctypes.get_last_error())
        x = (user32.GetSystemMetrics(0) - width) // 2
        y = (user32.GetSystemMetrics(1) - height) // 2
        try:
            draw()
            hwnd = user32.CreateWindowExW(
                WS_EX_TOPMOST | WS_EX_NOACTIVATE | winapi.WS_EX_TOOLWINDOW,
                window_class.lpszClassName, TITLE, WS_POPUP,
                x, y, width, height, None, None, instance, None,
            )  # fmt: skip
            if not hwnd:
                raise ctypes.WinError(ctypes.get_last_error())
            winapi.round_corners(hwnd)
            user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
            user32.UpdateWindow(hwnd)  # drawn now, not when the busy process gets to it
            user32.SetTimer(hwnd, 1, TICK_MS, None)
            self.hwnd = hwnd
            self._ready.set()
            message = wintypes.MSG()
            while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
                user32.DispatchMessageW(ctypes.byref(message))
        finally:
            user32.UnregisterClassW(window_class.lpszClassName, instance)
            if picture:
                user32.DestroyIcon(picture)
            gdi32.SelectObject(canvas, blank)
            gdi32.DeleteDC(canvas)
            for thing in (bitmap, cream, green, track, big, small):
                gdi32.DeleteObject(thing)


WM_PAINT, WM_TIMER = 0x000F, 0x0113
WS_POPUP = 0x80000000
WS_EX_TOPMOST, WS_EX_NOACTIVATE = 0x8, 0x08000000
SW_SHOWNOACTIVATE = 4
SRCCOPY = 0x00CC0020
TICK_MS = 100


class PAINTSTRUCT(ctypes.Structure):
    _fields_ = [
        ("hdc", wintypes.HDC),
        ("fErase", wintypes.BOOL),
        ("rcPaint", wintypes.RECT),
        ("fRestore", wintypes.BOOL),
        ("fIncUpdate", wintypes.BOOL),
        ("rgbReserved", ctypes.c_byte * 32),
    ]


def _gdi() -> ctypes.CDLL:
    """The drawing library, and the argument types of the calls only this window makes (so
    64-bit handles aren't cut to 32 bits)."""
    assert sys.platform == "win32"
    from deepsearch.desktop.winapi import user32

    h, dc, i = wintypes.HWND, wintypes.HDC, ctypes.c_int
    user32.BeginPaint.argtypes = [h, ctypes.POINTER(PAINTSTRUCT)]
    user32.BeginPaint.restype = dc
    user32.EndPaint.argtypes = [h, ctypes.POINTER(PAINTSTRUCT)]
    user32.DrawIconEx.argtypes = [dc, i, i, wintypes.HICON, i, i, wintypes.UINT, wintypes.HBRUSH, wintypes.UINT]  # noqa: E501  # fmt: skip
    user32.InvalidateRect.argtypes = [h, ctypes.c_void_p, wintypes.BOOL]
    user32.GetDC.argtypes = [h]
    user32.GetDC.restype = dc
    user32.ReleaseDC.argtypes = [h, dc]
    user32.FillRect.argtypes = [dc, ctypes.POINTER(wintypes.RECT), wintypes.HBRUSH]
    user32.ShowWindow.argtypes = [h, i]
    user32.UpdateWindow.argtypes = [h]
    user32.SetTimer.argtypes = [h, ctypes.c_size_t, wintypes.UINT, ctypes.c_void_p]
    gdi32 = ctypes.WinDLL("gdi32")
    gdi32.CreateSolidBrush.argtypes = [wintypes.DWORD]
    gdi32.CreateSolidBrush.restype = wintypes.HBRUSH
    gdi32.CreateCompatibleDC.argtypes = [dc]
    gdi32.CreateCompatibleDC.restype = dc
    gdi32.CreateCompatibleBitmap.argtypes = [dc, i, i]
    gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
    gdi32.DeleteDC.argtypes = [dc]
    gdi32.BitBlt.argtypes = [dc, i, i, i, i, dc, i, i, wintypes.DWORD]
    gdi32.CreateFontW.argtypes = [i, i, i, i, i, *[wintypes.DWORD] * 8, wintypes.LPCWSTR]
    gdi32.CreateFontW.restype = wintypes.HFONT
    gdi32.SelectObject.argtypes = [dc, wintypes.HGDIOBJ]
    gdi32.SelectObject.restype = wintypes.HGDIOBJ
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.SetBkMode.argtypes = [dc, i]
    gdi32.SetTextColor.argtypes = [dc, wintypes.DWORD]
    gdi32.TextOutW.argtypes = [dc, i, i, wintypes.LPCWSTR, i]
    return gdi32
