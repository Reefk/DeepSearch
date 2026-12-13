"""``deepsearch app``: the search page in a window of its own (pywebview, ADR-015), opened by a
global shortcut or the tray icon, with the local service running inside the same process.

How it fits together:

- the **service** (uvicorn + the page) runs in a background thread, with the model loaded once;
- the **window** is made once, hidden, and only shown and hidden after that, which is what makes
  the shortcut fast (a new window would take a second or more);
- the **tray** thread (``winapi.Tray``) owns the tray icon and the shortcut;
- pywebview's GUI loop takes the main thread, as Windows requires.

Every show and hide goes through :class:`WindowController`, so it always knows whether the
window is visible: the shortcut toggles, and the page asks to hide (Esc, a click elsewhere).
"""

import logging
import socket
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

import uvicorn
from fastapi import FastAPI

from deepsearch.api import service_file
from deepsearch.api.app import create_app
from deepsearch.api.security import new_token
from deepsearch.api.service import SearchService
from deepsearch.core.config import Settings
from deepsearch.desktop.hotkey import Hotkey
from deepsearch.models.embedder import Embedder

log = logging.getLogger(__name__)

APP_NAME = "DeepSearch"
BACKGROUND = "#faf9f5"
"""The window's colour before the page has drawn (the page's cream background)."""
MIN_SIZE = (560, 360)
SERVER_START_TIMEOUT = 10.0


class AppError(Exception):
    """The app can't start; the message says why, in plain words."""


class Window(Protocol):
    """The parts of a pywebview window the app uses (a fake one in tests)."""

    def show(self) -> None: ...
    def hide(self) -> None: ...
    def destroy(self) -> None: ...


class WindowController:
    """Shows, hides and closes the one window, from any thread.

    ``bring_to_front`` runs after each show: Windows gives the keyboard to the window only if
    asked, right after the shortcut or a tray click."""

    def __init__(self) -> None:
        self._window: Window | None = None
        self._lock = threading.Lock()
        self._visible = False
        self._quitting = False
        self.bring_to_front: Callable[[], None] = lambda: None
        self.shown_at: float | None = None
        """``time.perf_counter()`` when the window was last shown (for the speed check)."""

    def attach(self, window: Window) -> None:
        self._window = window

    @property
    def visible(self) -> bool:
        return self._visible

    def show(self) -> None:
        with self._lock:
            if self._window is None or self._quitting:
                return
            self._window.show()
            self._visible = True
            self.bring_to_front()
            self.shown_at = time.perf_counter()

    def hide(self) -> None:
        with self._lock:
            if self._window is None or not self._visible or self._quitting:
                return
            self._window.hide()
            self._visible = False

    def toggle(self) -> None:
        if self._visible:
            self.hide()
        else:
            self.show()

    def quit(self) -> None:
        """Close the window for good, which ends the GUI loop and so the app."""
        with self._lock:
            if self._window is None or self._quitting:
                return
            self._quitting = True
            window = self._window
        window.destroy()

    def on_closing(self) -> bool:
        """pywebview asks before closing (Alt+F4): hide instead, unless the app is quitting.
        Returning ``False`` cancels the close."""
        if self._quitting:
            return True
        self.hide()
        return False


class BackgroundServer:
    """The service's HTTP server on a thread of its own. ``on_stop`` runs on that thread after the
    server stops: the service's database connection must be closed by the thread that used it."""

    def __init__(self, app: FastAPI, port: int, on_stop: Callable[[], None]) -> None:
        self.port = port
        self._on_stop = on_stop
        config = uvicorn.Config(
            app,
            host="127.0.0.1",
            port=port,
            access_log=False,  # request lines can hold query text, which is never logged
            log_level="warning",
        )
        self._server = uvicorn.Server(config)
        self._thread = threading.Thread(target=self._run, name="deepsearch-service", daemon=True)

    def start(self, timeout: float = SERVER_START_TIMEOUT) -> None:
        if not port_free(self.port):
            raise AppError(
                f"Port {self.port} is in use, perhaps by `deepsearch serve`. Stop it, or set "
                "service.port in config.yaml."
            )
        self._thread.start()
        deadline = time.monotonic() + timeout
        while not self._server.started:
            if not self._thread.is_alive() or time.monotonic() > deadline:
                raise AppError(f"The service didn't start on port {self.port}.")
            time.sleep(0.01)

    def stop(self, timeout: float = 5.0) -> None:
        self._server.should_exit = True
        if self._thread.is_alive():
            self._thread.join(timeout)

    def _run(self) -> None:
        try:
            self._server.run()
        finally:
            self._on_stop()


