"""The desktop app's pure parts: the shortcut setting, the tray icon's drawing, the window
controller (with a fake window), where the window goes, and the `deepsearch app` command (with
the app itself replaced). The real window, tray and shortcut are in
tests/integration/test_desktop.py (Windows only)."""

import hashlib
import logging
import os
import struct
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from typer.testing import CliRunner

from deepsearch.api import model_setup
from deepsearch.api.service import SearchService
from deepsearch.cli import app as cli_app
from deepsearch.cli.app import app
from deepsearch.core import store_package
from deepsearch.core.config import DesktopSettings, Settings
from deepsearch.desktop import app as desktop
from deepsearch.desktop import icon, instance, shortcut
from deepsearch.desktop.hotkey import (
    MOD_ALT,
    MOD_CONTROL,
    MOD_SHIFT,
    MOD_WIN,
    HotkeyError,
    parse_hotkey,
)
from deepsearch.models.fake import FakeEmbedder

# --- the shortcut setting ---------------------------------------------------------------------


def test_the_default_shortcut() -> None:
    hotkey = parse_hotkey(DesktopSettings().hotkey)

    assert hotkey.modifiers == MOD_CONTROL | MOD_SHIFT
    assert hotkey.key == 0x20  # VK_SPACE
    assert hotkey.label == "Ctrl+Shift+Space"


@pytest.mark.parametrize(
    ("text", "modifiers", "key", "label"),
    [
        ("Ctrl + Alt + K", MOD_CONTROL | MOD_ALT, ord("K"), "Ctrl+Alt+K"),
        ("win+shift+7", MOD_WIN | MOD_SHIFT, ord("7"), "Win+Shift+7"),
        ("control+f12", MOD_CONTROL, 0x7B, "Ctrl+F12"),
        ("alt+f1", MOD_ALT, 0x70, "Alt+F1"),
        ("shift+pagedown", MOD_SHIFT, 0x22, "Shift+PageDown"),
    ],
)
def test_shortcuts_are_read_whatever_the_case_and_spaces(
    text: str, modifiers: int, key: int, label: str
) -> None:
    hotkey = parse_hotkey(text)

    assert (hotkey.modifiers, hotkey.key, hotkey.label) == (modifiers, key, label)


@pytest.mark.parametrize(
    ("text", "says"),
    [
        ("", "isn't a shortcut"),
        ("ctrl++space", "isn't a shortcut"),
        ("space", "needs a modifier"),
        ("ctrl+shift", "ends with a modifier"),
        ("ctrl+ctrl+space", "appears twice"),
        ("hyper+space", "isn't a modifier"),
        ("ctrl+f25", "isn't a key"),
        ("ctrl+é", "isn't a key"),
    ],
)
def test_a_shortcut_that_cant_work_is_refused_with_a_reason(text: str, says: str) -> None:
    with pytest.raises(HotkeyError, match=says):
        parse_hotkey(text)


# --- the tray icon ----------------------------------------------------------------------------


def test_the_icon_is_drawn_at_the_size_asked() -> None:
    pixels = icon.render(24)

    assert len(pixels) == 24
    assert all(len(row) == 24 for row in pixels)


