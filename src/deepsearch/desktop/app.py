"""``deepsearch app``: the search page in a window of its own (pywebview, ADR-015), opened by a
global shortcut or the tray icon, with the local service running inside the same process.

How it fits together:

- the **service** (uvicorn + the page) runs in a background thread, with the model loaded once;
- the **window** is made once, hidden, and only shown and hidden after that, which is what makes
  the shortcut fast (a new window would take a second or more);
- the **tray** thread (``winapi.Tray``) owns the tray icon and the shortcut;
- pywebview's GUI loop takes the main thread, as Windows requires.

Every show and hide goes through :class:`WindowController`, so it always knows whether the
window is visible: the shortcut toggles, and the page asks to hide it (a click elsewhere)
or to close it (Esc), which leaves only the tray icon.
With a taskbar button (``desktop.taskbar``, on by default) "hide" means minimize, so the button
stays while the app runs, as with other apps. The page's buttons minimize the window
and switch it to full screen and back (also F11): it then covers the whole screen, taskbar
included, until switched back, also across hiding and showing.
"""

import logging
import socket
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import uvicorn
from fastapi import FastAPI

from deepsearch.api import service_file
from deepsearch.api.app import create_app
from deepsearch.api.library import Library
from deepsearch.api.security import new_token
from deepsearch.api.service import SearchService
from deepsearch.core import paths, store_package
from deepsearch.core.config import Settings
from deepsearch.core.priority import full_speed
from deepsearch.desktop import instance, splash
from deepsearch.desktop.hotkey import Hotkey
from deepsearch.models.embedder import Embedder
from deepsearch.models.loader import load_image_model, load_translator

log = logging.getLogger(__name__)

APP_NAME = instance.APP_NAME


STOP_TIMEOUT = 60.0
"""Seconds Quit waits for a run in progress to save its last file."""
BACKGROUND = "#ffffff"
"""The window's colour before the page has drawn (the page's background)."""
DARK_BACKGROUND = "#1c1d20"
"""The same in the dark theme (``--bg`` in ``app.css``)."""
MIN_SIZE = (560, 360)
SERVER_START_TIMEOUT = 10.0
PAGE_TIMEOUT = 10.0
"""Seconds the first show waits for the page."""
TASKBAR_CLICK_WAIT = 0.5
"""Seconds a click on the taskbar may take before minimizing (``WindowController.hide``)."""


class AppError(Exception):
    """The app can't start; the message says why, in plain words."""


class Window(Protocol):
    """The parts of a pywebview window the app uses (a fake one in tests)."""

    def show(self) -> None: ...
    def hide(self) -> None: ...
    def minimize(self) -> None: ...
    def restore(self) -> None: ...
    def maximize(self) -> None: ...
    def toggle_fullscreen(self) -> None: ...
    def destroy(self) -> None: ...


@dataclass(frozen=True, slots=True)
class WindowState:
    visible: bool
    """Shown and not minimized."""
    minimized: bool


