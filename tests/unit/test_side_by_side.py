"""Several pictures read at once (models/side_by_side.py), with stand-in work: what is handed out
when, and what happens to errors and stops."""

import threading
from collections.abc import Callable, Iterator
from functools import partial

import pytest

from deepsearch.models.registry import ModelError
from deepsearch.models.side_by_side import OPEN_PER_WORKER, side_by_side

WAIT = 10


class Picture:
    def __init__(self, batches: int, read: Callable[[int], None] | None = None) -> None:
        self._batches = batches
        self._on_read = read
        self._done: list[int] = []

    @property
    def batches(self) -> int:
        return self._batches

    def read(self, batch: int) -> None:
        if self._on_read is not None:
            self._on_read(batch)
        self._done.append(batch)

    def result(self) -> list[int]:
        return sorted(self._done)


def test_every_picture_comes_back_once_with_all_its_batches() -> None:
    jobs = [(n, partial(Picture, n % 7)) for n in range(60)]

    read = list(side_by_side(jobs, workers=4))

    assert {n: answer for n, answer in read} == {n: list(range(n % 7)) for n in range(60)}
    assert len(read) == 60


def test_nothing_to_read() -> None:
    assert list(side_by_side(iter(()), workers=4)) == []


def test_pictures_overlap() -> None:
    """Each waits for the other: one by one, this would never end."""
    both = threading.Barrier(2)

    def look() -> Picture:
        both.wait(WAIT)
        return Picture(0)

    read = list(side_by_side([("a", look), ("b", look)], workers=2))

    assert sorted(key for key, _ in read) == ["a", "b"]
    assert all(answer == [] for _, answer in read)


def test_a_picture_without_text_does_not_wait_for_a_full_one() -> None:
    empty_is_out = threading.Event()

    def read(_: int) -> None:
        assert empty_is_out.wait(WAIT)

    keys: list[str] = []
    for key, answer in side_by_side(
        [("full", partial(Picture, 1, read)), ("empty", partial(Picture, 0))], workers=2
    ):
        assert not isinstance(answer, Exception)
        keys.append(key)
        empty_is_out.set()

    assert keys == ["empty", "full"]


def test_only_so_many_pictures_are_open() -> None:
    asked = 0
    finished = 0
    most = 0

    def jobs() -> Iterator[tuple[int, Callable[[], Picture]]]:
        nonlocal asked, most
        for n in range(50):
            asked += 1
            most = max(most, asked - finished)
            yield n, partial(Picture, 20)

    for _ in side_by_side(jobs(), workers=2):
        finished += 1

    assert finished == 50
    assert most <= 2 * OPEN_PER_WORKER + 1  # the caller hears of the last one a moment later


def test_jobs_are_asked_for_on_the_callers_thread() -> None:
    threads: set[int] = set()

    def jobs() -> Iterator[tuple[int, Callable[[], Picture]]]:
        for n in range(20):
            threads.add(threading.get_ident())
            yield n, partial(Picture, 1)

    list(side_by_side(jobs(), workers=3))

    assert threads == {threading.get_ident()}


@pytest.mark.parametrize("while_reading", [False, True])
def test_one_bad_picture_does_not_stop_the_others(while_reading: bool) -> None:
    def broken(*_: object) -> Picture:
        raise RuntimeError("a strange picture")

    def bad_batch(batch: int) -> None:
        if batch == 1:
            broken()

    bad = partial(Picture, 30, bad_batch) if while_reading else broken
    jobs = [("bad", bad), *((f"good {n}", partial(Picture, 3)) for n in range(10))]

    read = dict(side_by_side(jobs, workers=3))

    assert isinstance(read.pop("bad"), RuntimeError)
    assert list(read.values()) == [[0, 1, 2]] * 10


def test_a_model_problem_is_raised() -> None:
    def look() -> Picture:
        raise ModelError("no network")

    with pytest.raises(ModelError):
        list(side_by_side([("a", look)], workers=2))


def test_a_stop_ends_the_workers() -> None:
    class Stop(Exception):  # noqa: N818
        pass

    def jobs() -> Iterator[tuple[int, Callable[[], Picture]]]:
        yield from ((n, partial(Picture, 1)) for n in range(6))
        raise Stop

    with pytest.raises(Stop):
        list(side_by_side(jobs(), workers=2))

    assert not [t for t in threading.enumerate() if t.name.startswith("photo-text")]
