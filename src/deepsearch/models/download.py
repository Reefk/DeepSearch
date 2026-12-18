"""Download a model's ONNX files with byte progress (Phase 9, ADR-025).

A new user's first run downloads the model (about 0.6 GB for arctic) inside the app, so they need
to see it move. :func:`download_files` reports the bytes written so far against the total, which
a dry run of the same download measures first (files already in the cache count as done).

**How the bytes are counted.** ``huggingface_hub`` reports a download's progress through a
``tqdm`` class it is given. It keeps two byte bars: one for the bytes received from the network
("Downloading bytes", compressed and deduplicated with Xet, so not comparable to file sizes) and
one for the bytes written to the files. Our class counts both: the written bytes are the progress
shown; a change in either says the download is alive (the app's stall check).

**The app runs it in a process of its own** (``python -m deepsearch.models.download``), so a
download that stalls can be ended and tried again over plain HTTP. The process writes one JSON
object per line, ASCII only, like the indexing worker (:mod:`deepsearch.ingest.worker`):

- ``progress``: ``done`` (bytes written), ``total`` (bytes to download), ``received`` (network
  bytes);
- at the end, ``done`` or ``failed`` (with ``message``).
"""

import argparse
import io
import json
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from deepsearch.models.onnx import repo_files
from deepsearch.models.registry import ModelError, get_model

if TYPE_CHECKING:
    from tqdm.std import tqdm

MODULE = "deepsearch.models.download"
REPORT_EVERY = 0.25
"""Seconds between two progress reports, at most: often enough for a smooth bar."""


@dataclass(frozen=True, slots=True)
class Bytes:
    done: int
    """Bytes written to the model's files so far."""
    total: int
    """Bytes the download writes in all (0: everything is in the cache already)."""
    received: int = 0
    """Bytes received from the network so far (with Xet, fewer than written)."""

    @property
    def shown(self) -> int:
        """The bytes to show as done. Xet writes a file only after much of it has arrived, so
        the written bytes stand still for a while (measured: 22 MB written of 250 MB received);
        the further of the two counts, capped at the total, keeps the bar moving."""
        return min(max(self.done, self.received), self.total)


class Tally:
    """Counts the bytes of a download from any number of threads, and reports at most every
    :data:`REPORT_EVERY` seconds (and always at :meth:`finish`)."""

    def __init__(
        self,
        total: int,
        report: Callable[[Bytes], None],
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._total = total
        self._report = report
        self._clock = clock
        self._lock = threading.Lock()
        self._written = 0
        self._received = 0
        self._last: float | None = None

    @property
    def now(self) -> Bytes:
        with self._lock:
            return Bytes(min(self._written, self._total), self._total, self._received)

    def add(self, *, written: int = 0, received: int = 0) -> None:
        with self._lock:
            self._written += written
            self._received += received
            now = self._clock()
            due = self._last is None or now - self._last >= REPORT_EVERY
            if due:
                self._last = now
        if due:
            self._report(self.now)

    def finish(self) -> None:
        self._report(self.now)

    def bar_class(self) -> "type[tqdm]":  # pyright: ignore[reportMissingTypeArgument]
        """A ``tqdm`` class for ``snapshot_download`` that feeds this tally and prints nothing."""
        from tqdm.std import tqdm  # here: the CLI imports this module, and starts quickly

        tally = self

        class CountingBar(tqdm):  # pyright: ignore[reportMissingTypeArgument]
            def __init__(self, *args: Any, **kwargs: Any) -> None:
                kwargs["file"] = io.StringIO()  # drawn nowhere
                kwargs["mininterval"] = 3600.0
                super().__init__(*args, **kwargs)
                description = str(kwargs.get("desc") or "")
                if description.startswith("Downloading"):
                    self._kind = "received"
                elif kwargs.get("unit") == "B":
                    self._kind = "written"
                else:
                    self._kind = ""  # the count of files

            def update(self, n: float | None = 1) -> bool | None:
                shown = super().update(n)
                step = int(n or 0)
                if step and self._kind == "written":
                    tally.add(written=step)
                elif step and self._kind == "received":
                    tally.add(received=step)
                return shown

        return CountingBar


def download_files(
    name: str, onnx_file: str, report: Callable[[Bytes], None] = lambda now: None
) -> None:
    """Download what the ONNX engine needs of model ``name`` (its pinned version) into the local
    cache, reporting the bytes as they arrive. ``ModelError`` if it fails."""
    from huggingface_hub import snapshot_download

    spec = get_model(name)
    patterns = repo_files(onnx_file)
    try:
        silent: Any = Tally(0, lambda now: None).bar_class()  # the dry run's own bar
        planned: Any = snapshot_download(
            spec.name,
            revision=spec.revision,
            allow_patterns=patterns,
            dry_run=True,
            tqdm_class=silent,
        )
        total = sum(int(item.file_size or 0) for item in planned if item.will_download)
        tally = Tally(total, report)
        tally.finish()  # the total, before the first byte
        if total:
            bar: Any = tally.bar_class()  # typed for tqdm's async class; any tqdm class works
            snapshot_download(
                spec.name, revision=spec.revision, allow_patterns=patterns, tqdm_class=bar
            )
        tally.add(written=total)  # counted in full once done (the cap keeps it at the total)
        tally.finish()
    except ModelError:
        raise
    except Exception as exc:  # network, missing repository or version: all end the same way
        raise ModelError(f"Could not download {spec.name}: {exc}") from exc


# --- the app's download process --------------------------------------------------------------


def command(python: str, name: str, onnx_file: str) -> list[str]:
    """How the app starts the download process."""
    return [python, "-m", MODULE, "--model", name, "--onnx-file", onnx_file]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog=MODULE, description="Download a model's ONNX files.")
    parser.add_argument("--model", required=True)
    parser.add_argument("--onnx-file", required=True)
    args = parser.parse_args(argv)

    def report(now: Bytes) -> None:
        _send({"type": "progress", "done": now.done, "total": now.total, "received": now.received})

    try:
        download_files(args.model, args.onnx_file, report)
    except ModelError as exc:
        _send({"type": "failed", "message": str(exc)})
        return 1
    _send({"type": "done"})
    return 0


def _send(message: dict[str, object]) -> None:
    sys.stdout.write(json.dumps(message, ensure_ascii=True) + "\n")
    sys.stdout.flush()


if __name__ == "__main__":
    sys.exit(main())
