"""The "DeepSearch is starting" window (Windows): when it shows, and that it goes away."""

import sys

import pytest

from deepsearch.desktop import splash


@pytest.mark.parametrize(
    ("arguments", "platform", "shown"),
    [
        (["app"], "win32", True),
        (["app", "--hidden"], "win32", False),  # stays in the tray: nothing should pop up
        (["app", "--help"], "win32", False),
        (["search", "app"], "win32", False),
        ([], "win32", False),
        (["app"], "linux", False),
    ],
)
def test_it_shows_only_when_the_app_window_will_open(
    arguments: list[str], platform: str, shown: bool
) -> None:
    assert splash.wanted(arguments, platform) is shown


def test_the_bar_follows_the_steps_and_fills_only_at_the_end() -> None:
    now = 0.0
    progress = splash.Progress(clock=lambda: now)
    assert progress.share() == 0

    seen = [0.0]
    for mark in (splash.PROGRAM, splash.MODEL, splash.READY):
        for _ in range(100):  # a step much slower than usual: it creeps, but never passes the end
            now += 1
            seen.append(progress.share())
            assert seen[-1] < mark
        progress.reached(mark)
        seen.append(progress.share())
        assert seen[-1] == pytest.approx(mark)

    assert seen == sorted(seen)
    progress.reached(splash.PROGRAM)  # news out of order
    assert progress.share() == 1.0


def test_steps_without_a_window_are_fine() -> None:
    splash.reached(splash.MODEL)
    splash.finish()


def test_closing_without_a_window_is_fine() -> None:
    splash.close()
    splash.close()


def test_a_problem_with_it_never_stops_the_start(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(self: splash.Splash, timeout: float = 3.0) -> None:
        raise OSError("no screen")

    monkeypatch.setattr(splash.Splash, "start", broken)
    monkeypatch.setattr(splash, "wanted", lambda arguments: True)

    splash.show_for(["app"])
    splash.close()


@pytest.mark.skipif(sys.platform != "win32", reason="a Windows window")
def test_the_window_opens_and_closes() -> None:
    assert sys.platform == "win32"  # for the type check on other systems
    from deepsearch.desktop import winapi

    window = splash.Splash()
    window.start()
    try:
        assert window.hwnd is not None
        assert winapi.is_visible(window.hwnd)
        assert winapi.foreground_window() != window.hwnd  # it never takes the keyboard
    finally:
        window.stop()

    assert not winapi.is_visible(window.hwnd)