def port_free(port: int) -> bool:
    with socket.socket() as sock:
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


@dataclass(frozen=True, slots=True)
class Started:
    """What :func:`run` tells the caller once the app is up."""

    hotkey_registered: bool
    icon_shown: bool


def run(
    settings: Settings,
    embedder: Embedder | None,
    *,
    hotkey: Hotkey,
    start_hidden: bool,
    on_started: Callable[[Started], None],
) -> None:
    """Run the app until Quit (tray menu). Blocks: pywebview's GUI loop takes this thread."""
    if sys.platform != "win32":
        raise AppError(
            "The desktop app runs on Windows for now. On this system, use `deepsearch serve` "
            "and open the link it prints in a browser."
        )
    import webview  # here, not at the top: it loads .NET, which only this command needs

    from deepsearch.desktop import winapi

    lock = winapi.single_instance(f"{APP_NAME}.App")
    if lock is None:
        raise AppError(
            f"DeepSearch is already running. Press {hotkey.label} or click its tray icon."
        )
    port = settings.service.port
    token = new_token()
    service = SearchService(settings, embedder)
    controller = WindowController()
    server = BackgroundServer(
        create_app(service, token=token, port=port, window=controller), port, service.close
    )
    try:
        server.start()
        service_file.write(port, token)
        url = f"http://127.0.0.1:{port}/?token={token}"
        _run_window(webview, winapi, settings, controller, hotkey, url, start_hidden, on_started)
    finally:
        service_file.remove()
        server.stop()
        lock.release()


def _run_window(
    webview: Any,
    winapi: Any,
    settings: Settings,
    controller: WindowController,
    hotkey: Hotkey,
    url: str,
    start_hidden: bool,
    on_started: Callable[[Started], None],
) -> None:
    # Only the bar's own background drags the window; its search box stays a search box.
    webview.settings["DRAG_REGION_DIRECT_TARGET_ONLY"] = True
    width, height = settings.desktop.width, settings.desktop.height
    x, y = _place(webview.screens, width, height)
    window = webview.create_window(
        APP_NAME,
        url,
        width=width,
        height=height,
        x=x,
        y=y,
        min_size=MIN_SIZE,
        hidden=True,
        frameless=True,
        easy_drag=False,
        on_top=True,
        text_select=True,  # else pywebview injects a style, which the page's CSP refuses
        background_color=BACKGROUND,
    )
    controller.attach(window)
    window.events.closing += controller.on_closing
    tray = winapi.Tray(
        tooltip=f"{APP_NAME} ({hotkey.label})",
        hotkey=hotkey,
        on_hotkey=controller.toggle,
        on_open=controller.show,
        on_quit=controller.quit,
    )

    def started() -> None:
        """Runs on pywebview's helper thread once the GUI loop is up."""
        hwnd = _window_handle(window)
        if hwnd:
            winapi.style_window(hwnd)
            controller.bring_to_front = lambda: winapi.bring_to_front(hwnd)
        try:
            tray.start()
        except OSError:
            log.exception("The tray icon and shortcut couldn't start")
            controller.quit()
            return
        on_started(Started(tray.hotkey_registered, tray.icon_shown))
        if not start_hidden or not tray.icon_shown:
            controller.show()  # with no tray icon, a hidden window couldn't be reached

    try:
        webview.start(started, private_mode=True)
    finally:
        tray.stop()


def place_window(screen: tuple[int, int, int, int], width: int, height: int) -> tuple[int, int]:
    """Where the window goes on ``screen`` (x, y, width, height): centred across, and a little
    above the middle, where the eye looks first."""
    sx, sy, sw, sh = screen
    return sx + max((sw - width) // 2, 0), sy + max(int((sh - height) * 0.4), 0)


def _place(screens: Any, width: int, height: int) -> tuple[int | None, int | None]:
    """On the main screen; ``None`` (pywebview's default) if it can't say which that is."""
    try:
        main = screens[0]
        return place_window((main.x, main.y, main.width, main.height), width, height)
    except (IndexError, AttributeError, TypeError):
        return None, None


def _window_handle(window: Any, timeout: float = 10.0) -> int:
    """The native window's handle (``HWND``), once pywebview has made the form."""
    deadline = time.monotonic() + timeout
    while getattr(window, "native", None) is None:
        if time.monotonic() > deadline:
            return 0
        time.sleep(0.01)
    return int(window.native.Handle.ToInt64())
