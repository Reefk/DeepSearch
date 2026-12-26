"""The Windows parts of the desktop app, through the Windows API (ctypes), with no extra library
(ADR-015; the usual tray library, pystray, is LGPL):

- :class:`Tray`: the tray icon and its menu, the global shortcut (``RegisterHotKey``), and the
  banner (a Windows notification) that says the app runs. They need a window to receive their
  messages, so a thread of its own makes a hidden one and runs its message loop.
- :func:`single_instance`: a named mutex, so a second ``deepsearch app`` doesn't start, and
  :func:`open_running`, with which it asks the running app to open its window instead.
- :func:`set_app_id`: the process's own app ID, so the taskbar shows DeepSearch, not Python;
- :func:`style_window`: a taskbar button or none, rounded corners (Windows 11), and
  :func:`bring_to_front`; :func:`taskbar_has_focus`;
- :func:`ask`: a Yes / No / Cancel question (Quit during indexing).

Windows only: importing this module elsewhere raises ``OSError`` (no ``WinDLL``).
"""

import ctypes
import logging
import sys
import threading
from collections.abc import Callable
from ctypes import wintypes

from deepsearch.desktop import icon
from deepsearch.desktop.hotkey import Hotkey

assert sys.platform == "win32", "deepsearch.desktop.winapi is Windows-only"

log = logging.getLogger(__name__)

user32 = ctypes.WinDLL("user32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi")
ole32 = ctypes.WinDLL("ole32")

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(
    LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
)

# Messages and flags (from the Windows SDK headers).
WM_DESTROY = 0x0002
WM_CLOSE = 0x0010
WM_COMMAND = 0x0111
WM_HOTKEY = 0x0312
WM_LBUTTONUP = 0x0202
WM_RBUTTONUP = 0x0205
WM_APP = 0x8000
WM_TRAY = WM_APP + 1  # our tray icon's callback message
MOD_NOREPEAT = 0x4000  # holding the keys down doesn't repeat the shortcut
NIM_ADD, NIM_MODIFY, NIM_DELETE = 0, 1, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP, NIF_INFO = 0x1, 0x2, 0x4, 0x10
NIIF_USER, NIIF_NOSOUND, NIIF_LARGE_ICON = 0x4, 0x10, 0x20  # the banner: our icon, no sound
NIN_BALLOONUSERCLICK = 0x0405  # the banner was clicked
MF_STRING, MF_SEPARATOR = 0x0, 0x800
TPM_RIGHTBUTTON, TPM_RETURNCMD, TPM_NONOTIFY = 0x2, 0x100, 0x80
SM_CXICON, SM_CXSMICON = 11, 49
LR_DEFAULTCOLOR = 0
ERROR_ALREADY_EXISTS = 183
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x80
WS_EX_APPWINDOW = 0x40000
DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWCP_ROUND = 2
HOTKEY_ID = 1
HWND_BROADCAST = 0xFFFF
ASFW_ANY = 0xFFFFFFFF  # any process may take the foreground (as DWORD -1)
MENU_OPEN, MENU_QUIT = 1, 2
MB_YESNOCANCEL, MB_ICONQUESTION, MB_SETFOREGROUND, MB_TOPMOST = 0x3, 0x20, 0x10000, 0x40000
IDYES, IDNO = 6, 7
HWND_TOPMOST, HWND_NOTOPMOST = -1, -2
SWP_NOSIZE, SWP_NOMOVE, SWP_ASYNCWINDOWPOS = 0x1, 0x2, 0x4000


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
    ]


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", wintypes.HICON),
        ("szTip", wintypes.WCHAR * 128),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("szInfo", wintypes.WCHAR * 256),
        ("uVersion", wintypes.UINT),
        ("szInfoTitle", wintypes.WCHAR * 64),
        ("dwInfoFlags", wintypes.DWORD),
        ("guidItem", GUID),
        ("hBalloonIcon", wintypes.HICON),
    ]


INFINITE = 0xFFFFFFFF


