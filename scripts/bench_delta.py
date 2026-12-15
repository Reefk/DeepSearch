"""Daily disk writes of the vector index: whole-file saves against the changes file (step 7).

ROADMAP Phase 6 asks for this measurement. A simulated working day: ``--files`` edited files over
``--hours`` hours, saved every ``--save-every`` minutes (the watcher's runs, at the pipeline's
default save rhythm). Each edit removes a file's passages and adds new ones, with random vectors
of the default model's size (arctic at 512 numbers, int8).

* **Before** (Phase 1 to step 6): every save rewrote the whole index file.
* **Now:** every save appends to the changes file (``store/delta.py``); the whole file is written
  only at a merge: the changes passed ``--merge-percent`` of the index, or are ``--merge-hours``
  old (owner's choice: 5%, 24 h).

The "now" side runs the real code (``ExactIndex``, ``delta.append``, ``delta.merge_due``) on real
files in a temporary folder and counts the bytes written; the "before" side is the index file's
size at each save. Several days are simulated, so a once-a-day merge is counted, and the bytes are
averaged per day.

    uv run python scripts/bench_delta.py
    uv run python scripts/bench_delta.py --sizes 10000,100000,700000 --files 300 --days 3

About 715,000 passages make 1 GB of plain text (375 MB of int8 vectors at 512 numbers, see
``store/exact.py``). Writes bench/delta-writes.json and .md (bench/ is ignored by git).
"""

import argparse
import json
import sys
import tempfile
import time
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
import numpy.typing as npt

from deepsearch.core.config import VectorIndexSettings
from deepsearch.store import delta
from deepsearch.store.exact import ExactIndex

PASSAGES_PER_GB = 715_000
HOUR = 3600.0


@dataclass(frozen=True)
class Result:
    passages: int
    index_mb: float
    saves_per_day: int
    before_mb_per_day: float
    now_mb_per_day: float
    merges_per_day: float
    largest_changes_file_mb: float
    times_less: float


def unit_rows(rng: np.random.Generator, count: int, dims: int) -> npt.NDArray[np.float32]:
    rows = rng.standard_normal((count, dims), dtype=np.float32)
    return rows / np.linalg.norm(rows, axis=1, keepdims=True)


def simulate(passages: int, args: argparse.Namespace, folder: Path) -> Result:
    rng = np.random.default_rng(passages)
    index = ExactIndex(args.dims, "int8")
    per_file = args.passages_per_file
    for start in range(0, passages, 50_000):  # in batches: less memory at the largest sizes
        count = min(50_000, passages - start)
        index.add(range(start, start + count), unit_rows(rng, count, args.dims))
    files = [list(range(i, min(i + per_file, passages))) for i in range(0, passages, per_file)]
    path = folder / f"vectors-{passages}.index"
    changes = delta.delta_path(path)
    index.save(path)  # the index as the day starts: not counted
    index_bytes = path.stat().st_size
    settings = VectorIndexSettings(
        delta_merge_percent=args.merge_percent, delta_merge_hours=args.merge_hours
    )
    next_id = passages
    saves_per_day = round(args.hours * 60 / args.save_every)
    now_bytes = before_bytes = 0
    merges = 0
    largest = 0
    for day in range(args.days):
        for save in range(saves_per_day):
            now = day * 24 * HOUR + save * args.save_every * 60
            edited = round((save + 1) * args.files / saves_per_day)
            edited -= round(save * args.files / saves_per_day)
            added: set[int] = set()  # kept as the pipeline keeps them (_forget, _note_added)
            removed: set[int] = set()
            for _ in range(edited):
                which = int(rng.integers(len(files)))
                index.remove(files[which])
                added.difference_update(files[which])  # a file edited twice between two saves
                removed.update(files[which])
                files[which] = list(range(next_id, next_id + per_file))
                next_id += per_file
                index.add(files[which], unit_rows(rng, per_file, args.dims))
                added.update(files[which])
            if delta.merge_due(path, settings, clock=lambda now=now: now):
                index.save(path)
                delta.discard(changes)
                now_bytes += path.stat().st_size
                merges += 1
            else:
                now_bytes += delta.append(
                    changes, index, sorted(added), sorted(removed), clock=lambda now=now: now
                )
                largest = max(largest, changes.stat().st_size)
            before_bytes += path.stat().st_size  # what a whole-file save writes
    path.unlink()
    changes.unlink(missing_ok=True)
    return Result(
        passages=passages,
        index_mb=round(index_bytes / 1e6, 1),
        saves_per_day=saves_per_day,
        before_mb_per_day=round(before_bytes / args.days / 1e6, 1),
        now_mb_per_day=round(now_bytes / args.days / 1e6, 1),
        merges_per_day=round(merges / args.days, 2),
        largest_changes_file_mb=round(largest / 1e6, 2),
        times_less=round(before_bytes / now_bytes, 1),
    )


def table(results: Sequence[Result], args: argparse.Namespace) -> str:
    lines = [
        f"Simulated day: {args.files} edited files ({args.passages_per_file} passages each) over "
        f"{args.hours:g} h, a save every {args.save_every:g} min; merge at "
        f"{args.merge_percent:g}% or {args.merge_hours:g} h; {args.dims} numbers, int8; "
        f"averaged over {args.days} days.",
        "",
        "| Passages | ~GB of text | Index MB | Before MB/day | Now MB/day | Merges/day "
        "| Largest changes file MB | Times less |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in results:
        lines.append(
            f"| {r.passages:,} | {r.passages / PASSAGES_PER_GB:.2f} | {r.index_mb:,} "
            f"| {r.before_mb_per_day:,} | {r.now_mb_per_day:,} | {r.merges_per_day} "
            f"| {r.largest_changes_file_mb} | {r.times_less} |"
        )
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n", 1)[0])
    parser.add_argument("--sizes", default="10000,100000,350000", help="passages, comma-separated")
    parser.add_argument("--files", type=int, default=300, help="files edited per day")
    parser.add_argument("--passages-per-file", type=int, default=4)
    parser.add_argument("--hours", type=float, default=8)
    parser.add_argument("--save-every", type=float, default=10, help="minutes")
    parser.add_argument("--days", type=int, default=3)
    parser.add_argument("--dims", type=int, default=512)
    parser.add_argument("--merge-percent", type=float, default=5)
    parser.add_argument("--merge-hours", type=float, default=24)
    parser.add_argument("--out", type=Path, default=Path("bench"))
    args = parser.parse_args(argv)
    results: list[Result] = []
    with tempfile.TemporaryDirectory() as folder:
        for size in (int(part) for part in args.sizes.split(",")):
            start = time.perf_counter()
            results.append(simulate(size, args, Path(folder)))
            sys.stderr.write(f"{size:,} passages: {time.perf_counter() - start:.0f} s\n")
    text = table(results, args)
    args.out.mkdir(exist_ok=True)
    (args.out / "delta-writes.md").write_text(text, encoding="utf-8")
    (args.out / "delta-writes.json").write_text(
        json.dumps([asdict(r) for r in results], indent=2), encoding="utf-8"
    )
    sys.stdout.write(text)


if __name__ == "__main__":
    main()
