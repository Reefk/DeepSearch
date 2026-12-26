"""The released Windows app's speed, as a user sees it (ROADMAP Phase 14, "Performance").

``bench_indexing.py`` measures the service; this one starts the packaged app itself, window
included, on a temporary index of made-up files (the test corpus and photos). Each round:

1. **First start**, on an empty index, and the **first indexing**, which the app starts by itself:
   until every file is found by its words, and until everything is done (photos and the text in
   pictures too), with searches sent the whole time.
2. **A second start** on that index: until the window shows, and the first search.
3. **Searches:** each test question once, over all files and over photos only.
4. **A new file:** from saving it until a search finds it (3 s of that is ``index.settle_seconds``).

Run it on a plugged-in PC that nobody uses meanwhile, with DeepSearch closed:

    uv run python scripts/bench_app.py --program <the unpacked zip>/app --name release

The app's window opens during the test. The real index, settings and shortcuts aren't touched:
the app gets a folder of its own, marked as if its shortcuts were already made. Writes
bench/app-<name>.json and .md (ignored by git); query texts are never written or printed.
"""

import argparse
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path

from bench_indexing import (
    ROOT,
    Latency,
    _free_port,
    _mb,
    descendants,
    latency,
    memory_of,
    read_queries,
)

CORPUS = ROOT / "tests/fixtures/corpus"
PHOTOS = ROOT / "tests/fixtures/images/photos"
TEXT_QUERIES = (ROOT / "eval/queries/fixture-en.jsonl", ROOT / "eval/queries/fixture-he.jsonl")
PHOTO_QUERIES = (ROOT / "eval/queries/images-en.jsonl", ROOT / "eval/queries/images-he.jsonl")
PHOTO_TYPES = ["jpg", "jpeg", "png", "webp", "heic", "heif"]
START_SECONDS = 120
INDEXING_SECONDS = 1800
NEW_FILE_WORD = "quokkazephyr"


@dataclass
class Round:
    first_start_s: float = 0.0
    words_ready_s: float = 0.0
    indexing_s: float = 0.0
    while_indexing: Latency = field(default_factory=Latency)
    worker_mb: float = 0.0
    start_s: float = 0.0
    first_search_ms: float = 0.0
    all_files: Latency = field(default_factory=Latency)
    photos: Latency = field(default_factory=Latency)
    app_mb: float = 0.0
    new_file_s: float = 0.0


def summary(rounds: Sequence[Round]) -> list[tuple[str, str]]:
    """The middle round of each number, and the lowest and highest."""

    def seconds(name: str) -> str:
        values = [float(getattr(one, name)) for one in rounds]
        return f"{statistics.median(values):.1f} s ({min(values):.1f}-{max(values):.1f})"

    def searches(name: str) -> str:
        found: list[Latency] = [getattr(one, name) for one in rounds]
        p50 = statistics.median(one.p50_ms for one in found)
        p95 = [one.p95_ms for one in found]
        return (
            f"p50 {p50:.0f} ms, p95 {statistics.median(p95):.0f} ms ({min(p95):.0f}-{max(p95):.0f})"
        )

    first = [one.first_search_ms for one in rounds]
    return [
        ("First start, until the window shows", seconds("first_start_s")),
        ("Later starts, until the window shows", seconds("start_s")),
        (
            "First search after a start",
            f"{statistics.median(first):.0f} ms ({min(first):.0f}-{max(first):.0f})",
        ),
        ("Search, all files", searches("all_files")),
        ("Search, photos only", searches("photos")),
        ("Search while indexing", searches("while_indexing")),
        ("First indexing, all files found by their words", seconds("words_ready_s")),
        ("First indexing, everything done", seconds("indexing_s")),
        ("A new file, until a search finds it", seconds("new_file_s")),
        ("Memory, app", f"{max(one.app_mb for one in rounds):.0f} MB"),
        ("Memory, indexing worker", f"{max(one.worker_mb for one in rounds):.0f} MB"),
    ]


