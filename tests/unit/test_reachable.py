"""Which indexed folders can be reached right now (api/reachable.py)."""

import threading
from pathlib import Path

from deepsearch.api.reachable import Reachability, root_of


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def test_a_folder_that_is_there_is_reachable(tmp_path: Path) -> None:
    reach = Reachability()

    assert reach.reachable(tmp_path)
    assert not reach.reachable(tmp_path / "unplugged")


def test_the_answer_is_kept_for_a_few_seconds() -> None:
    asked: list[Path] = []
    clock = Clock()

    def is_folder(folder: Path) -> bool:
        asked.append(folder)
        return True

    reach = Reachability(is_folder, ttl=5, clock=clock)
    folder = Path("E:/photos")

    reach.reachable(folder)
    clock.now = 4.9
    reach.reachable(folder)
    assert len(asked) == 1

    clock.now = 5.1
    reach.reachable(folder)
    assert len(asked) == 2


def test_a_folder_that_does_not_answer_in_time_is_unreachable() -> None:
    """A network share that is gone can take long to say so: search doesn't wait for it."""
    release = threading.Event()
    asked: list[Path] = []

    def hangs(folder: Path) -> bool:
        asked.append(folder)
        release.wait(10)
        return True

    reach = Reachability(hangs, ttl=0, timeout=0.05)
    folder = Path("//server/share")

    assert not reach.reachable(folder)
    assert not reach.reachable(folder)  # still hanging: no second question meanwhile
    assert len(asked) == 1
    release.set()


def test_an_error_counts_as_unreachable() -> None:
    def broken(folder: Path) -> bool:
        raise PermissionError("access denied")

    assert not Reachability(broken).reachable(Path("E:/"))


def test_root_of_finds_the_indexed_folder_without_touching_the_disk() -> None:
    roots = [Path("C:/Users/me/Documents"), Path("E:/photos")]

    assert root_of(Path("E:/photos/2024/beach.jpg"), roots) == Path("E:/photos")
    assert root_of(Path("C:/Users/me/Documents/a.txt"), roots) == Path("C:/Users/me/Documents")
    assert root_of(Path("D:/other/a.txt"), roots) is None
