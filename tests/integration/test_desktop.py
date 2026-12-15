"""The desktop app's real parts: the service on its background thread (every system), and on
Windows the tray icon, the global shortcut, the single-instance lock, the icon handle, the
message that opens a running app's window, and a real desktop shortcut file. The
window itself (pywebview) gets the Windows smoke test of Phase 4's last task."""

import os
import socket
import subprocess
import sys
import threading
import urllib.request
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI

from deepsearch.desktop.app import AppError, BackgroundServer, port_free
from deepsearch.desktop.hotkey import parse_hotkey

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="Windows API")
TEST_HOTKEY = "ctrl+alt+shift+f11"  # unusual, so the test never takes one the user relies on


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def tiny_app() -> FastAPI:
    app = FastAPI()

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:  # pyright: ignore[reportUnusedFunction]
        return {"status": "ok"}

    return app


# --- the service's background thread ------------------------------------------------------------


def test_the_server_answers_and_closes_on_its_own_thread() -> None:
    port = free_port()
    stopped_on: list[str] = []
    server = BackgroundServer(
        tiny_app(), port, lambda: stopped_on.append(threading.current_thread().name)
    )

    server.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=5) as answer:
            assert answer.status == 200
        assert not port_free(port)
    finally:
        server.stop()

    assert stopped_on == ["deepsearch-service"]  # the service's connection closes where it lives
    assert port_free(port)


def test_a_port_in_use_is_reported_in_plain_words() -> None:
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        port = int(taken.getsockname()[1])
        server = BackgroundServer(tiny_app(), port, lambda: None)

        with pytest.raises(AppError, match=f"Port {port} is in use"):
            server.start()


# --- Windows: tray, shortcut, lock ----------------------------------------------------------------


def new_tray():  # the Tray type exists only on Windows
    assert sys.platform == "win32"  # also tells pyright, on Linux, that this code doesn't run there
    from deepsearch.desktop import winapi

    return winapi.Tray(
        tooltip="DeepSearch test",
        hotkey=parse_hotkey(TEST_HOTKEY),
        on_hotkey=lambda: None,
        on_open=lambda: None,
        on_quit=lambda: None,
    )


@pytest.fixture
def tray() -> Iterator[object]:
    tray = new_tray()
    tray.start()
    yield tray
    tray.stop()


@windows_only
def test_the_tray_registers_the_shortcut_and_frees_it_on_stop() -> None:
    first = new_tray()
    first.start()
    assert first.hotkey_registered
    first.stop()

    again = new_tray()  # freed: a second tray can take the same shortcut
    again.start()
    try:
        assert again.hotkey_registered
    finally:
        again.stop()


@windows_only
def test_a_shortcut_already_taken_is_reported_not_fatal(tray: object) -> None:
    second = new_tray()
    second.start()
    try:
        assert not second.hotkey_registered
    finally:
        second.stop()


@windows_only
def test_only_one_app_runs_at_a_time() -> None:
    assert sys.platform == "win32"
    from deepsearch.desktop import winapi

    name = f"DeepSearch.Test.{id(object())}"
    first = winapi.single_instance(name)
    assert first is not None
    try:
        assert winapi.single_instance(name) is None
    finally:
        first.release()
    again = winapi.single_instance(name)
    assert again is not None
    again.release()


@windows_only
def test_windows_accepts_the_drawn_icon() -> None:
    assert sys.platform == "win32"
    from deepsearch.desktop import winapi

    handle = winapi._make_icon()  # pyright: ignore[reportPrivateUsage]

    assert handle
    winapi.user32.DestroyIcon(handle)


@windows_only
def test_a_second_start_asks_the_running_tray_to_open_the_window() -> None:
    assert sys.platform == "win32"
    from deepsearch.desktop import winapi

    name = f"DeepSearch.Test.Open.{id(object())}"  # not the real app's message
    opened = threading.Event()
    tray = winapi.Tray(
        tooltip="DeepSearch test",
        hotkey=None,
        on_hotkey=lambda: None,
        on_open=opened.set,
        on_quit=lambda: None,
        open_message=name,
    )
    tray.start()
    try:
        assert winapi.open_running(name)
        assert opened.wait(5)
    finally:
        tray.stop()


@windows_only
@pytest.mark.parametrize("name", ["תיקייה", "φάκελος"])
def test_windows_makes_the_shortcut_whatever_the_folder_is_called(
    tmp_path: Path, name: str
) -> None:
    """Hebrew, like the owner's paths, and Greek, outside a Hebrew or English PC's code page."""
    assert sys.platform == "win32"
    from deepsearch.desktop import shelllink, shortcut

    folder = tmp_path / name
    icon_file = folder / "DeepSearch.ico"
    folder.mkdir()
    icon_file.write_bytes(shortcut.ico_file((16, 32)))
    target = shortcut.launch(folder)

    link = shortcut.create_link(folder / "DeepSearch.lnk", target, icon_file)

    info = shelllink.read_link(link)
    # Windows stores the drive letter upper case ("C:"), while some Pythons report their own path
    # with "c:": the same file, since Windows paths ignore case.
    assert os.path.normcase(info.program) == os.path.normcase(target.program)
    assert info == shelllink.LinkInfo(
        info.program, "-m deepsearch app", str(icon_file), 0, shortcut.APP_ID
    )


@windows_only
def test_a_shortcut_without_an_app_id_reads_back_without_one(tmp_path: Path) -> None:
    assert sys.platform == "win32"
    from deepsearch.desktop import shelllink

    link = tmp_path / "plain.lnk"
    shelllink.save_link(
        link,
        program=Path(sys.executable),
        arguments="",
        folder=tmp_path,
        icon=Path(sys.executable),
        description="plain",
    )

    assert shelllink.read_link(link).app_id == ""


@windows_only
def test_the_app_gets_its_own_id_so_the_taskbar_shows_its_icon() -> None:
    """A process-wide setting, so in a process of its own."""
    code = (
        "from deepsearch.desktop import shortcut, winapi; "
        "assert winapi.app_id() == ''; "
        "winapi.set_app_id(shortcut.APP_ID); "
        "print(winapi.app_id())"
    )
    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=60, check=True
    )

    assert done.stdout.strip() == "DeepSearch.App"


@windows_only
def test_windows_says_where_the_desktop_is() -> None:
    from deepsearch.desktop import shortcut

    assert shortcut.special_folder("Desktop").is_dir()


@windows_only
def test_windows_accepts_the_large_banner_icon() -> None:
    assert sys.platform == "win32"
    from deepsearch.desktop import winapi

    handle = winapi._make_icon(large=True)  # pyright: ignore[reportPrivateUsage]

    assert handle
    winapi.user32.DestroyIcon(handle)


@windows_only
def test_no_banner_before_the_tray_icon_exists() -> None:
    # A banner that shows needs a real notification on screen, so the tests check only this
    # side; the banner itself was checked by eye on Windows 11.
    assert not new_tray().show_banner("DeepSearch test", "never shown")