def _declare() -> None:
    """Argument and result types, so 64-bit handles aren't cut to 32 bits."""
    h, u, w, lp = wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
    user32.DefWindowProcW.argtypes = [h, u, w, lp]
    user32.DefWindowProcW.restype = LRESULT
    user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
    user32.RegisterClassW.restype = wintypes.ATOM
    user32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]
    user32.CreateWindowExW.argtypes = [
        wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        h, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
    ]  # fmt: skip
    user32.CreateWindowExW.restype = h
    user32.DestroyWindow.argtypes = [h]
    user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), h, u, u]
    user32.GetMessageW.restype = wintypes.BOOL
    user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.DispatchMessageW.restype = LRESULT
    user32.PostMessageW.argtypes = [h, u, w, lp]
    user32.MessageBoxW.argtypes = [h, wintypes.LPCWSTR, wintypes.LPCWSTR, u]
    user32.MessageBoxW.restype = ctypes.c_int
    user32.PostQuitMessage.argtypes = [ctypes.c_int]
    user32.RegisterHotKey.argtypes = [h, ctypes.c_int, u, u]
    user32.RegisterHotKey.restype = wintypes.BOOL
    user32.UnregisterHotKey.argtypes = [h, ctypes.c_int]
    user32.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]
    user32.RegisterWindowMessageW.restype = u
    user32.CreatePopupMenu.restype = wintypes.HMENU
    user32.AppendMenuW.argtypes = [wintypes.HMENU, u, ctypes.c_size_t, wintypes.LPCWSTR]
    user32.TrackPopupMenu.argtypes = [
        wintypes.HMENU, u, ctypes.c_int, ctypes.c_int, ctypes.c_int, h, ctypes.c_void_p,
    ]  # fmt: skip
    user32.TrackPopupMenu.restype = ctypes.c_int
    user32.DestroyMenu.argtypes = [wintypes.HMENU]
    user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    user32.AllowSetForegroundWindow.argtypes = [wintypes.DWORD]
    user32.AllowSetForegroundWindow.restype = wintypes.BOOL
    user32.SetForegroundWindow.argtypes = [h]
    user32.SetForegroundWindow.restype = wintypes.BOOL
    user32.GetForegroundWindow.restype = h
    user32.GetClassNameW.argtypes = [h, wintypes.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.restype = ctypes.c_int
    user32.SetWindowPos.argtypes = [h, h, *[ctypes.c_int] * 4, u]
    user32.IsWindowVisible.argtypes = [h]
    user32.IsWindowVisible.restype = wintypes.BOOL
    user32.IsIconic.argtypes = [h]
    shell32.SetCurrentProcessExplicitAppUserModelID.argtypes = [wintypes.LPCWSTR]
    shell32.SetCurrentProcessExplicitAppUserModelID.restype = ctypes.c_long
    shell32.GetCurrentProcessExplicitAppUserModelID.argtypes = [ctypes.POINTER(ctypes.c_void_p)]
    shell32.GetCurrentProcessExplicitAppUserModelID.restype = ctypes.c_long
    ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
    ole32.CoTaskMemFree.restype = None
    user32.IsIconic.restype = wintypes.BOOL
    user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    user32.CreateIconFromResourceEx.argtypes = [
        ctypes.c_char_p, wintypes.DWORD, wintypes.BOOL, wintypes.DWORD,
        ctypes.c_int, ctypes.c_int, u,
    ]  # fmt: skip
    user32.CreateIconFromResourceEx.restype = wintypes.HICON
    user32.DestroyIcon.argtypes = [wintypes.HICON]
    user32.GetWindowLongPtrW.argtypes = [h, ctypes.c_int]
    user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    user32.SetWindowLongPtrW.argtypes = [h, ctypes.c_int, ctypes.c_ssize_t]
    user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
    shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
    shell32.Shell_NotifyIconW.restype = wintypes.BOOL
    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    kernel32.GetModuleHandleW.restype = wintypes.HMODULE
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    dwmapi.DwmSetWindowAttribute.argtypes = [h, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
    kernel32.CreateEventW.argtypes = [
        wintypes.LPVOID,
        wintypes.BOOL,
        wintypes.BOOL,
        wintypes.LPCWSTR,
    ]
    kernel32.CreateEventW.restype = wintypes.HANDLE
    kernel32.SetEvent.argtypes = [wintypes.HANDLE]
    kernel32.ResetEvent.argtypes = [wintypes.HANDLE]
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.WaitForSingleObject.restype = wintypes.DWORD


_declare()


class Tray:
    """The tray icon (left click opens, right click shows Open / Quit) and the global shortcut.

    The callbacks run on the tray's own thread. ``start`` returns once both are set up and tells
    whether the shortcut could be registered: another app may already use it. ``open_message``:
    the name of the message :func:`open_running` sends, which opens the window too.
    ``quit_message``: the name of the one an update sends (``instance.close_running``)."""

    def __init__(
        self,
        *,
        tooltip: str,
        hotkey: Hotkey | None,
        on_hotkey: Callable[[], None],
        on_open: Callable[[], None],
        on_quit: Callable[[], None],
        open_message: str | None = None,
        quit_message: str | None = None,
        on_quit_message: Callable[[], None] = lambda: None,
    ) -> None:
        self._tooltip = tooltip[:127]
        self._open_message = user32.RegisterWindowMessageW(open_message) if open_message else 0
        self._quit_message = user32.RegisterWindowMessageW(quit_message) if quit_message else 0
        self._on_quit_message = on_quit_message
        self._hotkey = hotkey
        self._on_hotkey = on_hotkey
        self._on_open = on_open
        self._on_quit = on_quit
        self._thread = threading.Thread(target=self._run, name="deepsearch-tray", daemon=True)
        self._ready = threading.Event()
        self._hwnd: int | None = None
        self._icon: int | None = None
        self._banner_icon: int | None = None
        self._class_name = f"DeepSearchTray-{id(self)}"
        self._wndproc = WNDPROC(self._window_proc)  # kept: Windows calls it until the end
        self._taskbar_created = user32.RegisterWindowMessageW("TaskbarCreated")
        self.hotkey_registered = False
        self.icon_shown = False
        self._error: str | None = None

    def start(self, timeout: float = 5.0) -> None:
        self._thread.start()
        if not self._ready.wait(timeout):
            raise OSError("The tray didn't start in time.")
        if self._error is not None:
            raise OSError(self._error)

    def stop(self, timeout: float = 5.0) -> None:
        """Remove the icon, free the shortcut and end the thread. Safe to call twice."""
        if self._hwnd is not None and self._thread.is_alive():
            user32.PostMessageW(self._hwnd, WM_CLOSE, 0, 0)
            self._thread.join(timeout)

    # --- the tray's thread -----------------------------------------------------------------------

    def _run(self) -> None:
        instance = kernel32.GetModuleHandleW(None)
        try:
            window_class = WNDCLASSW()
            window_class.lpfnWndProc = self._wndproc
            window_class.hInstance = instance
            window_class.lpszClassName = self._class_name
            if not user32.RegisterClassW(ctypes.byref(window_class)):
                raise ctypes.WinError(ctypes.get_last_error())
            # A normal top-level window that is never shown (not a message-only window, which
            # wouldn't hear "TaskbarCreated" when Explorer restarts).
            hwnd = user32.CreateWindowExW(
                0, self._class_name, "DeepSearch", 0, 0, 0, 0, 0, None, None, instance, None
            )
            if not hwnd:
                raise ctypes.WinError(ctypes.get_last_error())
            self._hwnd = hwnd
            if self._hotkey is not None:
                self.hotkey_registered = bool(
                    user32.RegisterHotKey(
                        hwnd, HOTKEY_ID, self._hotkey.modifiers | MOD_NOREPEAT, self._hotkey.key
                    )
                )
            self._icon = _make_icon()
            self.icon_shown = self._notify(NIM_ADD)
        except OSError as exc:
            self._error = f"Can't create the tray: {exc}"
            self._ready.set()
            return
        self._ready.set()
        message = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(message))
            user32.DispatchMessageW(ctypes.byref(message))
        for handle in (self._icon, self._banner_icon):
            if handle:
                user32.DestroyIcon(handle)
        user32.UnregisterClassW(self._class_name, instance)

    def _window_proc(self, hwnd: int, message: int, wparam: int, lparam: int) -> int:
        try:
            if message == WM_HOTKEY and wparam == HOTKEY_ID:
                self._on_hotkey()
                return 0
            if self._open_message and message == self._open_message:
                self._on_open()  # a second start of the app (e.g. its desktop icon)
                return 0
            if self._quit_message and message == self._quit_message:
                self._on_quit_message()  # an update or an uninstall, which the user confirmed
                return 0
            if message == WM_TRAY:
                event = lparam & 0xFFFF
                if event in (WM_LBUTTONUP, NIN_BALLOONUSERCLICK):
                    self._on_open()
                elif event == WM_RBUTTONUP:
                    self._menu(hwnd)
                return 0
            if message == self._taskbar_created and self.icon_shown:
                self._notify(NIM_ADD)  # Explorer restarted and lost the tray icons
                return 0
            if message == WM_CLOSE:
                self._notify(NIM_DELETE)
                if self.hotkey_registered:
                    user32.UnregisterHotKey(hwnd, HOTKEY_ID)
                user32.DestroyWindow(hwnd)
                return 0
            if message == WM_DESTROY:
                user32.PostQuitMessage(0)
                return 0
        except Exception:
            # An exception can't cross back into Windows; log it and keep the tray alive.
            log.exception("Tray message %#x failed", message)
            return 0
        return user32.DefWindowProcW(hwnd, message, wparam, lparam)

    def _menu(self, hwnd: int) -> None:
        menu = user32.CreatePopupMenu()
        shortcut = f"\t{self._hotkey.label}" if self._hotkey and self.hotkey_registered else ""
        user32.AppendMenuW(menu, MF_STRING, MENU_OPEN, f"Open DeepSearch{shortcut}")
        user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        user32.AppendMenuW(menu, MF_STRING, MENU_QUIT, "Quit")
        point = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(point))
        user32.SetForegroundWindow(hwnd)  # else the menu doesn't close when clicking elsewhere
        chosen = user32.TrackPopupMenu(
            menu, TPM_RIGHTBUTTON | TPM_RETURNCMD | TPM_NONOTIFY, point.x, point.y, 0, hwnd, None
        )
        user32.DestroyMenu(menu)
        if chosen == MENU_OPEN:
            self._on_open()
        elif chosen == MENU_QUIT:
            self._on_quit()

    def show_banner(self, title: str, text: str) -> bool:
        """Show a Windows notification from the tray icon, as apps do when they start in the
        background; a click on it opens the window. ``False`` if there is no tray icon or Windows
        refused (e.g. notifications are off, which is the user's choice)."""
        if self._hwnd is None or not self.icon_shown:
            return False
        if self._banner_icon is None:
            self._banner_icon = _make_icon(large=True)
        data = NOTIFYICONDATAW()
        data.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        data.hWnd = self._hwnd
        data.uID = 1
        data.uFlags = NIF_INFO
        data.szInfoTitle = title[:63]
        data.szInfo = text[:255]
        data.dwInfoFlags = NIIF_USER | NIIF_LARGE_ICON | NIIF_NOSOUND
        data.hBalloonIcon = self._banner_icon
        return bool(shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(data)))

    def _notify(self, action: int) -> bool:
        data = NOTIFYICONDATAW()
        data.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        data.hWnd = self._hwnd
        data.uID = 1
        data.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        data.uCallbackMessage = WM_TRAY
        data.hIcon = self._icon
        data.szTip = self._tooltip
        return bool(shell32.Shell_NotifyIconW(action, ctypes.byref(data)))


