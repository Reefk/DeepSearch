"""Indexing and serving costs (ROADMAP Phase 6, "New metrics"): the numbers to beat.

On a copy of a corpus, in a fresh app folder (``DEEPSEARCH_HOME``), with the configured model:

1. **First indexing inside the service**, as the app does it: ``deepsearch serve`` on an empty
   index, ``POST /api/index``, and searches sent the whole time. Measures files and MB per minute,
   search time while indexing and afterwards (p50 / p95), and the service's memory (the largest
   sample while indexing and while only searching). Since ADR-023 the service indexes in a worker
   process of its own: its memory (with its venv launcher's) is measured apart. Early searches
   find an index that is still empty, so they are quick: the 2x rule below uses the second half
   of the indexing time only.
2. **Cold start:** ``deepsearch search`` from a new process (Python, model and index all loaded),
   until its results are printed. The median of 3.
3. **A check with nothing changed** and **one edited file** (a line added to one text file):
   ``deepsearch index`` from a new process, its time, bytes written and peak memory.

The acceptance rule it checks (ROADMAP Phase 6): search p95 while indexing within 2x the idle p95.

Run it from the repository root:

    uv run python scripts/bench_indexing.py --name fixture
    uv run python scripts/bench_indexing.py --corpus eval/private/corpus \\
        --queries eval/private/queries/private.jsonl --name private

Writes bench/indexing-<name>.json and .md (bench/ is ignored by git). The query texts are never
written or printed, only the timings.
"""

import argparse
import ctypes
import itertools
import json
import os
import shutil
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "bench"
DEFAULT_QUERIES = (ROOT / "eval/queries/fixture-en.jsonl", ROOT / "eval/queries/fixture-he.jsonl")
CHILD_FLAG = "--child-index"  # this script, run as the process that indexes (step 3)
SERVICE_START_SECONDS = 600  # loading a large model on a slow PC
INDEXING_SECONDS = 6 * 3600
SAMPLE_SECONDS = 0.25


@dataclass
class Latency:
    searches: int = 0
    p50_ms: float = 0.0
    p95_ms: float = 0.0
    with_results: float = 0.0
    """Share of the searches that returned at least one file."""


@dataclass
class Run:
    """One ``deepsearch index`` process."""

    seconds: float = 0.0
    written_mb: float = 0.0
    peak_mb: float = 0.0


@dataclass
class Result:
    name: str
    model: str
    files: int = 0
    corpus_mb: float = 0.0
    index_seconds: float = 0.0
    files_per_minute: float = 0.0
    mb_per_minute: float = 0.0
    index_mb: float = 0.0
    while_indexing: Latency = field(default_factory=Latency)
    second_half: Latency = field(default_factory=Latency)
    idle: Latency = field(default_factory=Latency)
    memory_indexing_mb: float = 0.0
    memory_idle_mb: float = 0.0
    worker_memory_mb: float = 0.0
    """The indexing worker's largest memory (ADR-023: a process of the service's own)."""
    cold_start_seconds: float = 0.0
    check_unchanged: Run = field(default_factory=Run)
    one_file_update: Run = field(default_factory=Run)
    failed_connects: int = 0
    """Searches whose connection Windows gave up on while the service still answered after: not
    counted in the latencies (see ``Service.search``)."""

    @property
    def p95_ratio(self) -> float:
        return self.second_half.p95_ms / self.idle.p95_ms if self.idle.p95_ms else 0.0


# --- Measuring a process ---


class _MemoryCounters(ctypes.Structure):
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


class _IoCounters(ctypes.Structure):
    _fields_ = [
        (name, ctypes.c_ulonglong)
        for name in (
            "ReadOperationCount",
            "WriteOperationCount",
            "OtherOperationCount",
            "ReadTransferCount",
            "WriteTransferCount",
            "OtherTransferCount",
        )
    ]


def _windows_memory(handle: int) -> _MemoryCounters:
    counters = _MemoryCounters()
    counters.cb = ctypes.sizeof(counters)
    memory_info = ctypes.windll.psapi.GetProcessMemoryInfo  # type: ignore[attr-defined]
    memory_info.argtypes = [ctypes.c_void_p, ctypes.POINTER(_MemoryCounters), ctypes.c_ulong]
    if not memory_info(ctypes.c_void_p(handle), ctypes.byref(counters), counters.cb):
        raise OSError("GetProcessMemoryInfo failed")
    return counters