class WindowController:
    """Shows, hides and closes the one window, from any thread.

    ``bring_to_front`` runs after each show: Windows gives the keyboard to the window only if
    asked, right after the shortcut or a tray click.

    ``taskbar``: the window keeps a taskbar button, so hiding it minimizes it. The user can also
    minimize and restore it from the taskbar; ``on_state_changed`` then reads its real state.
    The ``restyle``, ``read_state``, ``taskbar_has_focus`` and ``has_focus`` hooks are set once
    the real window exists (no-ops in tests unless a test sets them)."""

    def __init__(self, *, taskbar: bool = False) -> None:
        self._window: Window | None = None
        self._lock = threading.Lock()
        self._visible = False
        self._minimized = False
        self._full_screen = False
        self._taskbar = taskbar
        self._quitting = False
        self.bring_to_front: Callable[[], None] = lambda: None
        self.restyle: Callable[[bool], None] = lambda taskbar: None
        """Gives the window a taskbar button (``True``) or takes it away."""
        self.read_state: Callable[[], WindowState] | None = None
        self.taskbar_has_focus: Callable[[], bool] = lambda: False
        self.has_focus: Callable[[], bool] = lambda: False
        self.in_tray: Callable[[], bool] = lambda: False
        """Whether the tray icon is there, to open a closed window again."""
        self.wait = TASKBAR_CLICK_WAIT
        self.folder_dialog: Callable[[], str | None] = lambda: None
        """Shows the system's folder dialog (set once the window exists)."""
        self.read_autostart: Callable[[], bool] | None = None
        self.write_autostart: Callable[[bool], None] = lambda on: None
        """Whether Unbury starts with Windows, and the switch (set by :func:`run`)."""
        self._dialog_open = False
        self.shown_at: float | None = None
        """``time.perf_counter()`` when the window was last shown (for the speed check)."""

    def attach(self, window: Window) -> None:
        self._window = window

    @property
    def visible(self) -> bool:
        return self._visible

    @property
    def taskbar(self) -> bool:
        return self._taskbar

    @property
    def full_screen(self) -> bool:
        return self._full_screen

    def toggle_full_screen(self) -> bool:
        """Cover the whole screen (taskbar included), or go back to the window's size and place.
        Returns whether the window is now full screen."""
        with self._lock:
            if self._window is None or self._quitting:
                return self._full_screen
            self._window.toggle_fullscreen()
            self._full_screen = not self._full_screen
            return self._full_screen

    def _unminimize(self) -> None:
        """Bring a minimized window back as it was. pywebview's ``restore`` always goes back to
        the normal size, which would end full screen; a frameless window maximized covers the
        whole screen, as full screen does."""
        assert self._window is not None
        if self._full_screen:
            self._window.maximize()
        else:
            self._window.restore()
        self._minimized = False

    def show(self) -> None:
        with self._lock:
            if self._window is None or self._quitting:
                return
            if self._minimized:
                self._unminimize()
            self._window.show()
            self._visible = True
            self.bring_to_front()
            self.shown_at = time.perf_counter()

    def hide(self) -> None:
        with self._lock:
            # A dialog takes the focus, which looks like a click elsewhere: stay while it's open.
            if self._window is None or not self._visible or self._quitting or self._dialog_open:
                return
            if not self._taskbar:
                self._window.hide()
                self._visible = False
                return
            if self.taskbar_has_focus():
                # A press on the taskbar took the focus. If it was Unbury's own button,
                # Windows minimizes the window when the click ends; minimizing it first would
                # make that click restore it. So wait, and minimize only if nobody did.
                timer = threading.Timer(self.wait, self._minimize_if_left)
                timer.daemon = True
                timer.start()
                return
            self._minimize()

    def close(self) -> None:
        """Take the window off the screen and the taskbar (Esc, its close button, Alt+F4); the
        app keeps running in the tray. With no tray icon it hides as usual, which on the taskbar
        leaves a button to open it with."""
        if not self.in_tray():
            self.hide()
            return
        with self._lock:
            if self._window is None or not self._visible or self._quitting or self._dialog_open:
                return
            self._window.hide()
            self._visible = False

    def _minimize_if_left(self) -> None:
        with self._lock:
            if self._window is None or not self._visible or self._quitting or self.has_focus():
                return
            self._minimize()

    def _minimize(self) -> None:
        assert self._window is not None
        self._window.minimize()
        self._visible = False
        self._minimized = True

    def show_minimized(self) -> None:
        """Start as a taskbar button only (``deepsearch app --hidden`` with the taskbar on)."""
        with self._lock:
            if self._window is None or self._quitting:
                return
            self._window.show()
            self._minimize()

    def set_taskbar(self, on: bool) -> None:
        """Give the window a taskbar button, or take it away (the Settings switch). Windows
        shows the change once the window is hidden and shown again."""
        with self._lock:
            if self._window is None or self._quitting or on == self._taskbar:
                self._taskbar = on
                return
            self._taskbar = on
            window, was_visible = self._window, self._visible
            if self._minimized:
                self._unminimize()
            window.hide()
            self.restyle(on)
            self._visible = False
            if was_visible:
                window.show()
                self._visible = True
                self.bring_to_front()
            elif on:
                window.show()
                self._minimize()

    @property
    def autostart(self) -> bool | None:
        """Whether Unbury starts with Windows; ``None`` if that can't be told."""
        try:
            return self.read_autostart() if self.read_autostart is not None else None
        except Exception as exc:  # the rest of Settings still opens
            log.warning("Can't read the Startup folder: %s", exc)
            return None

    def set_autostart(self, on: bool) -> None:
        """Raises :class:`AppError` if Windows refuses."""
        try:
            self.write_autostart(on)
        except Exception as exc:
            raise AppError(f"Windows refused the change: {exc}") from exc

    def on_state_changed(self) -> None:
        """The window was minimized or restored, perhaps from the taskbar: read its state.
        pywebview tells on threads of their own, so the order of the news isn't the order of
        the changes; the window itself is."""
        with self._lock:
            if self.read_state is None or self._window is None or self._quitting:
                return
            state = self.read_state()
            self._visible, self._minimized = state.visible, state.minimized

    def pick_folder(self) -> str | None:
        """The folder the user picks in the system's dialog, or ``None`` if cancelled."""
        self._dialog_open = True
        try:
            return self.folder_dialog()
        finally:
            self._dialog_open = False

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
        """pywebview asks before closing (Alt+F4): :meth:`close` it our way instead, unless the
        app is quitting. Returning ``False`` cancels pywebview's close."""
        if self._quitting:
            return True
        self.close()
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
                f"Port {self.port} is in use by another program. Close that program, or restart "
                "the computer, and open Unbury again."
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
    """Whether the service could listen on ``port`` now. Asked the way uvicorn binds: on Linux
    and macOS with ``SO_REUSEADDR``, so a port left waiting by a service that just stopped
    (TIME_WAIT) counts as free, as it is for uvicorn. Not on Windows, where that option would
    let two programs share a port."""
    with socket.socket() as sock:
        if sys.platform != "win32":
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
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


