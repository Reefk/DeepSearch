"""Windows smoke test (Phase 4): the real ``deepsearch app`` starts as its own process, its window
shows, its global shortcut is registered and its service answers.

It runs on its own per-user folder, so it neither blocks nor opens a DeepSearch app the developer
may have open (one app per folder), with an unusual shortcut, no start banner, and search by words
(no model to load). Its window shows for a few seconds while the test runs.
"""

import ctypes
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from deepsearch.core import crash_log

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="the desktop app is Windows-only")

TITLE = "DeepSearch"
TEST_HOTKEY = "ctrl+alt+shift+f10"  # unusual, so the test never takes one the user relies on
START_TIMEOUT = 90.0  # pywebview's first start on a fresh machine can take a while


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def visible_windows(title: str) -> set[int]:
    """Handles of the visible top-level windows with this exact title."""
    assert sys.platform == "win32"
    user32 = ctypes.WinDLL("user32")
    user32.GetWindowTextW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]
    user32.IsWindowVisible.argtypes = [ctypes.c_void_p]
    found: set[int] = set()

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def each(hwnd: int | None, _: object) -> bool:
        buffer = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(hwnd, buffer, 256)
        if hwnd and buffer.value == title and user32.IsWindowVisible(hwnd):
            found.add(hwnd)
        return True

    user32.EnumWindows(each, None)
    return found


def shortcut_is_free(hotkey: str) -> bool:
    """Try to take the shortcut in this process; give it back at once if that worked."""
    assert sys.platform == "win32"
    from deepsearch.desktop import winapi
    from deepsearch.desktop.hotkey import parse_hotkey

    parsed = parse_hotkey(hotkey)
    if winapi.user32.RegisterHotKey(None, 7, parsed.modifiers | winapi.MOD_NOREPEAT, parsed.key):
        winapi.user32.UnregisterHotKey(None, 7)
        return True
    return False


@dataclass
class App:
    process: subprocess.Popen[bytes]
    port: int
    home: Path
    lines: list[str] = field(default_factory=list[str])
    started: threading.Event = field(default_factory=threading.Event)

    def report(self) -> str:
        """What the app printed, whether it still runs, and its crash log: errors after the
        start (say, the tray failing) go only to the log, as from the desktop icon."""
        code = self.process.poll()
        parts = [
            "\n".join(self.lines) or "no output",
            "the app is still running" if code is None else f"the app ended with code {code}",
        ]
        log = self.home / crash_log.CRASH_LOG_NAME
        if log.exists():
            parts.append(f"{log.name}:\n{log.read_text(encoding='utf-8')}")
        return "\n".join(parts)


@pytest.fixture
def app(tmp_path: Path) -> Iterator[App]:
    port = free_port()
    home = tmp_path / "home"
    env = {
        **{k: v for k, v in os.environ.items() if not k.startswith("DEEPSEARCH_")},
        "DEEPSEARCH_HOME": str(home),
        "DEEPSEARCH_SEARCH__MODE": "lexical",
        "DEEPSEARCH_DESKTOP__HOTKEY": TEST_HOTKEY,
        "DEEPSEARCH_DESKTOP__START_BANNER": "false",
        "DEEPSEARCH_SERVICE__PORT": str(port),
        "PYTHONUNBUFFERED": "1",  # each line as it is printed, not when the app ends
        "PYTHONUTF8": "1",
    }
    process = subprocess.Popen(
        [sys.executable, "-m", "deepsearch", "app"],
        cwd=tmp_path,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    app = App(process, port, home)

    def read() -> None:
        assert process.stdout is not None
        for raw in process.stdout:
            line = raw.decode("utf-8", errors="replace").rstrip()
            app.lines.append(line)
            if "DeepSearch is running" in line:
                app.started.set()

    threading.Thread(target=read, daemon=True).start()
    try:
        yield app
    finally:
        # The whole tree: the environment's python.exe starts the real interpreter as a child.
        subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True, check=False
        )
        process.wait(30)


def test_the_desktop_app_starts_with_its_window_shortcut_and_service(app: App) -> None:
    before = visible_windows(TITLE)

    assert app.started.wait(START_TIMEOUT), app.report()

    assert not shortcut_is_free(TEST_HOTKEY), "the app didn't register its shortcut"
    deadline = time.monotonic() + 15
    while not visible_windows(TITLE) - before and time.monotonic() < deadline:
        time.sleep(0.2)
    assert visible_windows(TITLE) - before, f"the window didn't show\n{app.report()}"
    with urllib.request.urlopen(f"http://127.0.0.1:{app.port}/healthz", timeout=5) as answer:
        assert answer.status == 200
    assert app.process.poll() is None, app.report()  # still running