def _current_process_handle() -> int:
    current = ctypes.windll.kernel32.GetCurrentProcess  # type: ignore[attr-defined]
    current.restype = ctypes.c_void_p  # pointer-sized: the default 32-bit int breaks the call
    return int(current())


def memory_of(pid: int) -> int:
    """Another process's resident memory now (its working set), in bytes; 0 once it's gone."""
    if sys.platform == "win32":
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        kernel32.OpenProcess.restype = ctypes.c_void_p
        query_limited_information, vm_read = 0x1000, 0x0010
        handle = kernel32.OpenProcess(query_limited_information | vm_read, False, pid)
        if not handle:
            return 0
        try:
            return int(_windows_memory(handle).WorkingSetSize)
        except OSError:
            return 0
        finally:
            kernel32.CloseHandle(ctypes.c_void_p(handle))
    try:
        status = Path(f"/proc/{pid}/status").read_text(encoding="ascii")
    except OSError:
        return 0
    return _status_kb(status, "VmRSS") * 1024


class _ProcessEntry(ctypes.Structure):
    _fields_ = [
        ("dwSize", ctypes.c_ulong),
        ("cntUsage", ctypes.c_ulong),
        ("th32ProcessID", ctypes.c_ulong),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", ctypes.c_ulong),
        ("cntThreads", ctypes.c_ulong),
        ("th32ParentProcessID", ctypes.c_ulong),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", ctypes.c_ulong),
        ("szExeFile", ctypes.c_wchar * 260),
    ]


def _parents() -> dict[int, int]:
    """Every running process's parent: {pid: parent pid}."""
    parents: dict[int, int] = {}
    if sys.platform == "win32":
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        kernel32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
        snapshot = kernel32.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
        if not snapshot or snapshot == ctypes.c_void_p(-1).value:
            return parents
        try:
            entry = _ProcessEntry()
            entry.dwSize = ctypes.sizeof(_ProcessEntry)
            more = kernel32.Process32FirstW(ctypes.c_void_p(snapshot), ctypes.byref(entry))
            while more:
                parents[int(entry.th32ProcessID)] = int(entry.th32ParentProcessID)
                more = kernel32.Process32NextW(ctypes.c_void_p(snapshot), ctypes.byref(entry))
        finally:
            kernel32.CloseHandle(ctypes.c_void_p(snapshot))
        return parents
    for status in Path("/proc").glob("[0-9]*/status"):
        try:
            text = status.read_text(encoding="ascii")
        except OSError:
            continue
        parents[int(status.parent.name)] = _status_kb(text, "PPid")
    return parents


def descendants(pid: int) -> list[int]:
    """The processes ``pid`` started, and the ones they started (a venv's launcher and its
    Python), now."""
    parents = _parents()
    found, todo = [], [pid]
    while todo:
        parent = todo.pop()
        children = [child for child, of in parents.items() if of == parent and child != parent]
        found += children
        todo += children
    return found


def own_peak_memory() -> int:
    """This process's largest resident memory so far, in bytes."""
    if sys.platform == "win32":
        return int(_windows_memory(_current_process_handle()).PeakWorkingSetSize)
    return _status_kb(Path("/proc/self/status").read_text(encoding="ascii"), "VmHWM") * 1024


def own_bytes_written() -> int:
    """Bytes this process has written so far (files and devices)."""
    if sys.platform == "win32":
        counters = _IoCounters()
        io_counters = ctypes.windll.kernel32.GetProcessIoCounters  # type: ignore[attr-defined]
        io_counters.argtypes = [ctypes.c_void_p, ctypes.POINTER(_IoCounters)]
        if not io_counters(ctypes.c_void_p(_current_process_handle()), ctypes.byref(counters)):
            raise OSError("GetProcessIoCounters failed")
        return int(counters.WriteTransferCount)
    for line in Path("/proc/self/io").read_text(encoding="ascii").splitlines():
        if line.startswith("write_bytes:"):
            return int(line.split()[1])
    return 0


def _status_kb(status: str, key: str) -> int:
    for line in status.splitlines():
        if line.startswith(f"{key}:"):
            return int(line.split()[1])
    return 0