class App:
    """The packaged app, started as its shortcut does (``pythonw -m deepsearch app``)."""

    def __init__(self, program: Path, home: Path, port: int) -> None:
        self.home, self.port = home, port
        self._service = home / "service.json"
        self._service.unlink(missing_ok=True)
        environ = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "VIRTUAL_"))}
        environ |= {
            "DEEPSEARCH_HOME": str(home),
            "DEEPSEARCH_CONFIG": str(home / "config.yaml"),
        }
        self._started = time.perf_counter()
        command = [str(program / "pythonw.exe"), "-m", "deepsearch", "app"]
        self.process = subprocess.Popen(command, env=environ, cwd=home)
        self.token = ""

    def wait_for_window(self) -> float:
        """Seconds from the start until the search window is on the screen."""
        deadline = self._started + START_SECONDS
        while time.perf_counter() < deadline:
            if self.process.poll() is not None:
                raise RuntimeError("the app stopped before its window showed")
            if self._service.is_file() and window_shown(self.process.pid):
                seconds = time.perf_counter() - self._started
                self.token = str(json.loads(self._service.read_text(encoding="utf-8"))["token"])
                return seconds
            time.sleep(0.02)
        raise TimeoutError("the app's window didn't show in time")

    def call(self, path: str, body: object = None) -> dict[str, object]:
        from deepsearch.api.security import TOKEN_HEADER

        data = None if body is None else json.dumps(body).encode("utf-8")
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data)
        request.add_header(TOKEN_HEADER, self.token)
        request.add_header("Content-Type", "application/json")
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.loads(response.read().decode("utf-8"))

    def search(self, query: str, types: Sequence[str] = (), mode: str | None = None) -> int:
        """How many files a search finds, as many as the page asks for."""
        body = {"query": query, "top": 50, "types": list(types), "mode": mode}
        try:
            return len(self.call("/api/search", body)["results"])  # type: ignore[arg-type]
        except urllib.error.HTTPError as exc:
            if exc.code == 409:  # nothing indexed yet
                return 0
            raise

    def timed(self, query: str, types: Sequence[str] = ()) -> tuple[float, int]:
        started = time.perf_counter()
        found = self.search(query, types)
        return (time.perf_counter() - started) * 1000, found

    def indexing(self) -> dict[str, object]:
        state = self.call("/api/status").get("indexing")
        return state if isinstance(state, dict) else {}

    def close(self) -> None:
        from deepsearch.desktop.instance import close_running

        if not close_running(self.home):
            self.process.kill()
        self.process.wait(timeout=30)


def window_shown(pid: int) -> bool:
    """Whether the search window itself (titled "DeepSearch", at least its smallest size, and not
    the start screen, which is smaller) is visible."""
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes

    from deepsearch.desktop.app import APP_NAME, MIN_SIZE

    user32 = ctypes.WinDLL("user32")
    shown: list[bool] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def look(hwnd: int, _: int) -> bool:
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(wintypes.HWND(hwnd)):
            title = ctypes.create_unicode_buffer(64)
            user32.GetWindowTextW(wintypes.HWND(hwnd), title, 64)
            box = wintypes.RECT()
            user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(box))
            large = box.right - box.left >= MIN_SIZE[0] and box.bottom - box.top >= MIN_SIZE[1]
            if title.value == APP_NAME and large:
                shown.append(True)
        return True

    user32.EnumWindows(look, 0)
    return bool(shown)