def open_running() -> bool:
    """If the app already runs, ask it to open its window and say ``True``. Checked before the
    model loads, so a second click on the desktop icon opens the window at once."""
    if sys.platform != "win32":
        return False
    from deepsearch.desktop import winapi

    names = instance.names(paths.app_dir())
    lock = winapi.single_instance(names.lock)
    if lock is not None:
        lock.release()  # nobody runs it; ``run`` takes the lock for good
        return False
    winapi.open_running(names.open)
    return True


QUIT_QUESTION = (
    "Indexing is still running.\n\n"
    "Yes: let it finish in the background. It closes by itself when it's done.\n"
    "No: stop it now. The files done so far are saved.\n"
    "Cancel: don't quit."
)


def may_quit(library: Library | None, ask: Callable[[str, str], bool | None]) -> bool:
    """Quit from the tray (owner, 2026-12-15): during a run of the app's, ask whether to let it
    finish in the background (it goes on alone) or stop it. Returns whether to quit."""
    if library is None or not library.indexer.own_run:
        return True
    answer = ask(APP_NAME, QUIT_QUESTION)
    if answer is None:
        return False
    if answer:
        library.indexer.detach()  # if it ended meanwhile, there's nothing to let go on
    return True


def run(
    settings: Settings,
    embedder: Embedder | None,
    *,
    hotkey: Hotkey,
    start_hidden: bool,
    on_started: Callable[[Started], None],
    make_library: Callable[[SearchService], Library] | None = None,
    model_coming: bool = False,
) -> None:
    """Run the app until Quit (tray menu). Blocks: pywebview's GUI loop takes this thread.
    ``make_library``: folder settings and background indexing for the Settings panel.
    ``model_coming``: started without the model, which the library downloads (ADR-025)."""
    if sys.platform != "win32":
        raise AppError("Unbury runs on Windows only.")
    splash.reached(splash.MODEL)
    import webview  # here, not at the top: it loads .NET, which only this command needs

    from deepsearch.desktop import shortcut, winapi

    try:  # before any window: the taskbar then shows Unbury's icon, not Python's
        if not store_package.is_store():  # Windows gives a Store app its ID
            winapi.set_app_id(shortcut.APP_ID)
    except OSError:
        log.warning("Windows refused the app's ID; the taskbar may show Python's icon")
    names = instance.names(paths.app_dir())
    lock = winapi.single_instance(names.lock)
    if lock is None:  # started in the moment since `open_running` looked
        winapi.open_running(names.open)
        raise AppError(f"Unbury is already running. Press {hotkey.label} or click its tray icon.")
    full_speed()  # also with its window closed or behind others
    knows_quit = winapi.single_instance(names.quit)  # tells an update that it can ask
    port = settings.service.port
    token = new_token()
    service = SearchService(
        settings,
        embedder,
        model_coming=model_coming,
        image_model=load_image_model(settings),
        translate=load_translator(settings, background=True),
    )
    service.warm_up()
    library = make_library(service) if make_library is not None else None
    controller = WindowController(taskbar=settings.desktop.taskbar)
    if not store_package.is_store():  # else the switch is in Windows' own settings
        controller.read_autostart = shortcut.starts_with_windows
        controller.write_autostart = lambda on: shortcut.set_start_with_windows(paths.app_dir(), on)

    def stopped() -> None:  # on the server's thread, after the last request
        if library is not None:
            library.quit(STOP_TIMEOUT)  # a run in progress saves what it has done
        service.close()

    server = BackgroundServer(
        create_app(service, token=token, port=port, window=controller, library=library),
        port,
        stopped,
    )
    try:
        server.start()
        service_file.write(port, token)
        if library is not None:
            library.keep_up_to_date()  # a check at the start and daily, and the watcher
        url = f"http://127.0.0.1:{port}/?token={token}"
        _run_window(
            webview,
            winapi,
            settings,
            controller,
            hotkey,
            url,
            start_hidden,
            on_started,
            may_quit=lambda: may_quit(library, winapi.ask),
        )
    finally:
        service_file.remove()
        server.stop()
        if knows_quit is not None:
            knows_quit.release()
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
    may_quit: Callable[[], bool],
) -> None:
    from deepsearch.desktop import winapi

    # Only the bar's own background drags the window; its search box stays a search box.
    webview.settings["DRAG_REGION_DIRECT_TARGET_ONLY"] = True
    width, height = settings.desktop.width, settings.desktop.height
    x, y, width, height = _place(webview.screens, width, height, scale=winapi.screen_scale())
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
        background_color=DARK_BACKGROUND if settings.appearance.theme == "dark" else BACKGROUND,
    )
    controller.attach(window)
    follow(window.events, controller)

    def folder_dialog() -> str | None:
        chosen = window.create_file_dialog(webview.FileDialog.FOLDER)
        return str(chosen[0]) if chosen else None

    controller.folder_dialog = folder_dialog
    tray = winapi.Tray(
        tooltip=f"{APP_NAME} ({hotkey.label})",
        hotkey=hotkey,
        on_hotkey=controller.toggle,
        on_open=controller.show,
        on_quit=lambda: controller.quit() if may_quit() else None,
        open_message=instance.names(paths.app_dir()).open,
        quit_message=instance.names(paths.app_dir()).quit,
        on_quit_message=controller.quit,
    )

    def started() -> None:
        """Runs on pywebview's helper thread once the GUI loop is up."""
        hwnd = _window_handle(window)
        if hwnd:
            winapi.style_window(hwnd, taskbar=controller.taskbar)
            controller.bring_to_front = lambda: winapi.bring_to_front(hwnd)
            controller.restyle = lambda on: winapi.style_window(hwnd, taskbar=on)
            controller.read_state = lambda: _window_state(winapi, hwnd)
            controller.taskbar_has_focus = winapi.taskbar_has_focus
            controller.has_focus = lambda: winapi.foreground_window() == hwnd
            controller.in_tray = lambda: tray.icon_shown
        try:
            tray.start()
        except OSError:
            log.exception("The tray icon and shortcut couldn't start")
            splash.close()
            controller.quit()
            return
        on_started(Started(tray.hotkey_registered, tray.icon_shown))
        if settings.desktop.start_banner:
            tray.show_banner(*start_banner(hotkey, tray.hotkey_registered))
        if not start_hidden or not tray.icon_shown:
            # Shown before its page is there, the window is an empty white box for a moment.
            if not window.events.loaded.wait(PAGE_TIMEOUT):
                log.warning("The page is slow to load; showing the window anyway")
            splash.finish()
            controller.show()  # with no tray icon, a hidden window couldn't be reached
        elif controller.taskbar:
            controller.show_minimized()
        splash.close()  # after the window shows, so there is never nothing on the screen

    try:
        # The icon of the window and of its taskbar button (pywebview's Windows part uses it,
        # though its docs say GTK/Qt only); without it, Python's.
        webview.start(started, private_mode=True, icon=str(_icon_file()))
    finally:
        tray.stop()