@pytest.mark.parametrize("size", [16, 48])  # the simpler drawing, and the one with text
def test_the_icon_has_round_corners_and_a_page_in_the_ground(size: int) -> None:
    pixels = icon.render(size)
    sky = icon.SMALL_SKY if size <= icon.SMALL else icon.SKY

    assert pixels[0][0][3] == 0  # the corner is transparent
    assert pixels[size // 2][1] == (*sky, 255)  # the left edge, middle
    assert pixels[size // 4][size // 2 - 2][:3] == icon.PAGE
    assert pixels[-2][size // 2][:3] == icon.DEEP_SOIL  # the ground covers the page's end
    has_text = any(pixel[:3] == icon.TEXT for row in pixels for pixel in row)
    assert has_text == (size > icon.SMALL)


def test_the_icon_resource_is_a_32_bit_bitmap_with_a_mask() -> None:
    size = 16
    data = icon.icon_resource(size)

    header_size, width, height, _, bits = struct.unpack_from("<IiiHH", data)
    assert (header_size, width, height, bits) == (40, size, size * 2, 32)
    assert len(data) == 40 + size * size * 4 + 4 * size  # colours + a 1-bit mask, 4-byte rows


def test_a_tiny_icon_is_refused() -> None:
    with pytest.raises(ValueError, match="too small"):
        icon.render(4)


# --- the window controller ------------------------------------------------------------------


class FakeWindow:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def show(self) -> None:
        self.calls.append("show")

    def hide(self) -> None:
        self.calls.append("hide")

    def minimize(self) -> None:
        self.calls.append("minimize")

    def restore(self) -> None:
        self.calls.append("restore")

    def maximize(self) -> None:
        self.calls.append("maximize")

    def toggle_fullscreen(self) -> None:
        self.calls.append("toggle_fullscreen")

    def destroy(self) -> None:
        self.calls.append("destroy")


@pytest.fixture
def window() -> FakeWindow:
    return FakeWindow()


@pytest.fixture
def controller(window: FakeWindow) -> desktop.WindowController:
    controller = desktop.WindowController()
    controller.attach(window)
    return controller


def test_the_shortcut_toggles_the_window(
    controller: desktop.WindowController, window: FakeWindow
) -> None:
    controller.toggle()
    assert controller.visible
    controller.toggle()
    assert not controller.visible

    assert window.calls == ["show", "hide"]


def test_showing_brings_the_window_to_the_front(controller: desktop.WindowController) -> None:
    fronted: list[bool] = []
    controller.bring_to_front = lambda: fronted.append(True)

    controller.show()

    assert fronted == [True]
    assert controller.shown_at is not None


def test_hiding_twice_hides_once(controller: desktop.WindowController, window: FakeWindow) -> None:
    """The minimize button and the click-away both ask to hide; the second ask does nothing."""
    controller.show()
    controller.hide()
    controller.hide()

    assert window.calls == ["show", "hide"]


def test_the_folder_dialog_keeps_the_window_open_while_it_shows(
    controller: desktop.WindowController, window: FakeWindow
) -> None:
    """The dialog takes the focus, which looks like a click elsewhere to the page."""
    controller.show()

    def dialog() -> str:
        controller.hide()  # the page's blur arrives while the dialog is open
        return "C:\\Users\\me\\Documents"

    controller.folder_dialog = dialog

    assert controller.pick_folder() == "C:\\Users\\me\\Documents"
    assert window.calls == ["show"]
    controller.hide()  # once it's closed, hiding works again
    assert window.calls == ["show", "hide"]


def test_closing_the_window_hides_it_and_the_app_keeps_running(
    controller: desktop.WindowController, window: FakeWindow
) -> None:
    controller.show()

    allowed = controller.on_closing()

    assert allowed is False
    assert window.calls == ["show", "hide"]


def test_quit_closes_for_good(controller: desktop.WindowController, window: FakeWindow) -> None:
    controller.quit()

    assert controller.on_closing() is True
    controller.show()
    controller.quit()
    assert window.calls == ["destroy"]


def test_before_the_window_exists_nothing_happens() -> None:
    controller = desktop.WindowController()

    controller.toggle()
    controller.quit()

    assert not controller.visible


# --- the window's handle ------------------------------------------------------------------


class Form:
    """pywebview's form while its constructor runs: no handle yet. Reading ``Handle`` from
    another thread then would make WinForms create it there too (a deadlock in the real app)."""

    def __init__(self) -> None:
        self.built = False

    @property
    def Handle(self) -> Any:  # noqa: N802 - the .NET name
        assert self.built, "Handle read before the form was built"
        return SimpleNamespace(ToInt64=lambda: 4242)


def pywebview_window(form: Form) -> Any:
    return SimpleNamespace(native=form, events=SimpleNamespace(before_show=threading.Event()))


def test_the_handle_is_read_only_once_the_form_is_built() -> None:
    form = Form()
    window = pywebview_window(form)  # ``native`` is set early, as pywebview does
    handles: list[int] = []
    reader = threading.Thread(target=lambda: handles.append(desktop._window_handle(window, 5)))  # pyright: ignore[reportPrivateUsage]
    reader.start()
    time.sleep(0.05)
    assert handles == []  # still waiting, without touching Handle

    form.built = True
    window.events.before_show.set()
    reader.join(5)

    assert handles == [4242]


def test_no_handle_if_the_form_never_comes() -> None:
    window = pywebview_window(Form())

    assert desktop._window_handle(window, 0.01) == 0  # pyright: ignore[reportPrivateUsage]


# --- with a taskbar button (desktop.taskbar) ------------------------------------------------


@pytest.fixture
def on_taskbar(window: FakeWindow) -> desktop.WindowController:
    controller = desktop.WindowController(taskbar=True)
    controller.attach(window)
    controller.wait = 0.01
    return controller


def wait_for(condition: Callable[[], bool]) -> None:
    deadline = time.monotonic() + 5
    while not condition():
        assert time.monotonic() < deadline, "it didn't happen"
        time.sleep(0.005)


def test_on_the_taskbar_hiding_minimizes_and_showing_restores(
    on_taskbar: desktop.WindowController, window: FakeWindow
) -> None:
    on_taskbar.toggle()
    on_taskbar.toggle()
    assert not on_taskbar.visible
    on_taskbar.toggle()

    assert on_taskbar.visible
    assert window.calls == ["show", "minimize", "restore", "show"]


def test_closing_takes_the_window_off_the_taskbar_and_showing_brings_it_back(
    on_taskbar: desktop.WindowController, window: FakeWindow
) -> None:
    on_taskbar.in_tray = lambda: True
    on_taskbar.show()

    on_taskbar.close()
    on_taskbar.hide()  # the page's blur, once the window is gone
    assert not on_taskbar.visible
    on_taskbar.toggle()  # the shortcut

    assert on_taskbar.visible
    assert window.calls == ["show", "hide", "show"]


def test_alt_f4_closes_the_window_and_the_app_keeps_running(
    on_taskbar: desktop.WindowController, window: FakeWindow
) -> None:
    on_taskbar.in_tray = lambda: True
    on_taskbar.show()

    assert on_taskbar.on_closing() is False
    assert window.calls == ["show", "hide"]


def test_without_a_tray_icon_closing_leaves_the_taskbar_button(
    on_taskbar: desktop.WindowController, window: FakeWindow
) -> None:
    on_taskbar.show()
    on_taskbar.close()

    assert window.calls == ["show", "minimize"]


def test_the_folder_dialog_keeps_the_window_from_closing(
    on_taskbar: desktop.WindowController, window: FakeWindow
) -> None:
    on_taskbar.in_tray = lambda: True
    on_taskbar.show()

    def dialog() -> None:
        on_taskbar.close()

    on_taskbar.folder_dialog = dialog
    on_taskbar.pick_folder()

    assert window.calls == ["show"]


def test_a_press_on_the_taskbar_leaves_the_minimizing_to_windows(
    on_taskbar: desktop.WindowController, window: FakeWindow
) -> None:
    """Pressing Unbury's own button takes the focus first; Windows minimizes the window when
    the click ends. Minimizing it first would make that click restore it."""
    on_taskbar.show()
    on_taskbar.taskbar_has_focus = lambda: True
    state = desktop.WindowState(visible=True, minimized=False)
    on_taskbar.read_state = lambda: state

    on_taskbar.hide()  # the page's blur, while the button is pressed
    assert window.calls == ["show"]
    state = desktop.WindowState(visible=False, minimized=True)
    on_taskbar.on_state_changed()  # Windows minimized it
    time.sleep(0.05)  # the wait is over

    assert window.calls == ["show"]
    assert not on_taskbar.visible
    on_taskbar.show()
    assert window.calls == ["show", "restore", "show"]


def test_a_click_on_another_apps_button_still_minimizes(
    on_taskbar: desktop.WindowController, window: FakeWindow
) -> None:
    on_taskbar.show()
    on_taskbar.taskbar_has_focus = lambda: True

    on_taskbar.hide()

    wait_for(lambda: window.calls == ["show", "minimize"])
    assert not on_taskbar.visible


def test_a_press_on_the_taskbar_that_comes_back_to_the_window_leaves_it(
    on_taskbar: desktop.WindowController, window: FakeWindow
) -> None:
    on_taskbar.show()
    on_taskbar.taskbar_has_focus = lambda: True
    on_taskbar.has_focus = lambda: True  # the press ended back on Unbury

    on_taskbar.hide()
    time.sleep(0.05)

    assert window.calls == ["show"]
    assert on_taskbar.visible


def test_restoring_from_the_taskbar_is_noticed_so_the_shortcut_then_hides(
    on_taskbar: desktop.WindowController, window: FakeWindow
) -> None:
    on_taskbar.show()
    on_taskbar.hide()
    on_taskbar.read_state = lambda: desktop.WindowState(visible=True, minimized=False)

    on_taskbar.on_state_changed()  # the user clicked the button
    on_taskbar.toggle()  # the shortcut

    assert window.calls == ["show", "minimize", "minimize"]


class FakeEvent:
    """A pywebview event: handlers are added with ``+=``."""

    def __init__(self) -> None:
        self.handlers: list[Callable[[], object]] = []

    def __iadd__(self, handler: Callable[[], object]) -> FakeEvent:
        self.handlers.append(handler)
        return self


def test_full_screen_back_from_the_taskbar_can_be_minimized_again(
    on_taskbar: desktop.WindowController, window: FakeWindow
) -> None:
    """2026-12-25 (owner): Windows then says "maximized", not "restored". The app missed it, so it
    couldn't be minimized any more and covered the photos opened from it."""
    names = ("closing", "minimized", "restored", "maximized")
    events = SimpleNamespace(**{name: FakeEvent() for name in names})
    desktop.follow(events, on_taskbar)
    on_taskbar.show()
    on_taskbar.toggle_full_screen()
    on_taskbar.hide()
    on_taskbar.read_state = lambda: desktop.WindowState(visible=True, minimized=False)

    for handler in events.maximized.handlers:
        handler()
    on_taskbar.hide()

    assert window.calls == ["show", "toggle_fullscreen", "minimize", "minimize"]
    assert on_taskbar.full_screen


def test_the_switch_gives_a_visible_window_its_button_and_keeps_it_in_front(
    controller: desktop.WindowController, window: FakeWindow
) -> None:
    styles: list[bool] = []
    controller.restyle = styles.append
    fronted: list[bool] = []
    controller.bring_to_front = lambda: fronted.append(True)
    controller.show()

    controller.set_taskbar(True)

    assert styles == [True]
    assert window.calls == ["show", "hide", "show"]  # hidden and shown: the taskbar notices
    assert controller.visible and controller.taskbar
    assert fronted == [True, True]
    controller.hide()
    assert window.calls[-1] == "minimize"


def test_the_switch_on_a_minimized_window_takes_its_button_away(
    on_taskbar: desktop.WindowController, window: FakeWindow
) -> None:
    styles: list[bool] = []
    on_taskbar.restyle = styles.append
    on_taskbar.show()
    on_taskbar.hide()

    on_taskbar.set_taskbar(False)

    assert styles == [False]
    assert window.calls == ["show", "minimize", "restore", "hide"]
    assert not on_taskbar.visible
    on_taskbar.show()
    assert window.calls[-1] == "show"


def test_the_switch_on_a_hidden_window_leaves_just_its_button(
    controller: desktop.WindowController, window: FakeWindow
) -> None:
    controller.set_taskbar(True)

    assert window.calls == ["hide", "show", "minimize"]
    assert not controller.visible
    controller.set_taskbar(True)  # the same again changes nothing
    assert window.calls == ["hide", "show", "minimize"]


def test_starting_hidden_with_the_taskbar_leaves_just_its_button(
    on_taskbar: desktop.WindowController, window: FakeWindow
) -> None:
    on_taskbar.show_minimized()

    assert window.calls == ["show", "minimize"]
    assert not on_taskbar.visible


# --- where the window goes ------------------------------------------------------------------


def test_the_window_is_centred_across_and_a_little_above_the_middle() -> None:
    assert desktop.place_window((0, 0, 1920, 1080), 880, 560) == (520, 208)


def test_the_window_stays_on_its_screen() -> None:
    assert desktop.place_window((1920, 0, 1280, 720), 880, 560) == (2120, 64)
    assert desktop.place_window((0, 0, 800, 500), 880, 560) == (0, 0)


def screen(width: int, height: int) -> list[SimpleNamespace]:
    return [SimpleNamespace(x=0, y=0, width=width, height=height)]


def test_the_window_has_the_size_asked_for_on_a_large_screen() -> None:
    assert desktop._place(screen(1920, 1080), 1100, 700) == (410, 152, 1100, 700)


def test_a_scaled_screen_is_measured_in_points() -> None:
    """At 125%, 1920 x 1200 pixels are 1536 x 960 points: pywebview multiplies them back."""
    assert desktop._place(screen(1920, 1200), 1100, 700, scale=1.25) == (218, 104, 1100, 700)


def test_the_window_is_smaller_on_a_small_screen() -> None:
    """A 1366 x 768 laptop at 125%."""
    x, y, width, height = desktop._place(screen(1366, 768), 1100, 700, scale=1.25)

    assert (width, height) == (983, 552)
    assert x is not None and x + width <= 1093
    assert y is not None and y + height <= 614


def test_without_a_known_screen_pywebview_places_the_window() -> None:
    assert desktop._place([], 1100, 700) == (None, None, 1100, 700)


# --- the `deepsearch app` command -----------------------------------------------------------

runner = CliRunner()


@pytest.fixture
def indexed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An empty folder with a database file, so the command gets as far as starting the app."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DEEPSEARCH_HOME", str(tmp_path / "data"))
    monkeypatch.delenv("DEEPSEARCH_CONFIG", raising=False)
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "deepsearch.db").write_bytes(b"")
    monkeypatch.setattr(cli_app, "_load_embedder", lambda settings: FakeEmbedder(8))
    monkeypatch.setattr(desktop, "open_running", lambda: False)  # never the user's real app
    # The model is there, whatever this machine's cache holds (a first run has tests below).
    monkeypatch.setattr(model_setup, "needs_download", lambda settings: False)
    # Never the user's real Desktop and Start menu (the portable start's shortcuts).
    monkeypatch.setattr(shortcut, "first_start", lambda app_folder: [])
    return tmp_path


def test_app_refuses_a_bad_shortcut_setting(indexed: Path) -> None:
    (indexed / "config.yaml").write_text("desktop:\n  hotkey: space\n", encoding="utf-8")

    result = runner.invoke(app, ["app"])

    assert result.exit_code == 1
    assert "desktop.hotkey" in result.output
    assert "needs a modifier" in result.output


def test_app_says_how_to_search_once_it_runs(
    indexed: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fake_run(settings: Settings, embedder: object, **kwargs: object) -> None:
        assert kwargs["start_hidden"] is True
        started = kwargs["on_started"]
        assert callable(started)
        started(desktop.Started(hotkey_registered=True, icon_shown=True))

    monkeypatch.setattr(desktop, "run", fake_run)

    result = runner.invoke(app, ["app", "--hidden"])

    assert result.exit_code == 0, result.output
    assert "Press Ctrl+Shift+Space to search" in result.output


def test_app_says_when_the_shortcut_is_taken(
    indexed: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fake_run(settings: Settings, embedder: object, **kwargs: object) -> None:
        started = kwargs["on_started"]
        assert callable(started)
        started(desktop.Started(hotkey_registered=False, icon_shown=True))

    monkeypatch.setattr(desktop, "run", fake_run)

    result = runner.invoke(app, ["app"])

    assert "taken by another app" in " ".join(result.output.split())


def test_app_reports_why_it_cant_start(indexed: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run(settings: Settings, embedder: object, **kwargs: object) -> None:
        raise desktop.AppError("Unbury is already running.")

    monkeypatch.setattr(desktop, "run", fake_run)

    result = runner.invoke(app, ["app"])

    assert result.exit_code == 1
    assert "already running" in result.output


def test_a_second_start_opens_the_running_app_without_loading_the_model(
    indexed: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_model(settings: Settings) -> object:
        raise AssertionError("the model must not load when the app already runs")

    def no_run(settings: Settings, embedder: object, **kwargs: object) -> None:
        raise AssertionError("a second app must not start")

    monkeypatch.setattr(desktop, "open_running", lambda: True)
    monkeypatch.setattr(cli_app, "_load_embedder", no_model)
    monkeypatch.setattr(desktop, "run", no_run)

    result = runner.invoke(app, ["app"])

    assert result.exit_code == 0, result.output
    assert "already running" in result.output


def test_a_first_run_starts_without_the_model_and_downloads_it(
    indexed: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    given: dict[str, object] = {}

    def no_model(settings: Settings) -> object:
        raise AssertionError("the model isn't there: the app must not wait for it")

    def fake_run(settings: Settings, embedder: object, **kwargs: object) -> None:
        given.update(kwargs, embedder=embedder)

    monkeypatch.setattr(model_setup, "needs_download", lambda settings: True)
    monkeypatch.setattr(cli_app, "_load_embedder", no_model)
    monkeypatch.setattr(desktop, "run", fake_run)

    result = runner.invoke(app, ["app"])

    assert result.exit_code == 0, result.output
    assert given["embedder"] is None
    assert given["model_coming"] is True


def test_with_the_model_there_the_app_loads_it_first(
    indexed: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    given: dict[str, object] = {}

    def fake_run(settings: Settings, embedder: object, **kwargs: object) -> None:
        given.update(kwargs, embedder=embedder)

    monkeypatch.setattr(desktop, "run", fake_run)

    runner.invoke(app, ["app"])

    assert isinstance(given["embedder"], FakeEmbedder)
    assert given["model_coming"] is False


def test_the_library_downloads_the_model_only_when_the_service_waits_for_it(
    indexed: Path,
) -> None:
    settings = Settings()
    waiting = cli_app._library(SearchService(settings, None, model_coming=True))  # pyright: ignore[reportPrivateUsage]
    ready = cli_app._library(SearchService(settings, FakeEmbedder(8)))  # pyright: ignore[reportPrivateUsage]

    assert waiting.progress().state == "model"  # not started: nothing runs in this test
    assert ready.progress().state == "idle"


# --- the desktop icon ---------------------------------------------------------------------------


def test_the_ico_file_lists_each_size_and_points_at_its_image() -> None:
    sizes = (16, 32, 256)
    data = shortcut.ico_file(sizes)

    reserved, kind, count = struct.unpack_from("<HHH", data, 0)
    assert (reserved, kind, count) == (0, 1, 3)
    end = 0
    for number, size in enumerate(sizes):
        width, height, _, _, planes, bits, length, offset = struct.unpack_from(
            "<BBBBHHII", data, 6 + 16 * number
        )
        assert width == height == (0 if size == 256 else size)  # one byte: 0 means 256
        assert (planes, bits) == (1, 32)
        assert data[offset : offset + length] == icon.icon_resource(size)
        end = offset + length
    assert end == len(data)  # the last image ends the file


def test_the_shortcut_runs_the_windowless_python_of_this_environment(tmp_path: Path) -> None:
    scripts = tmp_path / "Scripts"
    scripts.mkdir()
    (scripts / "python.exe").write_bytes(b"")
    (scripts / "pythonw.exe").write_bytes(b"")

    target = shortcut.launch(tmp_path / "home", scripts / "python.exe")

    assert target.program == scripts / "pythonw.exe"
    assert target.arguments == "-m deepsearch app"
    assert target.folder == tmp_path / "home"


def test_without_pythonw_the_shortcut_runs_plain_python(tmp_path: Path) -> None:
    (tmp_path / "python.exe").write_bytes(b"")

    assert shortcut.launch(tmp_path, tmp_path / "python.exe").program == tmp_path / "python.exe"


@pytest.mark.skipif(sys.platform != "win32", reason="the command is Windows-only")
def test_desktop_icon_puts_the_icon_on_the_desktop_and_in_the_start_menu(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEEPSEARCH_HOME", str(tmp_path / "home"))
    made: list[tuple[Path, shortcut.Launch, Path]] = []
    monkeypatch.setattr(shortcut, "special_folder", lambda name: tmp_path / name)
    monkeypatch.setattr(shortcut, "ico_file", lambda: b"icon")  # drawing 256 px takes seconds

    def fake_link(link: Path, target: shortcut.Launch, icon_file: Path) -> Path:
        made.append((link, target, icon_file))
        return link

    monkeypatch.setattr(shortcut, "create_link", fake_link)

    result = runner.invoke(app, ["desktop-icon"])

    assert result.exit_code == 0, result.output
    assert [link for link, _, _ in made] == [
        tmp_path / "Desktop" / "Unbury.lnk",
        tmp_path / "Programs" / "Unbury.lnk",
    ]
    icon_file = tmp_path / "home" / shortcut.ICON_NAME
    assert icon_file.read_bytes() == b"icon"
    assert all(target.arguments == "-m deepsearch app" for _, target, _ in made)
    assert all(used == icon_file for _, _, used in made)
    assert "Double-click" in result.output


@pytest.fixture
def portable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[tuple[Path, Path]]:
    """A portable build's folder (``Unbury.exe`` beside ``pythonw.exe``) and fake shortcuts:
    returns (link, program) for each one made."""
    folder = tmp_path / "הורדות" / "Unbury"
    folder.mkdir(parents=True)
    for name in ("pythonw.exe", "python.exe", "Unbury.exe", "python314._pth"):
        (folder / name).write_bytes(b"")
    made: list[tuple[Path, Path]] = []
    monkeypatch.setattr(shortcut, "special_folder", lambda name: tmp_path / name)
    monkeypatch.setattr(shortcut, "ico_file", lambda: b"icon")

    def fake_link(link: Path, target: shortcut.Launch, icon_file: Path) -> Path:
        made.append((link, target.program))
        return link

    monkeypatch.setattr(shortcut, "create_link", fake_link)
    monkeypatch.setattr(sys, "platform", "win32")  # the fake shortcuts work anywhere
    monkeypatch.setattr(store_package, "family", lambda: None)  # asks Windows
    return made


def test_the_portable_build_makes_its_shortcuts_on_the_first_start(
    tmp_path: Path, portable: list[tuple[Path, Path]]
) -> None:
    folder = tmp_path / "הורדות" / "Unbury"

    made = shortcut.first_start(tmp_path / "home", folder / "pythonw.exe")

    assert made == [
        tmp_path / "Desktop" / "Unbury.lnk",
        tmp_path / "Programs" / "Unbury.lnk",
    ]
    assert {program for _, program in portable} == {folder / "pythonw.exe"}


def test_its_shortcuts_are_made_once_per_folder(
    tmp_path: Path, portable: list[tuple[Path, Path]]
) -> None:
    folder = tmp_path / "הורדות" / "Unbury"
    shortcut.first_start(tmp_path / "home", folder / "pythonw.exe")

    again = shortcut.first_start(tmp_path / "home", folder / "pythonw.exe")  # deleted: stays so
    moved = tmp_path / "elsewhere"
    folder.rename(moved)
    after_move = shortcut.first_start(tmp_path / "home", moved / "pythonw.exe")

    assert again == []
    assert len(after_move) == 2
    assert portable[-1][1] == moved / "pythonw.exe"


def test_a_new_icon_reaches_the_shortcuts_that_are_there(
    tmp_path: Path, portable: list[tuple[Path, Path]]
) -> None:
    """A new version unpacked over the old one: the taskbar shows the new icon only once the
    shortcut names another file."""
    python = tmp_path / "הורדות" / "Unbury" / "pythonw.exe"
    home = tmp_path / "home"
    shortcut.first_start(home, python)
    (home / shortcut.ICON_NAME).rename(home / "Unbury.ico")  # as an older version left it
    (tmp_path / "Programs").mkdir()
    (tmp_path / "Programs" / "Unbury.lnk").write_bytes(b"link")  # the Desktop's was deleted

    made = shortcut.first_start(home, python)

    assert made == [tmp_path / "Programs" / "Unbury.lnk"]
    assert (home / shortcut.ICON_NAME).is_file()
    assert not (home / "Unbury.ico").exists()
    assert shortcut.first_start(home, python) == []


def test_a_new_drawing_has_a_new_file_name() -> None:
    """If this fails, the icon was redrawn: give ``shortcut.ICON_NAME`` a new name, add the old one
    to ``OLD_ICON_NAMES``, and put the new digest here. Else updated PCs keep the old picture."""
    digest = hashlib.sha256(icon.icon_resource(32)).hexdigest()[:16]

    assert (shortcut.ICON_NAME, digest) == ("Unbury-page.ico", "a4bff3dd9331ffed")
    assert shortcut.ICON_NAME not in shortcut.OLD_ICON_NAMES


def test_start_with_windows_is_a_shortcut_in_the_startup_folder(
    tmp_path: Path, portable: list[tuple[Path, Path]], monkeypatch: pytest.MonkeyPatch
) -> None:
    python = tmp_path / "הורדות" / "Unbury" / "pythonw.exe"
    arguments: list[str] = []

    def save(link: Path, target: shortcut.Launch, icon_file: Path) -> Path:
        arguments.append(target.arguments)
        link.parent.mkdir(exist_ok=True)
        link.write_bytes(b"link")
        return link

    monkeypatch.setattr(shortcut, "create_link", save)
    assert not shortcut.starts_with_windows()

    shortcut.set_start_with_windows(tmp_path / "home", True, python)
    assert shortcut.starts_with_windows()
    assert arguments == ["-m deepsearch app --hidden"]  # no window pops up at sign-in

    shortcut.set_start_with_windows(tmp_path / "home", False)
    shortcut.set_start_with_windows(tmp_path / "home", False)  # already off: fine
    assert not shortcut.starts_with_windows()


def test_a_new_version_in_another_folder_takes_over_starting_with_windows(
    tmp_path: Path, portable: list[tuple[Path, Path]]
) -> None:
    folder = tmp_path / "הורדות" / "Unbury"
    startup = tmp_path / "Startup" / "Unbury.lnk"
    shortcut.first_start(tmp_path / "home", folder / "pythonw.exe")
    assert startup not in [link for link, _ in portable]  # never switched on by itself

    startup.parent.mkdir()
    startup.write_bytes(b"the old folder's")
    moved = tmp_path / "new version"
    folder.rename(moved)
    shortcut.first_start(tmp_path / "home", moved / "pythonw.exe")

    assert portable[-1] == (startup, moved / "pythonw.exe")


def test_the_controller_reads_and_switches_starting_with_windows(
    controller: desktop.WindowController,
) -> None:
    assert controller.autostart is None  # not connected to Windows: no switch
    state: list[bool] = [False]
    controller.read_autostart = lambda: state[-1]
    controller.write_autostart = state.append

    controller.set_autostart(True)
    assert controller.autostart is True

    def refuse(on: bool) -> None:
        raise OSError("access denied")

    controller.write_autostart = refuse
    with pytest.raises(desktop.AppError, match="access denied"):
        controller.set_autostart(False)

    def unreadable() -> bool:
        raise shortcut.ShortcutError("no Startup folder")

    controller.read_autostart = unreadable
    assert controller.autostart is None


def test_a_developer_install_makes_no_shortcuts_by_itself(
    tmp_path: Path, portable: list[tuple[Path, Path]]
) -> None:
    (tmp_path / "Scripts").mkdir()
    (tmp_path / "Scripts" / "pythonw.exe").write_bytes(b"")
    # The launcher uv installs: on Windows, the same name as Unbury.exe (case is ignored).
    (tmp_path / "Scripts" / "deepsearch.exe").write_bytes(b"")

    assert shortcut.first_start(tmp_path / "home", tmp_path / "Scripts" / "pythonw.exe") == []
    assert portable == []


def test_a_shortcut_that_cannot_be_made_never_stops_the_start(
    tmp_path: Path, portable: list[tuple[Path, Path]], monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(name: str) -> Path:
        raise shortcut.ShortcutError("no Desktop folder")

    monkeypatch.setattr(shortcut, "special_folder", refuse)
    folder = tmp_path / "הורדות" / "Unbury"

    assert shortcut.first_start(tmp_path / "home", folder / "pythonw.exe") == []
    assert not (tmp_path / "home" / shortcut.MADE_FOR).exists()  # tried again next start


@pytest.mark.skipif(sys.platform == "win32", reason="checks the message on other systems")
def test_desktop_icon_says_it_is_windows_only_elsewhere() -> None:
    result = runner.invoke(app, ["desktop-icon"])

    assert result.exit_code == 1
    assert "Windows only" in result.output


# --- the start banner ---------------------------------------------------------------------------


def test_the_start_banner_says_it_runs_and_how_to_open_it() -> None:
    title, text = desktop.start_banner(parse_hotkey("ctrl+shift+space"), hotkey_registered=True)

    assert title == "Unbury is running"
    assert "Press Ctrl+Shift+Space to search" in text
    assert "tray" in text


def test_the_start_banner_points_to_the_tray_when_the_shortcut_is_taken() -> None:
    _, text = desktop.start_banner(parse_hotkey("ctrl+shift+space"), hotkey_registered=False)

    assert "taken by another app" in text
    assert "tray icon" in text


def test_the_start_banner_is_on_unless_turned_off() -> None:
    assert DesktopSettings().start_banner
    assert not DesktopSettings(start_banner=False).start_banner


def test_app_writes_its_errors_to_the_crash_log(
    indexed: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """From the desktop icon there is no console: an error the app logs lands in crash.log."""

    def fake_run(settings: Settings, embedder: object, **kwargs: object) -> None:
        logging.getLogger("deepsearch.desktop").error("Tray failed for %s", "a private value")

    monkeypatch.setattr(desktop, "run", fake_run)

    runner.invoke(app, ["app"])

    written = (indexed / "data" / "crash.log").read_text(encoding="utf-8")
    assert "Tray failed for %s" in written
    assert "a private value" not in written


# --- one app per per-user folder ------------------------------------------------------------------


def test_one_folder_has_one_lock_and_message_however_it_is_written(tmp_path: Path) -> None:
    folder = tmp_path / "home"
    folder.mkdir()

    same = instance.names(tmp_path / "sub" / ".." / "home")

    assert instance.names(folder) == same
    tag = same.lock.removeprefix("Unbury.App.")
    assert (same.open, same.quit) == (f"Unbury.Open.{tag}", f"Unbury.Quit.{tag}")


@pytest.mark.skipif(sys.platform != "win32", reason="Windows locks and messages")
def test_an_update_can_close_the_running_app(tmp_path: Path) -> None:
    assert sys.platform == "win32"
    from deepsearch.desktop import winapi

    known = instance.names(tmp_path)
    assert instance.close_running(tmp_path)  # nothing runs
    lock = winapi.single_instance(known.lock)
    assert lock is not None
    assert not instance.close_running(tmp_path)  # a version that doesn't know the message

    knows_quit = winapi.single_instance(known.quit)
    assert knows_quit is not None
    tray = winapi.Tray(
        tooltip="test", hotkey=None, on_hotkey=stay, on_open=stay, on_quit=stay,
        quit_message=known.quit, on_quit_message=lock.release,
    )  # fmt: skip
    tray.start()
    try:
        assert instance.close_running(tmp_path, timeout=10)
    finally:
        tray.stop()
        knows_quit.release()


def stay() -> None:
    pytest.fail("only the message to close was sent")


def test_another_folder_has_its_own_lock_and_message(tmp_path: Path) -> None:
    assert instance.names(tmp_path / "a") != instance.names(tmp_path / "b")


# --- full screen (the page's button and F11) ----------------------------------------------------


def test_full_screen_switches_on_and_off(
    controller: desktop.WindowController, window: FakeWindow
) -> None:
    assert not controller.full_screen

    assert controller.toggle_full_screen() is True
    assert controller.full_screen
    assert controller.toggle_full_screen() is False

    assert window.calls == ["toggle_fullscreen", "toggle_fullscreen"]


def test_a_full_screen_window_comes_back_full_screen_after_minimizing(
    on_taskbar: desktop.WindowController, window: FakeWindow
) -> None:
    """pywebview's restore goes back to the normal size; a full screen window is maximized
    instead, which for a frameless window covers the whole screen again."""
    on_taskbar.show()
    on_taskbar.toggle_full_screen()
    on_taskbar.hide()
    on_taskbar.show()

    assert window.calls[-3:] == ["minimize", "maximize", "show"]
    assert "restore" not in window.calls
    assert on_taskbar.full_screen


def test_a_normal_window_is_restored_after_minimizing(
    on_taskbar: desktop.WindowController, window: FakeWindow
) -> None:
    on_taskbar.show()
    on_taskbar.hide()
    on_taskbar.show()

    assert window.calls[-3:] == ["minimize", "restore", "show"]


def test_full_screen_before_the_window_exists_does_nothing() -> None:
    controller = desktop.WindowController()
    assert controller.toggle_full_screen() is False


# --- Quit during indexing (owner, 2026-12-15: ask) ----------------------------------------------


class QuitIndexer:
    def __init__(self, own_run: bool) -> None:
        self.own_run = own_run
        self.detached = False

    def detach(self) -> bool:
        self.detached = True
        return True


def quit_with(own_run: bool, answer: bool | None) -> tuple[bool, QuitIndexer, list[str]]:
    indexer = QuitIndexer(own_run)
    asked: list[str] = []

    def ask(title: str, text: str) -> bool | None:
        asked.append(text)
        return answer

    library: Any = SimpleNamespace(indexer=indexer)
    return desktop.may_quit(library, ask), indexer, asked


def test_quit_without_a_run_asks_nothing() -> None:
    quits, indexer, asked = quit_with(own_run=False, answer=None)

    assert quits
    assert asked == []
    assert not indexer.detached


def test_quit_during_a_run_asks_and_yes_lets_it_finish() -> None:
    quits, indexer, asked = quit_with(own_run=True, answer=True)

    assert quits
    assert asked == [desktop.QUIT_QUESTION]
    assert indexer.detached


def test_quit_during_a_run_and_no_stops_it() -> None:
    """The app's usual end stops the run: the files done so far are saved."""
    quits, indexer, _ = quit_with(own_run=True, answer=False)

    assert quits
    assert not indexer.detached


def test_quit_during_a_run_and_cancel_keeps_the_app() -> None:
    quits, indexer, _ = quit_with(own_run=True, answer=None)

    assert not quits
    assert not indexer.detached


def test_quit_without_the_settings_panel_asks_nothing() -> None:
    assert desktop.may_quit(None, lambda title, text: None)


# --- ending `deepsearch mcp` for an update (ADR-031) ----------------------------------------------


@pytest.mark.skipif(sys.platform != "win32", reason="a Windows signal")
def test_an_update_ends_the_programs_ai_assistants_keep_running(tmp_path: Path) -> None:
    """Also one that an assistant starts again during the update, and none after it."""

    def start(home: Path) -> subprocess.Popen[bytes]:
        process = subprocess.Popen(
            [sys.executable, "-m", "deepsearch", "mcp"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            env={**os.environ, "DEEPSEARCH_HOME": str(home)},
        )
        started.append(process)
        return process

    def answers(process: subprocess.Popen[bytes]) -> bool:
        assert process.stdin is not None
        assert process.stdout is not None
        process.stdin.write(b'{"id": 1, "method": "ping"}\n')
        process.stdin.flush()
        return b"result" in process.stdout.readline()

    started: list[subprocess.Popen[bytes]] = []
    home, other = tmp_path / "home", tmp_path / "other"
    try:
        running, elsewhere = start(home), start(other)
        assert answers(running)
        assert answers(elsewhere)
        with instance.assistants_ended(home):
            assert running.wait(10) == 0
            assert start(home).wait(20) == 0
        assert answers(start(home))
        assert answers(elsewhere)  # another copy's assistants aren't touched
    finally:
        for process in started:
            process.kill()
            process.communicate()
