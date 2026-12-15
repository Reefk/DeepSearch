"""The app's scheduled checks of its folders (api/checks.py): when they run."""

import threading
import time
from collections.abc import Callable

import pytest

from deepsearch.api.checks import Checks
from deepsearch.core.config import IndexSettings

DEADLINE = 10.0
SECOND = 1 / 3600  # check_every_hours, in hours


class Counter:
    def __init__(self) -> None:
        self.times: list[float] = []
        self.event = threading.Event()

    def __call__(self) -> None:
        self.times.append(time.monotonic())
        self.event.set()

    def wait_for(self, count: int) -> None:
        deadline = time.monotonic() + DEADLINE
        while len(self.times) < count:
            if time.monotonic() > deadline:
                pytest.fail(f"only {len(self.times)} checks, not {count}")
            time.sleep(0.01)


def checks(counter: Callable[[], object], **settings: object) -> Checks:
    index = IndexSettings.model_validate(settings)
    made = Checks(counter, lambda: index, first_after=0.05)
    made.start()
    return made


def test_a_check_soon_after_the_start_then_every_few_hours() -> None:
    counter = Counter()
    running = checks(counter, check_every_hours=0.2 * SECOND)  # every 0.2 s

    counter.wait_for(3)
    running.stop()

    gaps = [b - a for a, b in zip(counter.times, counter.times[1:], strict=False)]
    assert all(gap >= 0.15 for gap in gaps)


def test_without_the_start_check_the_first_waits_a_whole_period() -> None:
    counter = Counter()
    started = time.monotonic()
    running = checks(counter, check_on_start=False, check_every_hours=0.3 * SECOND)

    counter.wait_for(1)
    running.stop()

    assert counter.times[0] - started >= 0.25


def test_only_at_the_start_when_the_period_is_zero() -> None:
    counter = Counter()
    running = checks(counter, check_every_hours=0)

    counter.wait_for(1)
    time.sleep(0.3)
    running.stop()

    assert len(counter.times) == 1


def test_no_checks_when_both_are_off() -> None:
    counter = Counter()
    running = checks(counter, check_on_start=False, check_every_hours=0)

    time.sleep(0.3)
    running.stop()

    assert counter.times == []


def test_stop_ends_the_wait() -> None:
    counter = Counter()
    running = checks(counter, check_every_hours=1)
    counter.wait_for(1)

    running.stop()
    running._thread.join(DEADLINE)  # pyright: ignore[reportPrivateUsage]

    assert not running._thread.is_alive()  # pyright: ignore[reportPrivateUsage]


def test_a_check_that_fails_does_not_end_the_checks() -> None:
    calls: list[int] = []

    def broken() -> None:
        calls.append(1)
        raise RuntimeError("no")

    running = checks(broken, check_every_hours=0.1 * SECOND)
    deadline = time.monotonic() + DEADLINE
    while len(calls) < 2:
        assert time.monotonic() < deadline
        time.sleep(0.01)
    running.stop()