def _make_icon(*, large: bool = False) -> int | None:
    """The icon at the size Windows uses on this screen for small icons (the tray), or for large
    ones (the banner)."""
    size = user32.GetSystemMetrics(SM_CXICON if large else SM_CXSMICON) or (32 if large else 16)
    return make_icon(size)


def screen_scale() -> float:
    """The display's scaling as this process sees it: 1.25 at 125%, and 1.0 while Windows still
    does the scaling for it (then the screen's size is given in points already)."""
    return (user32.GetDpiForSystem() or 96) / 96


def make_icon(size: int) -> int | None:
    """The icon at ``size`` pixels; the caller frees it with ``DestroyIcon``."""
    bits = icon.icon_resource(size)
    handle = user32.CreateIconFromResourceEx(
        bits, len(bits), True, 0x00030000, size, size, LR_DEFAULTCOLOR
    )
    return handle or None


class InstanceLock:
    """Held while the app runs; Windows frees it when the process ends, even after a crash."""

    def __init__(self, handle: int) -> None:
        self._handle = handle

    def release(self) -> None:
        if self._handle:
            kernel32.CloseHandle(self._handle)
            self._handle = 0


def single_instance(name: str) -> InstanceLock | None:
    """The lock for ``name``, or ``None`` if another process of this user holds it."""
    handle = kernel32.CreateMutexW(None, False, f"Local\\{name}")
    already = ctypes.get_last_error() == ERROR_ALREADY_EXISTS
    if not handle:
        return InstanceLock(0)  # can't tell: don't block the start
    if already:
        kernel32.CloseHandle(handle)
        return None
    return InstanceLock(handle)


