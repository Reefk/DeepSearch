"""Reranker speed on one machine (Phase 8, step 4 of the plan): how long re-reading the best
results takes, per model, passage length and number of files.

The owner's budget (2026-12-17): the fast results stay within 150 ms; the reranked order must
follow within **1 s (p95)**. A search re-reads ``K`` files with ``per_file`` passages each, so one
search scores ``K x per_file`` pairs (query + passage) in one call. This script times that call:

* for each model (default: the five candidates with an ONNX file);
* passages cut to 128, 256 and 512 tokens of the model's own tokenizer (query included), the
  slowest case for that length: every pair is full;
* ``K`` = 10, 20 and 30 files, 2 passages each;
* over a few made-up queries in English and Hebrew, each timed ``--repeats`` times after a warm-up.

A laptop's speed changes from one day to the next (power mode, heat), so models are only compared
within one run: they take turns, every round runs each model once in a fresh process (one model's
memory and threads don't slow the next), and the table shows the median of the rounds. Quality is
not measured here: ``deepsearch eval`` with a ``rerank:`` config does that, on the real indexes.

The passages are cut from the public test corpus (tests/fixtures/corpus), never the owner's files.
Missing models are downloaded (about 1.5 GB for the defaults). Run it from the repository root:

    uv run python scripts/bench_rerank.py
    uv run python scripts/bench_rerank.py --rounds 1 \
        --models cross-encoder/mmarco-mMiniLMv2-L12-H384-v1

Writes bench/rerank.json and bench/rerank.md (bench/ is ignored by git).
"""

import argparse
import json
import os
import platform
import statistics
import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
CORPUS = REPO / "tests" / "fixtures" / "corpus"
OUT = REPO / "bench"
DEFAULT_MODELS = (
    "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1",
    "syntriq/lupe-multilingual-reranker-small",
    "Horizon-Labs/multilingual-reranker-small",
    "onnx-community/gte-multilingual-reranker-base",
    "Horizon-Labs/multilingual-reranker-base",
)
LENGTHS = (128, 256, 512)
FILES = (10, 20, 30)
PER_FILE = 2
BUDGET_MS = 1000
"""The owner's limit for the reranked order to arrive (p95)."""
QUERIES = (
    "how do I renew my passport",
    "invoice for the November order",
    "איך מחדשים דרכון",
    "סיכום הפגישה עם הספק",
)


