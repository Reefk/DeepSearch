"""Time the exact and HNSW vector indexes as they grow (Phase 2, ADR-003's proposed amendment).

For each kind, one index is grown to the largest size; at each size on the way it measures:

* **search time** for one query at a time (top 10): the median (p50) and the slow end (p95), on
  an idle computer and while every core is busy, as during indexing;
* **recall@10**: the share of the true top 10 it returns (exact search should be 1.0);
* **build time** per 1,000 vectors, **memory** used by the index, and the **file**: size, time to
  save and time to load.

The vectors are synthetic but text-like: 384 numbers lying close to 32 hidden directions, plus
noise, like real text embeddings (see ``tests/unit/test_hnsw.py`` for why uniformly random vectors
are the wrong test). Nothing here reads the owner's files.

Run it with ``uv run python scripts/bench_vectors.py`` (``--help`` lists the options). HNSW needs
usearch: where Windows blocks it, that kind is reported as skipped. On GitHub the workflow
``bench.yml`` runs both kinds on the same machine.
"""

import argparse
import ctypes
import gc
import json
import multiprocessing
import os
import platform
import sys
import tempfile
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal

import numpy as np
import numpy.typing as npt

from deepsearch.core.config import VectorIndexSettings
from deepsearch.store.vectors import VectorIndex, load_index, new_index, usearch_problem

Rows = npt.NDArray[np.float32]
Kind = Literal["exact", "hnsw"]

_ADD_BATCH = 1_000
"""Vectors added at a time. The pipeline adds one file's chunks at a time (often fewer), but the
cost per vector hardly depends on the batch for either kind, and bigger batches keep this fast."""
_BLOCK = 100_000
"""Vectors made, or compared, at a time, so memory stays small."""


@dataclass
class Row:
    kind: str
    chunks: int
    search_p50_ms: float
    search_p95_ms: float
    busy_p50_ms: float | None
    busy_p95_ms: float | None
    recall_at_10: float
    build_s_per_1k: float
    memory_mb: float
    file_mb: float
    save_s: float
    load_s: float


# --- Vectors ---


def text_like_vectors(n: int, *, dims: int = 384, seed: int = 3) -> Rows:
    """``n`` vectors of length 1 near a 32-dimensional subspace, made in blocks (1M at once would
    need several GB of float64 on the way)."""
    rng = np.random.default_rng(seed)
    hidden = 32
    directions = rng.standard_normal((dims, hidden)) / np.sqrt(hidden)
    rows = np.empty((n, dims), dtype=np.float32)
    for start in range(0, n, _BLOCK):
        count = min(_BLOCK, n - start)
        noise = 0.3 * rng.standard_normal((count, dims)) * np.sqrt(hidden / dims)
        block = rng.standard_normal((count, hidden)) @ directions.T + noise
        rows[start : start + count] = block / np.linalg.norm(block, axis=1, keepdims=True)
    return rows


def true_top_10(data: Rows, queries: Rows) -> npt.NDArray[np.int64]:
    """The exact top 10 of each query, comparing with every vector (rounded to float16, as both
    indexes store them), in blocks."""
    best_ids = np.zeros((len(queries), 0), dtype=np.int64)
    best_scores = np.zeros((len(queries), 0), dtype=np.float32)
    for start in range(0, len(data), _BLOCK):
        block = data[start : start + _BLOCK].astype(np.float16).astype(np.float32)
        scores = queries @ block.T
        ids = np.broadcast_to(np.arange(start, start + len(block)), scores.shape)
        best_scores = np.concatenate([best_scores, scores], axis=1)
        best_ids = np.concatenate([best_ids, ids], axis=1)
        keep = np.argsort(-best_scores, axis=1, kind="stable")[:, :10]
        best_scores = np.take_along_axis(best_scores, keep, axis=1)
        best_ids = np.take_along_axis(best_ids, keep, axis=1)
    return best_ids


# --- Measuring ---


