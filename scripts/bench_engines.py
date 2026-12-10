"""Indexing speed of model + engine variants on one machine (ROADMAP task 14, "runs on ordinary
PCs"): PyTorch against ONNX Runtime, 32-bit against int8, arctic-l against arctic-m.

A laptop's speed changes from one day to the next (power mode, heat): on the dev laptop arctic-l
gave 0.87 chunks/s one day and 0.32 the next, measured the same way. So the variants are only
compared within one run, and they take turns: every round runs each variant once, each in a fresh
process (so one model's memory and threads don't slow the next), and the table shows the median
of the rounds.

Every variant embeds the same full-size chunks (``--tokens`` tokens each by the model's own
tokenizer, cut from the English test corpus), with the batch size indexing uses. Quality is not
measured here: it needs a full index of the private corpus (``deepsearch eval``).

Run it from the repository root (the ONNX variants need ``uv sync --extra onnx``):

    uv run python scripts/bench_engines.py
    uv run python scripts/bench_engines.py --rounds 5 --threads 6

A variant is ``<model>:torch`` or ``<model>:<onnx file in the model's repository>``. Missing
models are downloaded (several GB for the defaults). Writes bench/engines.json and
bench/engines.md (bench/ is ignored by git); the GitHub workflow bench-engines.yml runs it on
GitHub's machines, another kind of CPU.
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
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from bench_models import CORPUS, OUT, corpus_words, full_chunks

from deepsearch.models.embedder import Embedder, Passage
from deepsearch.models.onnx import OnnxEmbedder, download_onnx_model
from deepsearch.models.registry import ModelError, get_model
from deepsearch.models.sentence_transformer import SentenceTransformerEmbedder, download_model

ARCTIC_L = "Snowflake/snowflake-arctic-embed-l-v2.0"
ARCTIC_M = "Snowflake/snowflake-arctic-embed-m-v2.0"
DEFAULT_VARIANTS = [
    f"{ARCTIC_L}:torch",  # today's default: the reference
    f"{ARCTIC_L}:onnx/model_int8.onnx",
    f"{ARCTIC_M}:onnx/model.onnx",
    f"{ARCTIC_M}:onnx/model_int8.onnx",
]


@dataclass(frozen=True, slots=True)
class Variant:
    model: str
    engine: str
    """``torch``, or the ONNX file in the model's repository."""

    @classmethod
    def parse(cls, text: str) -> "Variant":
        model, colon, engine = text.rpartition(":")
        if not colon or not model or not engine:
            raise ValueError(f"{text!r}: write <model>:torch or <model>:<onnx file>")
        if engine != "torch" and not engine.endswith(".onnx"):
            raise ValueError(f"{text!r}: the engine is torch or a .onnx file")
        get_model(model)  # an unknown model fails here, before any work
        return cls(model, engine)

    @property
    def label(self) -> str:
        short = self.model.split("/")[-1]
        return f"{short}, PyTorch" if self.engine == "torch" else f"{short}, ONNX {self.engine}"


def load(variant: Variant, threads: int | None) -> Embedder:
    """The variant's model from the local cache, downloaded first if it isn't there."""
    spec = get_model(variant.model)
    dims = spec.dims  # the full size: cutting is free, and the network's work is the same
    if variant.engine == "torch":
        try:
            return SentenceTransformerEmbedder.load(spec, dims=dims, device="cpu", threads=threads)
        except ModelError:
            download_model(spec)
            return SentenceTransformerEmbedder.load(spec, dims=dims, device="cpu", threads=threads)
    try:
        return OnnxEmbedder.load(spec, onnx_file=variant.engine, dims=dims, threads=threads)
    except ModelError:
        download_onnx_model(spec, variant.engine)
        return OnnxEmbedder.load(spec, onnx_file=variant.engine, dims=dims, threads=threads)


def measure(variant: Variant, *, chunks: int, tokens: int, threads: int | None) -> dict[str, Any]:
    """One round of one variant. Runs in its own process (``--one``)."""
    start = time.perf_counter()
    embedder = load(variant, threads)
    load_s = time.perf_counter() - start
    texts = full_chunks(embedder, corpus_words(CORPUS), chunks, tokens)
    embedder.embed_documents([Passage(texts[0])])  # warm up
    start = time.perf_counter()
    embedder.embed_documents([Passage(text) for text in texts])
    return {"chunks_per_s": len(texts) / (time.perf_counter() - start), "load_s": load_s}


