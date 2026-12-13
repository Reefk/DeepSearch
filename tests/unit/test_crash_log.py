"""The crash log (``core/crash_log.py``): what it writes, and above all what it never writes."""

import logging
import sys
import threading
from collections.abc import Iterator
from pathlib import Path
from types import TracebackType

import pytest

from deepsearch.core import crash_log

SECRET = "lease-for-Elm-Avenue"  # stands for a search or a file name: must never be written
log = logging.getLogger("deepsearch.test")


@pytest.fixture
def passed_on() -> list[str]:
    """What reached the hooks that were there before the crash log's."""
    return []


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, passed_on: list[str]) -> Iterator[Path]:
    """A crash log in ``tmp_path``, with fresh hooks over recorders, all undone after."""
    seen = passed_on

    def main_hook(
        kind: type[BaseException], error: BaseException, tb: TracebackType | None
    ) -> None:
        seen.append(f"main {kind.__name__}")

    def thread_hook(args: threading.ExceptHookArgs) -> None:
        seen.append(f"thread {args.exc_type.__name__}")

    monkeypatch.setattr(sys, "excepthook", main_hook)
    monkeypatch.setattr(threading, "excepthook", thread_hook)
    monkeypatch.setattr(crash_log, "_state", crash_log._State())  # pyright: ignore[reportPrivateUsage]
    crash_log.install(tmp_path)
    yield tmp_path
    crash_log.uninstall()


def text(folder: Path) -> str:
    return (folder / crash_log.CRASH_LOG_NAME).read_text(encoding="utf-8")


def open_the_file(name: str) -> None:
    raise FileNotFoundError(f"No such file: '{name}'")


def test_nothing_is_written_until_something_breaks(folder: Path) -> None:
    log.warning("only a warning")

    assert not (folder / crash_log.CRASH_LOG_NAME).exists()
    assert crash_log.last_entry(folder) is None


def test_a_logged_error_keeps_its_template_and_place_but_no_values(folder: Path) -> None:
    try:
        open_the_file(SECRET)
    except FileNotFoundError:
        log.exception("Couldn't open %s", SECRET)

    written = text(folder)
    assert "ERROR deepsearch.test: Couldn't open %s" in written
    assert "builtins.FileNotFoundError" in written
    assert "unit/test_crash_log.py" in written and "in open_the_file" in written
    assert SECRET not in written  # neither the value nor the error's message
    assert "No such file" not in written
    assert str(Path.home()) not in written  # code paths start at their package
    assert crash_log.last_entry(folder) is not None


def test_the_errors_that_led_to_it_are_listed_first(folder: Path) -> None:
    try:
        try:
            open_the_file(SECRET)
        except FileNotFoundError as exc:
            raise RuntimeError(SECRET) from exc
    except RuntimeError:
        log.exception("Search failed")

    written = text(folder)
    assert written.index("FileNotFoundError") < written.index("which led to:")
    assert written.index("which led to:") < written.index("builtins.RuntimeError")
    assert SECRET not in written


def test_a_crash_is_written_and_still_passed_on(folder: Path, passed_on: list[str]) -> None:
    try:
        open_the_file(SECRET)
    except FileNotFoundError:
        kind, error, tb = sys.exc_info()
        assert kind is not None and error is not None
        sys.excepthook(kind, error, tb)

    written = text(folder)
    assert f"CRITICAL deepsearch.core.crash_log: {crash_log.CRASH}" in written
    assert SECRET not in written
    assert passed_on == ["main FileNotFoundError"]  # the console still shows the full error


def test_a_crash_on_another_thread_is_written(folder: Path, passed_on: list[str]) -> None:
    worker = threading.Thread(target=open_the_file, args=(SECRET,))
    worker.start()
    worker.join()

    written = text(folder)
    assert crash_log.CRASH in written and "FileNotFoundError" in written
    assert SECRET not in written
    assert passed_on == ["thread FileNotFoundError"]


def test_ctrl_c_is_not_a_crash(folder: Path) -> None:
    sys.excepthook(KeyboardInterrupt, KeyboardInterrupt(), None)

    assert not (folder / crash_log.CRASH_LOG_NAME).exists()


def test_the_log_stays_small(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(crash_log, "MAX_BYTES", 2_000)
    monkeypatch.setattr(crash_log, "_state", crash_log._State(hooked=True))  # pyright: ignore[reportPrivateUsage]
    crash_log.install(tmp_path)
    try:
        for _ in range(200):
            log.error("Something failed")
    finally:
        crash_log.uninstall()

    assert (tmp_path / crash_log.CRASH_LOG_NAME).stat().st_size <= 2_000
    assert (tmp_path / f"{crash_log.CRASH_LOG_NAME}.1").exists()  # one older copy, no more
    assert not (tmp_path / f"{crash_log.CRASH_LOG_NAME}.2").exists()


def test_installing_again_moves_the_log(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(crash_log, "_state", crash_log._State(hooked=True))  # pyright: ignore[reportPrivateUsage]
    crash_log.install(tmp_path / "first")
    crash_log.install(tmp_path / "second")
    try:
        log.error("Something failed")
    finally:
        crash_log.uninstall()

    assert not (tmp_path / "first" / crash_log.CRASH_LOG_NAME).exists()
    assert (tmp_path / "second" / crash_log.CRASH_LOG_NAME).exists()


@pytest.mark.parametrize(
    ("filename", "short"),
    [
        (r"C:\Users\me\proj\.venv\Lib\site-packages\uvicorn\server.py", "uvicorn/server.py"),
        (r"C:\Users\me\proj\src\deepsearch\cli\app.py", "deepsearch/cli/app.py"),
        (r"C:\Python312\Lib\threading.py", "threading.py"),
        (r"C:\Users\me\elsewhere\tool.py", "elsewhere/tool.py"),
    ],
)
def test_code_paths_start_at_their_package(filename: str, short: str) -> None:
    assert crash_log.short_path(filename.replace("\\", "/")) == short