def first_indexing(app: App, files: int, queries: Sequence[str], result: Round) -> None:
    """The run the app starts by itself, timed from the window showing."""
    started, last_poll, asked = time.perf_counter(), 0.0, 0
    busy: list[tuple[float, int]] = []
    seen = False
    while (now := time.perf_counter()) - started < INDEXING_SECONDS:
        if now - last_poll > 0.5:
            last_poll, state = now, app.indexing()
            running = state.get("state")
            seen = seen or running == "running"
            if not result.words_ready_s and int(str(state.get("read", 0))) >= files:
                result.words_ready_s = now - started
            if running in ("done", "failed", "stopped"):
                break
            result.worker_mb = max(
                result.worker_mb, _mb(max(map(memory_of, descendants(app.process.pid)), default=0))
            )
        if seen:
            busy.append(app.timed(queries[asked % len(queries)]))
            asked += 1
        time.sleep(0.25)  # a person searching, not a load test
    else:
        raise TimeoutError("the first indexing didn't end in time")
    if running != "done":
        raise RuntimeError(f"indexing ended as {running!r}")
    result.indexing_s = time.perf_counter() - started
    result.while_indexing = latency(busy)


def new_file(app: App, corpus: Path) -> float:
    started = time.perf_counter()
    text = f"A note about the {NEW_FILE_WORD} meeting.\n"
    (corpus / "bench-new-note.txt").write_text(text, encoding="utf-8")
    while time.perf_counter() - started < START_SECONDS:
        if app.search(NEW_FILE_WORD, mode="lexical"):
            return time.perf_counter() - started
        time.sleep(0.1)
    raise TimeoutError("the new file wasn't found in time")


def one_round(program: Path, work: Path, text: Sequence[str], photos: Sequence[str]) -> Round:
    from deepsearch.desktop import shortcut

    corpus, home = work / "files", work / "home"
    shutil.copytree(CORPUS, corpus / "documents")
    shutil.copytree(PHOTOS, corpus / "photos")
    home.mkdir()
    port = _free_port()
    (home / "config.yaml").write_text(
        f"index:\n  roots:\n    - {json.dumps(str(corpus))}\n"
        f"service:\n  port: {port}\ndesktop:\n  start_banner: false\n",
        encoding="utf-8",
    )
    # As if this copy's shortcuts were made already: else it would replace the user's own.
    shortcut.write_icon(home)
    (home / shortcut.MADE_FOR).write_text(f"{program}\n", encoding="utf-8")
    files = sum(1 for path in corpus.rglob("*") if path.is_file())

    result = Round()
    app = App(program, home, port)
    try:
        result.first_start_s = app.wait_for_window()
        first_indexing(app, files, text, result)
    finally:
        app.close()
    app = App(program, home, port)
    try:
        result.start_s = app.wait_for_window()
        result.first_search_ms = app.timed(text[0])[0]
        result.all_files = latency([app.timed(query) for query in text[1:]])
        app.timed(photos[0], PHOTO_TYPES)
        result.photos = latency([app.timed(query, PHOTO_TYPES) for query in photos[1:]])
        result.app_mb = _mb(memory_of(app.process.pid))
        result.new_file_s = new_file(app, corpus)
    finally:
        app.close()
    return result


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--program", type=Path, required=True, help="the folder with pythonw.exe")
    parser.add_argument("--name", required=True)
    parser.add_argument("--rounds", type=int, default=3)
    args = parser.parse_args(argv)

    from deepsearch.core.priority import full_speed

    full_speed()  # else Windows may slow this script, and its times with it
    program = args.program.resolve()
    text, photos = read_queries(TEXT_QUERIES), read_queries(PHOTO_QUERIES)
    rounds: list[Round] = []
    for number in range(args.rounds):
        with tempfile.TemporaryDirectory(prefix="bench-app-", ignore_cleanup_errors=True) as work:
            rounds.append(one_round(program, Path(work), text, photos))
        sys.stdout.write(f"Round {number + 1}: {json.dumps(asdict(rounds[-1]))}\n")
        sys.stdout.flush()
    out = ROOT / "bench"
    out.mkdir(exist_ok=True)
    rows = [f"| {what} | {value} |" for what, value in summary(rounds)]
    table = "\n".join([f"# App: {args.name}", "", "| Measure | Value |", "|---|---|", *rows, ""])
    (out / f"app-{args.name}.md").write_text(table, encoding="utf-8")
    data = [asdict(one) for one in rounds]
    (out / f"app-{args.name}.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    sys.stdout.write(table)


if __name__ == "__main__":
    main()
