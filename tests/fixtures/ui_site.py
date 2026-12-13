"""Shared by the browser tests (``tests/e2e_ui/``): what the test server records and where it is."""

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Recorded:
    """Files the page asked to open or show in their folder (nothing is really opened)."""

    opened: list[Path] = field(default_factory=list[Path])
    revealed: list[Path] = field(default_factory=list[Path])


@dataclass(frozen=True)
class Site:
    url: str
    """The address the desktop window opens: it logs in with the token."""
    recorded: Recorded
    corpus: Path


def wait_until(condition: Callable[[], bool], timeout: float = 5.0) -> bool:
    """Wait for something the server does after the page asked (it runs on another thread)."""
    end = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > end:
            return False
        time.sleep(0.02)
    return True