def memory_bytes() -> int:
    """This process's resident memory (what Task Manager calls the working set)."""
    if sys.platform == "win32":

        class Counters(ctypes.Structure):
            _fields_ = [
                ("cb", ctypes.c_ulong),
                ("PageFaultCount", ctypes.c_ulong),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        counters = Counters()
        counters.cb = ctypes.sizeof(counters)
        # The process handle is pointer-sized: with ctypes' default (a 32-bit int) the call fails.
        current_process = ctypes.windll.kernel32.GetCurrentProcess
        current_process.restype = ctypes.c_void_p
        memory_info = ctypes.windll.psapi.GetProcessMemoryInfo
        memory_info.argtypes = [ctypes.c_void_p, ctypes.POINTER(Counters), ctypes.c_ulong]
        if not memory_info(current_process(), ctypes.byref(counters), counters.cb):
            raise OSError("GetProcessMemoryInfo failed")
        return int(counters.WorkingSetSize)
    resident_pages = int(Path("/proc/self/statm").read_text(encoding="ascii").split()[1])
    return resident_pages * os.sysconf("SC_PAGE_SIZE")


def search_times(index: VectorIndex, queries: Rows) -> tuple[list[float], list[list[int]]]:
    index.search(queries[0], 10)  # warm up
    times: list[float] = []
    found: list[list[int]] = []
    for query in queries:
        start = time.perf_counter()
        hits = index.search(query, 10)
        times.append((time.perf_counter() - start) * 1000)
        found.append([hit.chunk_id for hit in hits])
    return times, found


def _busy(stop: Any) -> None:  # runs in a child process
    rng = np.random.default_rng()
    a = rng.standard_normal((256, 256))
    while not stop.is_set():
        a = np.tanh(a @ a.T / 256)


@contextmanager
def every_core_busy() -> Iterator[None]:
    """One busy process per core, each on one thread, like the embedding model while indexing."""
    names = ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")
    saved = {name: os.environ.get(name) for name in names}
    os.environ.update(dict.fromkeys(names, "1"))  # read by the children when they start
    context = multiprocessing.get_context("spawn")
    stop = context.Event()
    workers = [context.Process(target=_busy, args=(stop,)) for _ in range(os.cpu_count() or 1)]
    try:
        for worker in workers:
            worker.start()
        time.sleep(2)  # let them start
        yield
    finally:
        stop.set()
        for worker in workers:
            worker.join()
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def _to_stderr(line: str) -> None:
    sys.stderr.write(line + "\n")


def percentile(values: list[float], q: float) -> float:
    return round(float(np.percentile(values, q)), 2)


def measure(
    kind: Kind,
    data: Rows,
    queries: Rows,
    sizes: list[int],
    *,
    busy: bool,
    folder: Path,
    progress: Callable[[str], None],
) -> list[Row]:
    gc.collect()
    before = memory_bytes()
    # Both kinds at float16, so they are compared on equal terms (HNSW has no int8). The size of
    # the numbers is scripts/bench_vector_size.py's question; search speed is the same either
    # way, as the exact index computes in float32.
    index = new_index(data.shape[1], VectorIndexSettings(kind=kind, precision="float16"))
    rows: list[Row] = []
    added = 0
    build_s = 0.0
    for size in sizes:
        start = time.perf_counter()
        while added < size:
            end = min(added + _ADD_BATCH, size)
            index.add(list(range(added, end)), data[added:end])
            added = end
        build_s += time.perf_counter() - start
        memory = memory_bytes() - before

        alone, found = search_times(index, queries)
        truth = true_top_10(data[:size], queries)
        recall = np.mean(
            [len(set(f) & set(t.tolist())) / 10 for f, t in zip(found, truth, strict=True)]
        )
        busy_times: list[float] | None = None
        if busy:
            with every_core_busy():
                busy_times, _ = search_times(index, queries)

        path = folder / f"{kind}-{size}.index"
        start = time.perf_counter()
        index.save(path)
        save_s = time.perf_counter() - start
        file_mb = path.stat().st_size / 1e6
        start = time.perf_counter()
        load_index(path, dims=data.shape[1])
        load_s = time.perf_counter() - start
        path.unlink()

        row = Row(
            kind=kind,
            chunks=size,
            search_p50_ms=percentile(alone, 50),
            search_p95_ms=percentile(alone, 95),
            busy_p50_ms=None if busy_times is None else percentile(busy_times, 50),
            busy_p95_ms=None if busy_times is None else percentile(busy_times, 95),
            recall_at_10=round(float(recall), 4),
            build_s_per_1k=round(build_s / added * 1000, 3),
            memory_mb=round(memory / 1e6, 1),
            file_mb=round(file_mb, 1),
            save_s=round(save_s, 2),
            load_s=round(load_s, 2),
        )
        rows.append(row)
        progress(f"{kind} {size:>9,}: {asdict(row)}")
    return rows


def run(
    sizes: list[int],
    *,
    kinds: list[Kind],
    hnsw_max: int,
    queries: int = 200,
    dims: int = 384,
    busy: bool = True,
    progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    progress = _to_stderr if progress is None else progress
    sizes = sorted(set(sizes))
    everything = text_like_vectors(max(sizes) + queries, dims=dims)
    data, query_rows = everything[: max(sizes)], everything[max(sizes) :]
    problem = usearch_problem()
    results: list[Row] = []
    skipped: dict[str, str] = {}
    with tempfile.TemporaryDirectory() as temporary:
        for kind in kinds:
            if kind == "hnsw" and problem is not None:
                skipped[kind] = f"usearch can't be loaded: {problem}"
                progress(f"hnsw skipped: {skipped[kind]}")
                continue
            kind_sizes = [size for size in sizes if kind != "hnsw" or size <= hnsw_max]
            results += measure(
                kind,
                data,
                query_rows,
                kind_sizes,
                busy=busy,
                folder=Path(temporary),
                progress=progress,
            )
    return {
        "machine": {
            "platform": platform.platform(),
            "processor": platform.processor(),
            "cores": os.cpu_count(),
            "python": platform.python_version(),
            "numpy": np.__version__,
        },
        "settings": {"dims": dims, "queries": queries, "sizes": sizes, "hnsw_max": hnsw_max},
        "skipped": skipped,
        "rows": [asdict(row) for row in results],
    }


def markdown(result: dict[str, Any]) -> str:
    lines = [
        f"Machine: {result['machine']['platform']}, {result['machine']['cores']} cores",
        "",
        "| Kind | Chunks | Search p50 / p95 (ms) | Busy p50 / p95 (ms) | Recall@10 | Build s / 1k "
        "| Memory MB | File MB | Save s | Load s |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for row in result["rows"]:
        busy = "-" if row["busy_p50_ms"] is None else f"{row['busy_p50_ms']} / {row['busy_p95_ms']}"
        lines.append(
            f"| {row['kind']} | {row['chunks']:,} | {row['search_p50_ms']} / "
            f"{row['search_p95_ms']} | {busy} | {row['recall_at_10']} | {row['build_s_per_1k']} "
            f"| {row['memory_mb']} | {row['file_mb']} | {row['save_s']} | {row['load_s']} |"
        )
    for kind, reason in result["skipped"].items():
        lines.append(f"\n{kind}: skipped ({reason})")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Time the exact and HNSW vector indexes.")
    parser.add_argument(
        "--sizes", type=int, nargs="+", default=[50_000, 200_000, 500_000, 1_000_000]
    )
    parser.add_argument("--kinds", nargs="+", choices=["exact", "hnsw"], default=["exact", "hnsw"])
    parser.add_argument(
        "--hnsw-max",
        type=int,
        default=500_000,
        help="largest HNSW size: it adds on one thread (~2 ms per vector), so 1M takes ~35 min",
    )
    parser.add_argument("--queries", type=int, default=200)
    parser.add_argument("--no-busy", action="store_true", help="skip timing with every core busy")
    parser.add_argument("--out", type=Path, help="also write the results here as JSON")
    args = parser.parse_args(argv)
    result = run(
        args.sizes,
        kinds=args.kinds,
        hnsw_max=args.hnsw_max,
        queries=args.queries,
        busy=not args.no_busy,
    )
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    sys.stdout.write(markdown(result) + "\n")


if __name__ == "__main__":
    main()
