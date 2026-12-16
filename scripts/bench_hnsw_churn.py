"""Does the HNSW index need compacting? Gaps, file size and accuracy after many changes (step 12).

ROADMAP Phase 6 lists "periodic compaction of the HNSW index (a rebuild after many deletions)".
A removed vector leaves an unused slot in the graph; usearch reuses such slots for later adds.
This measures whether gaps build up anyway, and whether search gets worse, in two scenarios:

* **Edits:** ``--rounds`` rounds; each removes ``--edit-percent`` of the passages and adds as many
  new ones (an edited file gets new passage ids), as a watcher running for weeks would.
* **A folder removed, then new files:** ``--delete-percent`` of the passages removed at once, then
  as many new ones added back in ``--steps`` steps.

After each step: unused slots, the saved file's size, and the recall of the top 10 against the
exact search (``ExactIndex``, float16 like the graph) over ``--queries`` random queries. The same
is measured on ``rebuilt()``, the compaction itself. Random unit vectors of the default size
(512).

    uv run python scripts/bench_hnsw_churn.py
    uv run python scripts/bench_hnsw_churn.py --passages 100000 --rounds 50

Writes bench/hnsw-churn.json and .md (bench/ is ignored by git).
"""

import argparse
import json
import sys
import tempfile
import time
from collections.abc import Sequence
from dataclasses import asdict, dataclass, replace
from pathlib import Path

import numpy as np
import numpy.typing as npt

from deepsearch.core.config import VectorIndexSettings
from deepsearch.store.exact import ExactIndex
from deepsearch.store.vectors import VectorIndex, new_index

ROOT = Path(__file__).resolve().parent.parent
K = 10


@dataclass(frozen=True)
class Step:
    scenario: str
    step: str
    passages: int
    unused_slots: int
    file_mb: float
    recall: float
    search_ms: float


def unit_rows(rng: np.random.Generator, count: int, dims: int) -> npt.NDArray[np.float32]:
    rows = rng.standard_normal((count, dims), dtype=np.float32)
    return rows / np.linalg.norm(rows, axis=1, keepdims=True)


class Pair:
    """The HNSW index under test and an exact index holding the same vectors (the truth)."""

    def __init__(self, dims: int) -> None:
        self.hnsw: VectorIndex = new_index(dims, VectorIndexSettings(kind="hnsw"))
        self.exact = ExactIndex(dims, "float16")
        self.next_id = 0

    def add(self, rows: npt.NDArray[np.float32]) -> None:
        ids = list(range(self.next_id, self.next_id + len(rows)))
        self.next_id += len(rows)
        self.hnsw.add(ids, rows)
        self.exact.add(ids, rows)

    def remove(self, ids: Sequence[int]) -> None:
        self.hnsw.remove(ids)
        self.exact.remove(ids)


def measure(
    exact: ExactIndex, index: VectorIndex, queries: npt.NDArray[np.float32], work: Path
) -> Step:
    path = work / "vectors.usearch"
    index.save(path)
    found = 0
    seconds = 0.0
    for query in queries:
        started = time.perf_counter()
        got = {hit.chunk_id for hit in index.search(query, K)}
        seconds += time.perf_counter() - started
        truth = {hit.chunk_id for hit in exact.search(query, K)}
        found += len(got & truth)
    return Step(
        scenario="",
        step="",
        passages=len(index),
        unused_slots=index.unused_slots,
        file_mb=round(path.stat().st_size / 1e6, 2),
        recall=round(found / (K * len(queries)), 4),
        search_ms=round(1000 * seconds / len(queries), 3),
    )


def run(args: argparse.Namespace) -> list[Step]:
    rng = np.random.default_rng(7)
    queries = unit_rows(rng, args.queries, args.dims)
    steps: list[Step] = []
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)

        def record(scenario: str, step: str, pair: Pair, index: VectorIndex | None = None) -> None:
            result = measure(pair.exact, pair.hnsw if index is None else index, queries, work)
            steps.append(replace(result, scenario=scenario, step=step))
            sys.stdout.write(f"{steps[-1]}\n")
            sys.stdout.flush()

        # Edits
        pair = Pair(args.dims)
        pair.add(unit_rows(rng, args.passages, args.dims))
        record("edits", "start", pair)
        per_round = args.passages * args.edit_percent // 100
        for number in range(1, args.rounds + 1):
            live = pair.exact.chunk_ids()
            pair.remove(rng.choice(live, per_round, replace=False).tolist())
            pair.add(unit_rows(rng, per_round, args.dims))
            if number % max(1, args.rounds // 5) == 0:
                record("edits", f"after {number} rounds", pair)
        record("edits", "rebuilt", pair, pair.hnsw.rebuilt())

        # A folder removed, then new files
        pair = Pair(args.dims)
        pair.add(unit_rows(rng, args.passages, args.dims))
        removed = args.passages * args.delete_percent // 100
        pair.remove(rng.choice(pair.exact.chunk_ids(), removed, replace=False).tolist())
        record("folder removed", f"{args.delete_percent}% removed", pair)
        record("folder removed", "rebuilt", pair, pair.hnsw.rebuilt())
        per_step = removed // args.steps
        for number in range(1, args.steps + 1):
            pair.add(unit_rows(rng, per_step, args.dims))
            record("folder removed", f"new files, step {number} of {args.steps}", pair)
    return steps


def markdown(steps: Sequence[Step], args: argparse.Namespace) -> str:
    lines = [
        "# HNSW index after many changes",
        "",
        f"- {args.passages} passages, {args.dims} numbers (float16, as the HNSW index always is);"
        f" recall of the top {K} against the exact search, {args.queries} random queries",
        f"- Edits: {args.rounds} rounds of {args.edit_percent}% removed and as many added",
        f"- Folder removed: {args.delete_percent}% removed, then as many added"
        f" in {args.steps} steps",
        "",
        "| Scenario | Step | Passages | Unused slots | File MB | Recall@10 | ms / search |",
        "|---|---|---|---|---|---|---|",
    ]
    lines += [
        f"| {s.scenario} | {s.step} | {s.passages} | {s.unused_slots} | {s.file_mb} | {s.recall}"
        f" | {s.search_ms} |"
        for s in steps
    ]
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("--passages", type=int, default=20_000)
    parser.add_argument("--dims", type=int, default=512)
    parser.add_argument("--rounds", type=int, default=50)
    parser.add_argument("--edit-percent", type=int, default=2)
    parser.add_argument("--delete-percent", type=int, default=30)
    parser.add_argument("--steps", type=int, default=3)
    parser.add_argument("--queries", type=int, default=200)
    parser.add_argument("--name", default="hnsw-churn")
    args = parser.parse_args()
    steps = run(args)
    out = ROOT / "bench"
    out.mkdir(exist_ok=True)
    (out / f"{args.name}.json").write_text(
        json.dumps({"args": vars(args), "steps": [asdict(s) for s in steps]}, indent=2),
        encoding="utf-8",
    )
    (out / f"{args.name}.md").write_text(markdown(steps, args), encoding="utf-8")


if __name__ == "__main__":
    main()
