"""One indexing run in a process of its own, which can die at a chosen moment (kill tests, Phase 6).

``python crash_child.py '<json>'`` indexes one folder with the fake model, as the worker does, and
can stop dead with ``os._exit`` (no clean-up, no ``finally``: like a power cut or Task Manager)
at one of these moments, ``die_at``:

* ``keyword``: after ``after`` files of the keyword pass;
* ``embedding``: after ``after`` files were embedded, before a save;
* ``mid_append``: halfway through writing a save's changes (store/delta.py);
* ``after_append``: once the changes are on the disk, before their files are marked ``indexed``;
* ``mid_merge``: the whole index written to its temporary file, not yet put in place;
* ``after_merge``: the whole index in place, its changes file not yet deleted.

``poison``: the name of a file that kills any run that reads it, as a crash inside a library would.

Without ``die_at`` it runs to the end; the random-kill test kills it from outside instead.
``model`` names the fake model (another name: another model of the same vector size, to kill a run
that embeds every file again after a model change).
``slow_ms`` makes each embedding batch take that long, so a run lasts long enough to be killed
in the middle.

The end of this module is the tests' side: the shared settings, a test folder's files, and
``child`` to start a run.
"""

import json
import os
import random
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from deepsearch.core.config import ChunkingSettings, Settings, StorageSettings, VectorIndexSettings
from deepsearch.ingest import pipeline
from deepsearch.ingest.extract import Segment
from deepsearch.ingest.pipeline import index_folders
from deepsearch.models.embedder import Passage, Vectors
from deepsearch.models.fake import DEFAULT_NAME, FakeEmbedder
from deepsearch.store import delta, vectors
from deepsearch.store.db import connect

DIMS = 64
DEADLINE = 120
DIED = 70
"""The exit code of a run that died at its moment (any other: something else went wrong)."""


def settings_for(data: Path, merge_percent: float = 1000, save_every: float = 10) -> Settings:
    """The settings of a test index in ``data``. The test index is tiny, so a merge would come at
    almost every save with the default 5%; ``merge_percent`` says when one is wanted.
    ``save_every`` (minutes): a small value saves during the run, not only at its end."""
    return Settings(
        storage=StorageSettings(db_path=data / "index.db", vectors_path=data / "vectors.index"),
        chunking=ChunkingSettings(max_tokens=64, overlap_tokens=8),
        vector_index=VectorIndexSettings(
            delta_merge_percent=merge_percent, save_every_minutes=save_every
        ),
    )


class SlowEmbedder(FakeEmbedder):
    """The fake model, taking ``seconds`` per batch of passages."""

    def __init__(self, seconds: float, name: str = DEFAULT_NAME) -> None:
        super().__init__(DIMS, name=name)
        self._seconds = seconds

    def embed_documents(self, passages: Sequence[Passage]) -> Vectors:
        time.sleep(self._seconds)
        return super().embed_documents(passages)


def die() -> None:
    sys.stdout.flush()
    os._exit(DIED)


def counting(after: int) -> Callable[..., None]:
    """A callback that dies on its ``after``-th call."""
    calls = 0

    def callback(*_: Any) -> None:
        nonlocal calls
        calls += 1
        if calls >= after:
            die()

    return callback