def follow(events: Any, controller: WindowController) -> None:
    """Tell ``controller`` what the user does to the window outside the page. A full screen window
    that comes back from the taskbar is "maximized", not "restored": without that event the app
    took it for still minimized, and then never hid it again."""
    events.closing += controller.on_closing
    events.minimized += controller.on_state_changed
    events.restored += controller.on_state_changed
    events.maximized += controller.on_state_changed


def _window_state(winapi: Any, hwnd: int) -> WindowState:
    minimized = winapi.is_minimized(hwnd)
    return WindowState(visible=winapi.is_visible(hwnd) and not minimized, minimized=minimized)


def _icon_file() -> Path:
    """Unbury's .ico in the per-user folder (``deepsearch desktop-icon`` writes the same)."""
    from deepsearch.desktop import shortcut

    path = paths.app_dir() / shortcut.ICON_NAME
    if not path.exists():
        path = shortcut.write_icon(paths.app_dir())
    return path


def start_banner(hotkey: Hotkey, hotkey_registered: bool) -> tuple[str, str]:
    """The title and text of the notification that says the app has started."""
    if hotkey_registered:
        how = f"Press {hotkey.label} to search from anywhere."
    else:
        how = f"{hotkey.label} is taken by another app: open Unbury from its tray icon."
    return f"{APP_NAME} is running", f"{how} It keeps running in the tray; quit it from there."


