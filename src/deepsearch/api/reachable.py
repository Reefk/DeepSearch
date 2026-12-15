"""Which indexed folders can be reached right now (owner, 2026-12-06; ADR-023 step 4).

A USB drive that is unplugged, or a network folder that is offline, keeps its files in the index:
nothing is deleted while it is away (the check scan leaves a missing folder alone). Search still
lists those files, greyed out, and Settings marks the folder. Whether a folder can be reached is
asked at the moment it matters (owner's choice, 2026-12-15): always right, no database change.

The answer is kept for a few seconds, and a folder that doesn't answer within :data:`TIMEOUT`
counts as unreachable: a network share that is gone can take long to say so, and must not hold
up a search.
"""

import threading
import time
from collections.abc import Callable, Iterable
from pathlib import Path

TTL = 5.0
"""Seconds an answer is kept."""
TIMEOUT = 2.0
"""Seconds a folder has to answer."""


class Reachability:
    def __init__(
        self,
        is_folder: Callable[[Path], bool] = Path.is_dir,
        *,
        ttl: float = TTL,
        timeout: float = TIMEOUT,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._is_folder = is_folder
        self._ttl = ttl
        self._timeout = timeout
        self._clock = clock
        self._lock = threading.Lock()
        self._known: dict[Path, tuple[bool, float]] = {}
        self._probes: dict[Path, threading.Thread] = {}

    def reachable(self, folder: Path) -> bool:
        with self._lock:
            known = self._known.get(folder)
            if known is not None and self._clock() - known[1] < self._ttl:
                return known[0]
            probe = self._probes.get(folder)
            if probe is None or not probe.is_alive():  # one question per folder at a time
                probe = threading.Thread(target=self._ask, args=(folder,), daemon=True)
                self._probes[folder] = probe
                probe.start()
        probe.join(self._timeout)
        with self._lock:
            known = self._known.get(folder)
            if not probe.is_alive() and known is not None:
                return known[0]
            self._known[folder] = (False, self._clock())  # no answer in time
            return False

    def _ask(self, folder: Path) -> None:
        try:
            answer = self._is_folder(folder)
        except OSError:
            answer = False
        with self._lock:
            self._known[folder] = (answer, self._clock())


def root_of(path: Path, roots: Iterable[Path]) -> Path | None:
    """The indexed folder ``path`` is in, if any (no disk access: the paths as stored)."""
    for root in roots:
        if path.is_relative_to(root):
            return root
    return None