def passages(count: int, corpus: Path = CORPUS) -> list[str]:
    """``count`` long texts from the public test corpus, English and Hebrew taking turns. Each is
    repeated until it is longer than 512 tokens' worth, so the model's cut sets its length."""
    by_lang: list[list[str]] = []
    for lang in ("en", "he"):
        texts = []
        for path in sorted((corpus / lang).rglob("*")):
            if path.suffix in {".txt", ".md"} and path.is_file():
                text = " ".join(path.read_text(encoding="utf-8", errors="replace").split())
                if text:
                    texts.append(" ".join([text] * (1 + 4000 // len(text))))
        by_lang.append(texts)
    mixed = [text for pair in zip(*by_lang, strict=False) for text in pair]
    if not mixed:
        raise ValueError(f"no .txt or .md files under {corpus}")
    return [mixed[i % len(mixed)] for i in range(count)]


def percentile(values: Sequence[float], q: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * q / 100
    low = int(position)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def measure(
    model_name: str,
    repeats: int,
    threads: int | None,
    *,
    lengths: Sequence[int] = LENGTHS,
    files_list: Sequence[int] = FILES,
    per_file: int = PER_FILE,
) -> dict[str, Any]:
    """In this process: load one model, then time every length x files combination."""
    from deepsearch.models.reranker import OnnxReranker, download_reranker, get_reranker

    spec = get_reranker(model_name)
    download_reranker(model_name)
    start = time.perf_counter()
    model = OnnxReranker.load(spec, threads=threads)
    load_s = time.perf_counter() - start
    pool = passages(max(files_list) * per_file)
    rows: list[dict[str, Any]] = []
    for length in (n for n in lengths if n <= spec.max_tokens):
        cut = model.with_max_tokens(length)
        for files in files_list:
            batch = pool[: files * per_file]
            cut.score(QUERIES[0], batch)  # warm-up
            times: list[float] = []
            for _ in range(repeats):
                for query in QUERIES:
                    begin = time.perf_counter()
                    cut.score(query, batch)
                    times.append((time.perf_counter() - begin) * 1000)
            rows.append(
                {
                    "tokens": length,
                    "files": files,
                    "pairs": len(batch),
                    "p50_ms": round(statistics.median(times), 1),
                    "p95_ms": round(percentile(times, 95), 1),
                }
            )
    return {
        "model": model_name,
        "params_m": spec.params_millions,
        "load_s": round(load_s, 1),
        "per_file": per_file,
        "rows": rows,
    }


def median_rounds(rounds: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """One model's result over several rounds: each cell's median p50 and p95."""
    first = rounds[0]
    rows = []
    for index, row in enumerate(first["rows"]):
        cells = [one["rows"][index] for one in rounds]
        rows.append(
            {
                **row,
                "p50_ms": round(statistics.median(c["p50_ms"] for c in cells), 1),
                "p95_ms": round(statistics.median(c["p95_ms"] for c in cells), 1),
            }
        )
    load_s = round(statistics.median(one["load_s"] for one in rounds), 1)
    return {**first, "load_s": load_s, "rounds": len(rounds), "rows": rows}


def to_markdown(results: Sequence[dict[str, Any]], machine: str) -> str:
    files_list = sorted({row["files"] for result in results for row in result["rows"]})
    lengths = sorted({row["tokens"] for result in results for row in result["rows"]})
    per_file = results[0].get("per_file", PER_FILE) if results else PER_FILE
    lines = [
        f"# Reranker speed — {machine}",
        "",
        f"Time to score K files x {per_file} passages in one call, median of the rounds. "
        f"**Bold**: p95 within the {BUDGET_MS} ms budget.",
        "",
        "| Model | Params | Tokens | " + " | ".join(f"K={k} p50 / p95" for k in files_list) + " |",
        "|---|---|---|" + "---|" * len(files_list),
    ]
    for result in results:
        for length in lengths:
            cells = {row["files"]: row for row in result["rows"] if row["tokens"] == length}
            if not cells:
                continue
            shown = []
            for files in files_list:
                cell = cells[files]
                text = f"{cell['p50_ms']:.0f} / {cell['p95_ms']:.0f} ms"
                shown.append(f"**{text}**" if cell["p95_ms"] <= BUDGET_MS else text)
            name = f"{result['model']} | {result['params_m']}M | {length}"
            lines.append(f"| {name} | " + " | ".join(shown) + " |")
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Reranker speed on this machine (Phase 8).")
    parser.add_argument("--models", nargs="+", default=list(DEFAULT_MODELS))
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--threads", type=int, default=None, help="Default: half the cores.")
    parser.add_argument("--tokens", type=int, nargs="+", default=list(LENGTHS))
    parser.add_argument("--files", type=int, nargs="+", default=list(FILES))
    parser.add_argument("--per-file", type=int, default=PER_FILE)
    parser.add_argument("--worker", help=argparse.SUPPRESS)
    args = parser.parse_args()

    if args.worker:  # one model, in a fresh process
        result = measure(
            args.worker,
            args.repeats,
            args.threads,
            lengths=args.tokens,
            files_list=args.files,
            per_file=args.per_file,
        )
        sys.stdout.write(json.dumps(result) + "\n")
        return

    from deepsearch.core.config import half_the_cores

    threads = args.threads or half_the_cores()
    by_model: dict[str, list[dict[str, Any]]] = {name: [] for name in args.models}
    for number in range(1, args.rounds + 1):
        for name in args.models:
            sys.stderr.write(f"round {number}/{args.rounds}: {name}\n")
            sys.stderr.flush()
            command = [sys.executable, __file__, "--worker", name]
            command += ["--repeats", str(args.repeats), "--threads", str(threads)]
            command += ["--tokens", *map(str, args.tokens), "--files", *map(str, args.files)]
            command += ["--per-file", str(args.per_file)]
            done = subprocess.run(
                command,
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
                env={**os.environ, "PYTHONUTF8": "1"},
            )
            if done.returncode != 0:
                sys.stderr.write(done.stderr[-2000:] + "\n")
                continue
            by_model[name].append(json.loads(done.stdout.strip().splitlines()[-1]))
    results = [median_rounds(rounds) for rounds in by_model.values() if rounds]
    machine = f"{platform.processor() or platform.machine()}, {threads} threads"
    OUT.mkdir(exist_ok=True)
    report = {"machine": machine, "results": results}
    (OUT / "rerank.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    markdown = to_markdown(results, machine)
    (OUT / "rerank.md").write_text(markdown, encoding="utf-8")
    sys.stdout.buffer.write(markdown.encode("utf-8"))


if __name__ == "__main__":
    main()