def place_window(screen: tuple[int, int, int, int], width: int, height: int) -> tuple[int, int]:
    """Where the window goes on ``screen`` (x, y, width, height): centred across, and a little
    above the middle, where the eye looks first."""
    sx, sy, sw, sh = screen
    return sx + max((sw - width) // 2, 0), sy + max(int((sh - height) * 0.4), 0)


SCREEN_SHARE = 0.9
"""The window takes at most this much of the screen's width and height."""


def _place(
    screens: Any, width: int, height: int, scale: float = 1.0
) -> tuple[int | None, int | None, int, int]:
    """Position and size on the main screen, smaller than asked if it wouldn't fit there. The
    position is ``None`` (pywebview's default) if it can't say which screen that is.

    ``scale``: pywebview gives the screen in pixels, but takes the window in points and multiplies
    them by the display's scaling (1.25 at 125%), so the screen is turned into points first."""
    try:
        main = screens[0]
        screen = (
            round(main.x / scale),
            round(main.y / scale),
            round(main.width / scale),
            round(main.height / scale),
        )
    except IndexError, AttributeError, TypeError:
        return None, None, width, height
    width = max(min(width, int(screen[2] * SCREEN_SHARE)), MIN_SIZE[0])
    height = max(min(height, int(screen[3] * SCREEN_SHARE)), MIN_SIZE[1])
    return *place_window(screen, width, height), width, height


def _window_handle(window: Any, timeout: float = 10.0) -> int:
    """The native window's handle (``HWND``), once pywebview has made the form.

    It waits for ``before_show``, which pywebview sets after the form is built. Not for
    ``window.native``: pywebview sets that early in the form's constructor, before the form has
    made its handle, and reading ``Handle`` then makes WinForms create it on this thread while
    the GUI thread creates it too, a deadlock (1 start in ~35; caught on CI, 2026-12-13)."""
    if not window.events.before_show.wait(timeout):
        return 0
    return int(window.native.Handle.ToInt64())