class Signal:
    """A named signal other processes of this user can raise and wait for (a Windows "event"). It
    stays raised until lowered, and is gone when no process has it open."""

    def __init__(self, name: str) -> None:
        self._handle = kernel32.CreateEventW(None, True, False, f"Local\\{name}")
        if not self._handle:
            raise ctypes.WinError(ctypes.get_last_error())

    def set(self) -> None:
        kernel32.SetEvent(self._handle)

    def reset(self) -> None:
        kernel32.ResetEvent(self._handle)

    def wait(self) -> bool:
        """Until it is raised, however long that takes; ``False`` if waiting failed."""
        return kernel32.WaitForSingleObject(self._handle, INFINITE) == 0

    def close(self) -> None:
        kernel32.CloseHandle(self._handle)


def open_running(message_name: str) -> bool:
    """Ask the running app to open its window: send ``message_name`` to every top-level window,
    where only the app's tray window knows it. This process may give the foreground away, because
    the user just started it (a click on its icon), so the window can come to the front."""
    message = user32.RegisterWindowMessageW(message_name)
    if not message:
        return False
    user32.AllowSetForegroundWindow(ASFW_ANY)
    return bool(user32.PostMessageW(HWND_BROADCAST, message, 0, 0))


def send_to_running(message_name: str) -> bool:
    """Send ``message_name`` to every top-level window; only the app's tray window knows it."""
    message = user32.RegisterWindowMessageW(message_name)
    return bool(message and user32.PostMessageW(HWND_BROADCAST, message, 0, 0))