def latency(searches: Sequence[tuple[float, int]]) -> Latency:
    """From (milliseconds, files returned) per search."""
    if not searches:
        return Latency()
    ordered = sorted(ms for ms, _ in searches)
    p95 = ordered[min(len(ordered) - 1, round(0.95 * (len(ordered) - 1)))]
    found = sum(1 for _, files in searches if files) / len(searches)
    return Latency(
        len(ordered), round(statistics.median(ordered), 1), round(p95, 1), round(found, 3)
    )


def _mb(size: float) -> float:
    return round(size / 1e6, 1)


# --- The steps ---


def run_child(argv: Sequence[str]) -> None:
    """Step 3, inside the indexing process: ``deepsearch index`` here, then its own costs."""
    from deepsearch.cli.app import app

    out = Path(argv[0])
    started, written = time.perf_counter(), own_bytes_written()
    app(args=["index", *argv[1:]], standalone_mode=False)
    run = Run(
        seconds=round(time.perf_counter() - started, 2),
        written_mb=_mb(own_bytes_written() - written),
        peak_mb=_mb(own_peak_memory()),
    )
    out.write_text(json.dumps(asdict(run)), encoding="utf-8")


def index_in_child(corpus: Path, work: Path) -> Run:
    report = work / "child.json"
    command = [sys.executable, str(Path(__file__).resolve()), CHILD_FLAG, str(report), str(corpus)]
    subprocess.run(command, check=True, stdout=subprocess.DEVNULL)
    return Run(**json.loads(report.read_text(encoding="utf-8")))


class Service:
    """``deepsearch serve`` in a process of its own, and a sampler of its memory."""

    def __init__(self, port: int) -> None:
        command = [sys.executable, "-m", "deepsearch", "serve", "--port", str(port)]
        self.process = subprocess.Popen(command, stdout=subprocess.DEVNULL)
        self.port = port
        self.token = ""
        self.pid = 0  # the service's own process: on Windows a venv's python.exe is a launcher
        self.phase = "start"
        self.peaks: dict[str, int] = {}
        self.failed_connects = 0
        self._stop = threading.Event()
        self._sampler = threading.Thread(target=self._sample, daemon=True)

    def wait_until_ready(self) -> None:
        from deepsearch.api import service_file

        deadline = time.monotonic() + SERVICE_START_SECONDS
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise RuntimeError("deepsearch serve stopped before it was ready")
            info = service_file.read()
            if info is not None and info.port == self.port:
                self.token, self.pid = info.token, info.pid
                try:
                    if self.call("GET", "/healthz") == {"status": "ok"}:
                        self._sampler.start()
                        return
                except OSError:
                    pass
            time.sleep(0.5)
        raise TimeoutError("deepsearch serve didn't start in time")

    def call(self, method: str, path: str, body: object = None) -> object:
        from deepsearch.api.security import TOKEN_HEADER

        data = None if body is None else json.dumps(body).encode("utf-8")
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}", data=data, method=method
        )
        request.add_header(TOKEN_HEADER, self.token)
        if data is not None:
            request.add_header("Content-Type", "application/json")
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.loads(response.read().decode("utf-8"))

    def search(self, query: str) -> tuple[float, int] | None:
        """Milliseconds, and how many files came back; ``None`` if the connection failed."""
        started = time.perf_counter()
        try:
            answer = self.call("POST", "/api/search", {"query": query, "top": 10})
        except urllib.error.HTTPError as exc:
            if exc.code != 409:
                raise
            # "Nothing indexed yet": the first seconds, while the worker process starts and
            # before it makes the database (ADR-023). An answer with no results.
            return (time.perf_counter() - started) * 1000, 0
        except urllib.error.URLError as exc:
            # One run (2026-12-16) died after 39 minutes on a connect that Windows gave up on
            # (WinError 10060) with no error from the service. A new connection per search uses
            # up the PC's temporary ports in about half an hour, so a port can come back while
            # the service still holds its old connection. Counted, and the run goes on only if
            # the service still answers: a hung service still ends the run.
            if not isinstance(exc.reason, TimeoutError):
                raise
            self.failed_connects += 1
            sys.stderr.write(f"A search couldn't connect ({exc.reason}); is the service alive?\n")
            if self.call("GET", "/healthz") != {"status": "ok"}:
                raise
            return None
        elapsed = (time.perf_counter() - started) * 1000
        assert isinstance(answer, dict)
        return elapsed, len(answer.get("results") or [])

    def indexing_state(self) -> str:
        status = self.call("GET", "/api/status")
        assert isinstance(status, dict)
        indexing = status.get("indexing") or {}
        return str(indexing.get("state", "idle"))

    def close(self) -> None:
        self._stop.set()
        self.process.terminate()
        self.process.wait(timeout=30)

    def _sample(self) -> None:
        while not self._stop.wait(SAMPLE_SECONDS):
            used = memory_of(self.pid)
            self.peaks[self.phase] = max(self.peaks.get(self.phase, 0), used)
            worker = sum(memory_of(child) for child in descendants(self.pid))
            self.peaks["worker"] = max(self.peaks.get("worker", 0), worker)


