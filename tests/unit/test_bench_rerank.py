"""The reranker speed benchmark's pure parts (scripts/bench_rerank.py); timing needs real models."""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).parents[2] / "scripts" / "bench_rerank.py"


@pytest.fixture(scope="module")
def bench() -> ModuleType:
    spec = importlib.util.spec_from_file_location("bench_rerank", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["bench_rerank"] = module
    spec.loader.exec_module(module)
    return module


def test_passages_take_turns_between_languages_and_are_long(
    bench: ModuleType, tmp_path: Path
) -> None:
    (tmp_path / "en").mkdir()
    (tmp_path / "he").mkdir()
    (tmp_path / "en" / "a.txt").write_text("tomato soup", encoding="utf-8")
    (tmp_path / "he" / "b.md").write_text("מרק עגבניות", encoding="utf-8")
    (tmp_path / "he" / "c.pdf").write_bytes(b"%PDF")  # not read

    texts = bench.passages(5, tmp_path)

    assert len(texts) == 5
    assert texts[0].startswith("tomato") and texts[1].startswith("מרק")
    assert texts[2] == texts[0]  # repeated to fill the count
    assert all(len(text) > 4000 for text in texts)


def test_rounds_are_merged_by_their_median(bench: ModuleType) -> None:
    def run(p50: float, load: float) -> dict[str, object]:
        row = {"tokens": 128, "files": 10, "pairs": 20, "p50_ms": p50, "p95_ms": p50 * 2}
        return {"model": "m", "params_m": 100, "load_s": load, "rows": [row]}

    merged = bench.median_rounds([run(100, 1), run(300, 3), run(200, 2)])

    assert merged["load_s"] == 2 and merged["rounds"] == 3
    assert (merged["rows"][0]["p50_ms"], merged["rows"][0]["p95_ms"]) == (200, 400)


def test_the_table_marks_what_fits_the_budget(bench: ModuleType) -> None:
    rows = [
        {"tokens": 128, "files": files, "pairs": files * 2, "p50_ms": ms / 2, "p95_ms": ms}
        for files, ms in ((10, 400), (20, 900), (30, 1500))
    ]
    text = bench.to_markdown([{"model": "m", "params_m": 118, "rows": rows}], "test cpu")

    line = next(line for line in text.splitlines() if line.startswith("| m |"))
    assert line == "| m | 118M | 128 | **200 / 400 ms** | **450 / 900 ms** | 750 / 1500 ms |"