def set_app_id(app_id: str) -> None:
    """Give this process its own AppUserModelID, before it makes any window. Without one, the
    taskbar groups the windows under the program that runs them (``pythonw.exe``) and shows its
    icon; with one, they get the window's icon, or the name and icon of a shortcut with the same
    ID (``deepsearch desktop-icon`` makes those). Raises ``OSError`` if Windows refuses."""
    result = shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
    if result != 0:
        raise OSError(f"SetCurrentProcessExplicitAppUserModelID failed: {result:#x}")


def app_id() -> str:
    """This process's AppUserModelID, or ``""`` if it has none."""
    pointer = ctypes.c_void_p()
    if shell32.GetCurrentProcessExplicitAppUserModelID(ctypes.byref(pointer)) != 0:
        return ""
    try:
        return ctypes.wstring_at(pointer.value or 0)
    finally:
        ole32.CoTaskMemFree(pointer)


def style_window(hwnd: int, *, taskbar: bool) -> None:
    """``taskbar``: a taskbar button and an Alt+Tab entry, like other apps; else neither (a tool
    window, like other quick-search boxes). And, on Windows 11, rounded corners. Each step is
    cosmetic, so failures are ignored. The taskbar notices a change when the window is next
    shown."""
    style = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
    if taskbar:
        style = (style | WS_EX_APPWINDOW) & ~WS_EX_TOOLWINDOW
    else:
        style = (style | WS_EX_TOOLWINDOW) & ~WS_EX_APPWINDOW
    user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, style)
    round_corners(hwnd)


def round_corners(hwnd: int) -> None:
    """Rounded corners on Windows 11; cosmetic, so a failure is ignored."""
    corner = ctypes.c_int(DWMWCP_ROUND)
    dwmapi.DwmSetWindowAttribute(
        hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, ctypes.byref(corner), ctypes.sizeof(corner)
    )  # fails on Windows 10, which has square corners anyway


def bring_to_front(hwnd: int) -> bool:
    """Put the window in front and give it the keyboard. Windows allows this right after the app
    received the shortcut or a tray click."""
    return bool(user32.SetForegroundWindow(hwnd))


def raise_window(hwnd: int) -> None:
    """Put the window above the others, and give it the keyboard if Windows allows."""
    for place in (HWND_TOPMOST, HWND_NOTOPMOST):  # above all, then an ordinary window again
        user32.SetWindowPos(hwnd, place, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_ASYNCWINDOWPOS)
    bring_to_front(hwnd)


def is_visible(hwnd: int) -> bool:
    return bool(user32.IsWindowVisible(hwnd))


def is_minimized(hwnd: int) -> bool:
    return bool(user32.IsIconic(hwnd))


def foreground_window() -> int:
    return user32.GetForegroundWindow() or 0


TASKBAR_CLASSES = frozenset({"Shell_TrayWnd", "Shell_SecondaryTrayWnd"})
"""The window classes of the taskbar, on the main screen and on the others."""


def taskbar_has_focus() -> bool:
    """Whether the taskbar has the keyboard, as it does while one of its buttons is pressed."""
    hwnd = foreground_window()
    if not hwnd:
        return False
    name = ctypes.create_unicode_buffer(64)
    user32.GetClassNameW(hwnd, name, len(name))
    return name.value in TASKBAR_CLASSES


def ask(title: str, text: str) -> bool | None:
    """Ask a Yes / No / Cancel question in a window of its own, in front of the others; waits for
    the answer: ``True`` (Yes), ``False`` (No), or ``None`` (Cancel, or the window closed)."""
    flags = MB_YESNOCANCEL | MB_ICONQUESTION | MB_SETFOREGROUND | MB_TOPMOST
    answer = user32.MessageBoxW(None, text, title, flags)
    if answer == IDYES:
        return True
    if answer == IDNO:
        return False
    return None
