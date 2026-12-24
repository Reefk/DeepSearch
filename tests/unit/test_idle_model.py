"""The image model's text half is freed when nobody searches (models/idle.py)."""

import time
from collections.abc import Callable

import pytest

from deepsearch.models.idle import FreedWhenIdle
from deepsearch.models.image_model import FakeImageEmbedder

MINUTES = 60.0


class Model(FakeImageEmbedder):
    def __init__(self) -> None:
        super().__init__()
        self.freed = 0

    def release_texts(self) -> None:
        self.freed += 1


class Clock:
    """Time that moves only when told to, with the timers set in it."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.timers: list[tuple[float, Callable[[], None]]] = []

    def __call__(self) -> float:
        return self.now

    def timer(self, seconds: float, ring: Callable[[], None]) -> Clock.Timer:
        return Clock.Timer(self, seconds, ring)

    class Timer:
        daemon = False

        def __init__(self, clock: Clock, seconds: float, ring: Callable[[], None]) -> None:
            self.clock, self.seconds, self.ring = clock, seconds, ring

        def start(self) -> None:
            assert self.daemon, "the app couldn't quit while it waits"
            self.clock.timers.append((self.clock.now + self.seconds, self.ring))

    def go(self, seconds: float) -> None:
        end = self.now + seconds
        while due := [timer for timer in self.timers if timer[0] <= end]:
            first = min(due, key=lambda timer: timer[0])
            self.timers.remove(first)
            self.now = first[0]
            first[1]()
        self.now = end


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def model() -> Model:
    return Model()


@pytest.fixture
def idle(model: Model, clock: Clock) -> FreedWhenIdle:
    return FreedWhenIdle(model, 10 * MINUTES, clock=clock, timer=clock.timer)


def test_it_is_freed_once_after_the_quiet_time(
    idle: FreedWhenIdle, model: Model, clock: Clock
) -> None:
    idle.embed_texts(["dog"])
    clock.go(9.9 * MINUTES)
    assert model.freed == 0
    clock.go(0.2 * MINUTES)
    assert model.freed == 1
    clock.go(120 * MINUTES)
    assert model.freed == 1


def test_each_search_starts_the_wait_again_with_one_timer(
    idle: FreedWhenIdle, model: Model, clock: Clock
) -> None:
    for _ in range(5):
        idle.embed_texts(["dog"])
        clock.go(6 * MINUTES)
        assert len(clock.timers) == 1
    assert model.freed == 0  # 30 minutes, but never 10 quiet ones
    clock.go(4 * MINUTES)
    assert model.freed == 1


def test_a_search_after_it_was_freed_works_and_waits_again(
    idle: FreedWhenIdle, model: Model, clock: Clock
) -> None:
    idle.embed_texts(["dog"])
    clock.go(11 * MINUTES)
    assert idle.embed_texts(["red"]).shape == (1, model.dims)
    clock.go(11 * MINUTES)
    assert model.freed == 2


def test_nothing_waits_before_the_first_search(clock: Clock, idle: FreedWhenIdle) -> None:
    assert (idle.dims, idle.key) == (8, "fake-image-model:8")
    assert clock.timers == []


def test_a_failed_search_still_frees_what_was_loaded(clock: Clock) -> None:
    class Broken(Model):
        def embed_texts(self, texts: object) -> object:  # type: ignore[override]
            raise OSError("no file")

    model = Broken()
    idle = FreedWhenIdle(model, 60, clock=clock, timer=clock.timer)  # type: ignore[arg-type]
    with pytest.raises(OSError, match="no file"):
        idle.embed_texts(["dog"])
    clock.go(61)
    assert model.freed == 1


def test_with_the_real_timer(model: Model) -> None:
    FreedWhenIdle(model, 0.05).embed_texts(["dog"])
    deadline = time.monotonic() + 10
    while not model.freed and time.monotonic() < deadline:
        time.sleep(0.01)
    assert model.freed == 1


def test_the_wait_must_be_positive(model: Model) -> None:
    with pytest.raises(ValueError, match="positive"):
        FreedWhenIdle(model, 0)