def index_through_service(result: Result, queries: Sequence[str]) -> None:
    """Step 1: the first indexing in the service, with searches all along, then idle searches."""
    service = Service(_free_port())
    try:
        service.wait_until_ready()
        service.phase = "indexing"
        started = time.perf_counter()
        service.call("POST", "/api/index")
        busy: list[tuple[float, tuple[float, int]]] = []  # (seconds since the start, search)
        cycle = itertools.cycle(queries)
        state, last_poll = "running", 0.0
        while time.perf_counter() - started < INDEXING_SECONDS:
            if time.perf_counter() - last_poll > 1.0:
                state, last_poll = service.indexing_state(), time.perf_counter()
                if state in ("done", "failed", "stopped"):
                    break
            search = service.search(next(cycle))
            if search is not None:
                busy.append((time.perf_counter() - started, search))
        if state != "done":
            raise RuntimeError(f"indexing ended as {state!r}")
        result.index_seconds = round(time.perf_counter() - started, 1)
        service.phase = "idle"
        idle = [
            search
            for query in [*queries, *queries, *queries]
            if (search := service.search(query)) is not None
        ]
        half = result.index_seconds / 2
        result.while_indexing = latency([search for _, search in busy])
        result.second_half = latency([search for at, search in busy if at >= half])
        result.idle = latency(idle)
        result.memory_indexing_mb = _mb(service.peaks.get("indexing", 0))
        result.memory_idle_mb = _mb(service.peaks.get("idle", 0))
        result.worker_memory_mb = _mb(service.peaks.get("worker", 0))
        result.failed_connects = service.failed_connects
    finally:
        service.close()


def cold_start_seconds(query: str, runs: int = 3) -> float:
    """Step 2: a new ``deepsearch search`` process until its results are printed."""
    times: list[float] = []
    for _ in range(runs):
        started = time.perf_counter()
        command = [sys.executable, "-m", "deepsearch", "search", query, "--top", "10"]
        subprocess.run(command, check=True, stdout=subprocess.DEVNULL)
        times.append(time.perf_counter() - started)
    return round(statistics.median(times), 2)


def edit_one_file(corpus: Path) -> Path:
    """Add a line to the first text file (sorted by path), as a small edit would."""
    target = min(corpus.rglob("*.txt"))
    with target.open("a", encoding="utf-8") as file:
        file.write("\nOne more line, added by the indexing benchmark.\n")
    return target


# --- Setup and report ---


@contextmanager
def fresh_app_folder(corpus: Path) -> Iterator[tuple[Path, Path]]:
    """A temporary app folder and config, and a copy of the corpus it may edit."""
    with tempfile.TemporaryDirectory(prefix="bench-indexing-") as temporary:
        work = Path(temporary)
        copy = work / "corpus"
        shutil.copytree(corpus, copy)
        config = work / "config.yaml"
        config.write_text(f"index:\n  roots:\n    - {json.dumps(str(copy))}\n", encoding="utf-8")
        saved = {key: os.environ.get(key) for key in ("DEEPSEARCH_HOME", "DEEPSEARCH_CONFIG")}
        os.environ["DEEPSEARCH_HOME"] = str(work / "home")
        os.environ["DEEPSEARCH_CONFIG"] = str(config)
        try:
            yield work, copy
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value


def read_queries(files: Sequence[Path]) -> list[str]:
    queries: list[str] = []
    for path in files:
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                queries.append(str(json.loads(line)["query"]))
    if not queries:
        raise ValueError("no queries")
    return queries