def run_one_process(variant: Variant, args: argparse.Namespace) -> dict[str, Any]:
    command = [
        sys.executable,
        str(Path(__file__).resolve()),
        "--one",
        f"{variant.model}:{variant.engine}",
        "--chunks",
        str(args.chunks),
        "--tokens",
        str(args.tokens),
    ]
    if args.threads is not None:
        command += ["--threads", str(args.threads)]
    finished = subprocess.run(
        command,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )
    if finished.returncode != 0:
        lines = finished.stderr.strip().splitlines()
        return {"error": lines[-1] if lines else f"exit {finished.returncode}"}
    return json.loads(finished.stdout.strip().splitlines()[-1])


def summarize(variant: Variant, rounds: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """The median of the rounds that worked, and their spread."""
    row: dict[str, Any] = {
        "variant": variant.label,
        "model": variant.model,
        "engine": variant.engine,
    }
    worked = [r for r in rounds if "error" not in r]
    if not worked:
        errors = [str(r["error"]) for r in rounds if "error" in r]
        return {**row, "error": errors[-1] if errors else "no rounds"}
    speeds = [float(r["chunks_per_s"]) for r in worked]
    return {
        **row,
        "chunks_per_s": round(statistics.median(speeds), 2),
        "slowest": round(min(speeds), 2),
        "fastest": round(max(speeds), 2),
        "rounds": len(speeds),
        "load_s": round(statistics.median(float(r["load_s"]) for r in worked), 1),
    }


def markdown(machine: str, rows: Sequence[dict[str, Any]], *, tokens: int, chunks: int) -> str:
    """The table; the first variant that worked is the reference for the "vs first" column."""
    reference = next((row["chunks_per_s"] for row in rows if "error" not in row), None)
    lines = [
        f"Machine: {machine}. {chunks} chunks of {tokens} tokens per round; the median of the "
        "rounds, each variant in turn.",
        "",
        "| Variant | Chunks/s | Slowest / fastest round | vs first | Load s |",
        "|---|---|---|---|---|",
    ]
    for row in rows:
        if "error" in row:
            error = str(row["error"]).replace("|", "\\|")
            lines.append(f"| {row['variant']} | failed: {error} | | | |")
            continue
        ratio = f"{row['chunks_per_s'] / reference:.2f}x" if reference else ""
        lines.append(
            f"| {row['variant']} | {row['chunks_per_s']} | {row['slowest']} / {row['fastest']} "
            f"| {ratio} | {row['load_s']} |"
        )
    return "\n".join(lines) + "\n"


def cpu_name() -> str:
    """The processor's marketing name where the system tells it, else what Python knows."""
    try:
        if sys.platform == "win32":
            import winreg

            key = r"HARDWARE\DESCRIPTION\System\CentralProcessor\0"
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as opened:
                return str(winreg.QueryValueEx(opened, "ProcessorNameString")[0]).strip()
        if sys.platform == "darwin":
            command = ["sysctl", "-n", "machdep.cpu.brand_string"]
            found = subprocess.run(command, capture_output=True, text=True, check=True)
            return found.stdout.strip()
        for line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    except (OSError, subprocess.CalledProcessError):
        pass
    return platform.processor() or platform.machine()


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--variants", nargs="*", default=DEFAULT_VARIANTS)
    parser.add_argument("--rounds", type=int, default=3, help="turns per variant")
    parser.add_argument("--chunks", type=int, default=32, help="chunks per round")
    parser.add_argument("--tokens", type=int, default=400, help="tokens per chunk")
    parser.add_argument("--threads", type=int, help="CPU threads (default: the library's choice)")
    parser.add_argument("--one", help=argparse.SUPPRESS)  # one round of one variant, here
    args = parser.parse_args(argv)

    if args.one:
        variant = Variant.parse(args.one)
        result = measure(variant, chunks=args.chunks, tokens=args.tokens, threads=args.threads)
        sys.stdout.write(json.dumps(result) + "\n")
        return

    variants = [Variant.parse(text) for text in args.variants]
    threads = "library default" if args.threads is None else str(args.threads)
    machine = f"{cpu_name()}, {os.cpu_count()} logical CPUs, {platform.system()}, threads {threads}"
    rounds: dict[Variant, list[dict[str, Any]]] = {variant: [] for variant in variants}
    OUT.mkdir(exist_ok=True)
    table = ""
    for turn in range(1, args.rounds + 1):
        for variant in variants:
            sys.stderr.write(f"round {turn}/{args.rounds}: {variant.label} ...\n")
            rounds[variant].append(run_one_process(variant, args))
            sys.stderr.write(f"  {rounds[variant][-1]}\n")
        rows = [summarize(variant, rounds[variant]) for variant in variants]
        (OUT / "engines.json").write_text(
            json.dumps({"machine": machine, "rows": rows}, indent=2), encoding="utf-8"
        )
        table = markdown(machine, rows, tokens=args.tokens, chunks=args.chunks)
        (OUT / "engines.md").write_text(table, encoding="utf-8")
    sys.stdout.write(table)


if __name__ == "__main__":
    main()