def arm(die_at: str | None) -> None:
    """Replace the function at ``die_at``'s moment with one that dies there."""
    if die_at == "mid_append":
        real_append = delta.append

        def half_append(path: Path, *args: Any, **kwargs: Any) -> int:
            before = path.stat().st_size if path.exists() else 0
            written = real_append(path, *args, **kwargs)
            with path.open("r+b") as file:  # only the first half reached the disk
                file.truncate(before + written // 2)
            die()
            return written

        delta.append = half_append
    elif die_at == "after_append":
        real = delta.append

        def append_then_die(*args: Any, **kwargs: Any) -> int:
            real(*args, **kwargs)
            die()
            return 0

        delta.append = append_then_die
    elif die_at == "mid_merge":

        def never_replaced(temporary: Path, path: Path) -> None:
            die()

        vectors._replace = never_replaced  # pyright: ignore[reportPrivateUsage]
    elif die_at == "after_merge":

        def discard_never(path: Path) -> None:
            die()

        delta.discard = discard_never


def poison(name: str) -> None:
    real = pipeline.extract  # pyright: ignore[reportPrivateImportUsage]

    def extract(path: Path, *, table_rows: int) -> list[Segment]:
        if path.name == name:
            die()
        return real(path, table_rows=table_rows)

    pipeline.extract = extract  # pyright: ignore[reportPrivateImportUsage]


def main() -> int:
    spec = json.loads(sys.argv[1])
    settings = settings_for(
        Path(spec["data"]), spec.get("merge_percent", 1000), spec.get("save_every", 10)
    )
    die_at: str | None = spec.get("die_at")
    after = int(spec.get("after", 1))
    arm(die_at)
    if "poison" in spec:
        poison(str(spec["poison"]))
    slow = float(spec.get("slow_ms", 0)) / 1000
    model = str(spec.get("model", DEFAULT_NAME))
    embedder = SlowEmbedder(slow, model) if slow else FakeEmbedder(DIMS, name=model)
    conn = connect(settings.storage.db_path)
    try:
        index_folders(
            [Path(spec["root"])],
            conn=conn,
            embedder=embedder,
            settings=settings,
            on_file=counting(after) if die_at == "keyword" else None,
            on_embedded=counting(after) if die_at == "embedding" else None,
        )
    finally:
        conn.close()
    sys.stdout.write("finished\n")
    return 0


# --- the tests' side ---------------------------------------------------------------------------

CHILD = Path(__file__)
FOLDERS = ("עבודה", "home", "notes")
WORDS = [
    "apricot",
    "basil",
    "cedar",
    "delta",
    "ember",
    "fennel",
    "granite",
    "harbor",
    "indigo",
    "juniper",
    "kettle",
    "lantern",
    "meadow",
    "nutmeg",
    "orchard",
    "pepper",
    "quarry",
    "raven",
    "saffron",
    "thistle",
    "umber",
    "velvet",
    "willow",
    "yarrow",
    "zinnia",
]


def text_for(seed: int, words: int) -> str:
    """Made-up text from ``WORDS``, the same for the same seed."""
    rng = random.Random(seed)
    return " ".join(rng.choice(WORDS) for _ in range(words)) + f". Note number {seed}."


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def file_path(root: Path, i: int) -> Path:
    """The test folder's file number ``i``, in a Hebrew or an English folder."""
    return root / FOLDERS[i % 3] / f"file-{i:02}.txt"


def child_env(folder: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("DEEPSEARCH_")}
    env["DEEPSEARCH_HOME"] = str(folder / "home")
    return env


def real_python(env: dict[str, str]) -> str:
    """The Python to start when the test kills it: the real program. A virtual environment's
    ``python.exe`` on Windows only starts the real one, which outlives a kill by a few
    milliseconds with the index still open (measured). ``env`` gets the variable that makes the
    real one use this environment, as Python's own ``multiprocessing`` does it."""
    base = str(getattr(sys, "_base_executable", sys.executable))
    if sys.platform != "win32" or base == sys.executable:
        return sys.executable
    env["__PYVENV_LAUNCHER__"] = sys.executable
    return base


def child(root: Path, data: Path, **spec: object) -> int:
    """One run in a process of its own; its exit code (``DIED``: it died at its moment)."""
    task = json.dumps({"root": str(root), "data": str(data), **spec})
    done = subprocess.run(
        [sys.executable, str(CHILD), task],
        env=child_env(data.parent),
        capture_output=True,
        timeout=DEADLINE,
        check=False,
    )
    assert done.returncode in (0, DIED), done.stderr.decode("utf-8", "replace")
    return done.returncode


if __name__ == "__main__":
    sys.exit(main())