def markdown(result: Result) -> str:
    rule = "met" if 0 < result.p95_ratio <= 2 else "NOT met"
    rows = [
        ("Files, MB of files", f"{result.files:,}, {result.corpus_mb}"),
        ("First indexing (in the service)", f"{result.index_seconds} s"),
        ("Files / MB per minute", f"{result.files_per_minute} / {result.mb_per_minute}"),
        ("Index on disk", f"{result.index_mb} MB"),
        (
            "Search while indexing, p50 / p95",
            f"{result.while_indexing.p50_ms} / {result.while_indexing.p95_ms} ms"
            f" ({result.while_indexing.searches} searches,"
            f" {result.while_indexing.with_results:.0%} with results)",
        ),
        (
            "Search idle, p50 / p95",
            f"{result.idle.p50_ms} / {result.idle.p95_ms} ms ({result.idle.searches} searches,"
            f" {result.idle.with_results:.0%} with results)",
        ),
        (
            "Search, second half of indexing, p50 / p95",
            f"{result.second_half.p50_ms} / {result.second_half.p95_ms} ms"
            f" ({result.second_half.searches} searches,"
            f" {result.second_half.with_results:.0%} with results)",
        ),
        ("Searches that couldn't connect (not in the times)", f"{result.failed_connects}"),
        (
            "p95, second half of indexing / idle",
            f"{result.p95_ratio:.2f}x (rule: within 2x, {rule})",
        ),
        (
            "Service memory, indexing / idle",
            f"{result.memory_indexing_mb} / {result.memory_idle_mb} MB",
        ),
        ("Indexing worker memory, largest", f"{result.worker_memory_mb} MB"),
        ("Cold start to first result (CLI)", f"{result.cold_start_seconds} s"),
        (
            "Check, nothing changed (CLI)",
            f"{result.check_unchanged.seconds} s, {result.check_unchanged.written_mb} MB written,"
            f" peak {result.check_unchanged.peak_mb} MB",
        ),
        (
            "One edited file (CLI)",
            f"{result.one_file_update.seconds} s, {result.one_file_update.written_mb} MB written,"
            f" peak {result.one_file_update.peak_mb} MB",
        ),
    ]
    lines = [f"# Indexing: {result.name}", "", f"- Model: {result.model}", ""]
    lines += ["| Measure | Value |", "|---|---|"]
    lines += [f"| {measure} | {value} |" for measure, value in rows]
    return "\n".join(lines) + "\n"


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _folder_size(folder: Path) -> int:
    return sum(path.stat().st_size for path in folder.rglob("*") if path.is_file())


def main(argv: Sequence[str] | None = None) -> None:
    args_list = list(sys.argv[1:] if argv is None else argv)
    if args_list[:1] == [CHILD_FLAG]:
        run_child(args_list[1:])
        return
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--corpus", type=Path, default=ROOT / "tests/fixtures/corpus")
    parser.add_argument("--queries", type=Path, nargs="*", default=list(DEFAULT_QUERIES))
    parser.add_argument("--name", required=True)
    args = parser.parse_args(args_list)

    from deepsearch.core.config import load_settings

    queries = read_queries(args.queries)
    with fresh_app_folder(args.corpus) as (work, corpus):
        settings = load_settings()
        result = Result(name=args.name, model=settings.models.embedder)
        result.files = sum(1 for path in corpus.rglob("*") if path.is_file())
        result.corpus_mb = _mb(_folder_size(corpus))

        index_through_service(result, queries)
        minutes = result.index_seconds / 60
        result.files_per_minute = round(result.files / minutes, 1) if minutes else 0.0
        result.mb_per_minute = round(result.corpus_mb / minutes, 2) if minutes else 0.0
        result.index_mb = _mb(_folder_size(Path(os.environ["DEEPSEARCH_HOME"])))

        result.cold_start_seconds = cold_start_seconds(queries[0])
        result.check_unchanged = index_in_child(corpus, work)
        edit_one_file(corpus)
        result.one_file_update = index_in_child(corpus, work)

    OUT.mkdir(exist_ok=True)
    table = markdown(result)
    (OUT / f"indexing-{args.name}.md").write_text(table, encoding="utf-8")
    data = {**asdict(result), "p95_ratio": round(result.p95_ratio, 2)}
    (OUT / f"indexing-{args.name}.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    sys.stdout.write(table)


if __name__ == "__main__":
    main()
