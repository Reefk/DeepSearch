"""The app's checks of its folders (ADR-023, step 4): one shortly after it starts, for files
added, changed or deleted while it was closed, then one every ``index.check_every_hours`` while it
runs, for anything a watcher could miss.

A check is an ordinary indexing run; with the worker's lazy model it costs about a second and no
model when nothing changed. It never queues a run behind another: a run going on already checks
everything.
"""

import logging
import threading
from collections.abc import Callable

from deepsearch.core.config import IndexSettings

log = logging.getLogger(__name__)

START_DELAY = 10.0
"""Seconds after the app starts before its first check, so the check doesn't slow the start."""


class Checks:
    """Calls ``check`` on a thread of its own: ``first_after`` seconds after :meth:`start` (if
    ``check_on_start``), then every ``check_every_hours``. The settings are read again before each
    wait, so a change counts from the next check."""

    def __init__(
        self,
        check: Callable[[], object],
        settings: Callable[[], IndexSettings],
        *,
        first_after: float = START_DELAY,
    ) -> None:
        self._check = check
        self._settings = settings
        self._first_after = first_after
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="deepsearch-checks", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        index = self._settings()
        wait = self._first_after if index.check_on_start else _period(index)
        while wait is not None and not self._stop.wait(wait):
            try:
                self._check()
            except Exception:  # a check that can't start must not end the checks
                log.exception("A scheduled check couldn't start")
            wait = _period(self._settings())


def _period(index: IndexSettings) -> float | None:
    hours = index.check_every_hours
    return hours * 3600 if hours > 0 else None
