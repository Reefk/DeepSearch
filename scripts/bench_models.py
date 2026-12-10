"""First round of the embedding model comparison (ROADMAP Phase 2): what each candidate costs on
this computer.

For every model, in a fresh process (so one model's memory doesn't count for the next):

* **download**: seconds and size on disk (the model's folder in the Hugging Face cache);
* **load**: seconds to load it from disk, and the memory it takes;
* **indexing speed**: chunks per second on full-size chunks (each about ``--tokens`` tokens by
  the model's own tokenizer, cut from the test corpus), with the batch size indexing uses;
* **query time**: one query at a time, as search does it (p50 / p95);
* **quality on the test corpus**: ``deepsearch eval`` with the model. For reference only: the
  English test corpus is too easy to rank models (e5-small already scores nDCG@10 0.947); the
  ranking comes from the private corpus (task 11).

Run it from the repository root:

    uv run python scripts/bench_models.py                    # every model in the registry
    uv run python scripts/bench_models.py --models BAAI/bge-m3 Qwen/Qwen3-Embedding-0.6B

Writes bench/models.json and bench/models.md (bench/ is ignored by git). Models are downloaded
when missing (several GB in all).
"""

import argparse
import json
import os
import platform
import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from bench_vectors import memory_bytes

from deepsearch.core.config import ModelSettings, Settings, StorageSettings
from deepsearch.eval.metrics import percentile
from deepsearch.eval.queries import load_queries
from deepsearch.eval.report import safe_name
from deepsearch.eval.runner import run_eval
from deepsearch.models.embedder import Embedder, Passage
from deepsearch.models.registry import MODELS, ModelError, get_model
from deepsearch.models.sentence_transformer import SentenceTransformerEmbedder, download_model

REPO = Path(__file__).resolve().parents[1]
CORPUS = REPO / "tests" / "fixtures" / "corpus" / "en"
QUERIES = REPO / "eval" / "queries" / "fixture-en.jsonl"
OUT = REPO / "bench"


def hub_folder(name: str) -> Path:
    """Where the Hugging Face cache keeps a model's files."""
    from huggingface_hub.constants import HF_HUB_CACHE

    return Path(HF_HUB_CACHE) / ("models--" + name.replace("/", "--"))


def folder_bytes(folder: Path) -> int:
    """Size on disk. Where the system allows links, the cache's snapshot entries link to its
    blobs; elsewhere (often Windows) the files sit in the snapshots. Links aren't counted."""
    files = (path for path in folder.rglob("*") if path.is_file() and not path.is_symlink())
    return sum(path.stat().st_size for path in files)


def corpus_words(corpus: Path) -> list[str]:
    """The words of the corpus's UTF-8 text files (some test files are in other encodings on
    purpose; they are left out)."""
    texts: list[str] = []
    for path in sorted(path for path in corpus.rglob("*") if path.suffix in {".md", ".txt"}):
        try:
            texts.append(path.read_text(encoding="utf-8"))
        except UnicodeDecodeError:
            continue
    return " ".join(texts).split()


def full_chunks(embedder: Embedder, words: Sequence[str], count: int, tokens: int) -> list[str]:
    """``count`` texts of at least ``tokens`` tokens each (by the model's tokenizer), taken from
    ``words`` in order and starting again from the beginning when they run out."""
    if embedder.count_tokens(" ".join(words)) < tokens:
        raise ValueError(f"the corpus has fewer than {tokens} tokens")
    chunks: list[str] = []
    start = 0
    while len(chunks) < count:
        end = start + 1
        while end < len(words) and embedder.count_tokens(" ".join(words[start:end])) < tokens:
            end += 1
        if embedder.count_tokens(" ".join(words[start:end])) < tokens:
            start = 0  # too little text left: wrap around
            continue
        chunks.append(" ".join(words[start:end]))
        start = end
    return chunks


def measure(name: str, *, chunks: int, tokens: int, queries: int) -> dict[str, Any]:
    """Everything for one model. Runs in its own process (``--one``)."""
    spec = get_model(name)
    result: dict[str, Any] = {"model": name, "dims": spec.dims, "license": spec.license}
    before = memory_bytes()

    start = time.perf_counter()
    try:
        embedder = SentenceTransformerEmbedder.load(spec, dims=spec.dims, device="cpu")
        result["download_s"] = 0.0
    except ModelError:
        download_model(spec)
        result["download_s"] = round(time.perf_counter() - start, 1)
        start = time.perf_counter()
        embedder = SentenceTransformerEmbedder.load(spec, dims=spec.dims, device="cpu")
    result["load_s"] = round(time.perf_counter() - start, 2)
    result["disk_mb"] = round(folder_bytes(hub_folder(name)) / 1e6)
    result["memory_mb"] = round((memory_bytes() - before) / 1e6)

    texts = full_chunks(embedder, corpus_words(CORPUS), chunks, tokens)
    embedder.embed_documents([Passage(texts[0])])  # warm up
    start = time.perf_counter()
    embedder.embed_documents([Passage(text) for text in texts])
    result["chunks_per_s"] = round(len(texts) / (time.perf_counter() - start), 2)
    result["memory_indexing_mb"] = round((memory_bytes() - before) / 1e6)

    asked = [query.query for query in load_queries(QUERIES)][:queries]
    times: list[float] = []
    for query in asked:
        start = time.perf_counter()
        embedder.embed_queries([query])
        times.append((time.perf_counter() - start) * 1000)
    result["query_p50_ms"] = round(percentile(times, 50), 1)
    result["query_p95_ms"] = round(percentile(times, 95), 1)

    cache = OUT / "models-cache" / safe_name(name)
    settings = Settings(
        models=ModelSettings(embedder=name, device="cpu"),
        storage=StorageSettings(db_path=cache / "index.db", vectors_path=cache / "vectors.index"),
    )
    evaluated = run_eval(
        load_queries(QUERIES, corpus=CORPUS),
        corpus=CORPUS,
        embedder=embedder,
        settings=settings,
        name=name,
        queries_file=QUERIES.name,
    )
    result["ndcg_10"] = evaluated.overall.ndcg_10
    result["recall_10"] = evaluated.overall.recall_10
    result["test_corpus_chunks"] = evaluated.index.chunks
    return result


def run_one_process(name: str, args: argparse.Namespace) -> dict[str, Any]:
    command = [
        sys.executable,
        str(Path(__file__).resolve()),
        "--one",
        name,
        "--chunks",
        str(args.chunks),
        "--tokens",
        str(args.tokens),
        "--queries",
        str(args.queries),
    ]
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
        return {"model": name, "error": lines[-1] if lines else f"exit {finished.returncode}"}
    return json.loads(finished.stdout.strip().splitlines()[-1])


def markdown(machine: str, rows: Sequence[dict[str, Any]], tokens: int) -> str:
    lines = [
        f"Machine: {machine}. Indexing speed on chunks of {tokens} tokens; quality on the "
        "English test corpus (reference only).",
        "",
        "| Model | Dims | Download MB | Load s | Memory MB | Memory indexing MB | Chunks/s "
        "| Query p50 / p95 ms | nDCG@10 | Recall@10 |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for row in rows:
        if "error" in row:
            error = str(row["error"]).replace("|", "\\|")
            lines.append(f"| {row['model']} | failed: {error} | | | | | | | | |")
            continue
        lines.append(
            f"| {row['model']} | {row['dims']} | {row['disk_mb']} | {row['load_s']} "
            f"| {row['memory_mb']} | {row['memory_indexing_mb']} | {row['chunks_per_s']} "
            f"| {row['query_p50_ms']} / {row['query_p95_ms']} "
            f"| {row['ndcg_10']:.3f} | {row['recall_10']:.3f} |"
        )
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--models", nargs="*", default=list(MODELS), help="default: all")
    parser.add_argument("--chunks", type=int, default=64, help="full-size chunks to embed")
    parser.add_argument("--tokens", type=int, default=400, help="tokens per chunk")
    parser.add_argument("--queries", type=int, default=30, help="queries to time")
    parser.add_argument("--one", help=argparse.SUPPRESS)  # one model, in this process
    args = parser.parse_args(argv)

    if args.one:
        result = measure(args.one, chunks=args.chunks, tokens=args.tokens, queries=args.queries)
        sys.stdout.write(json.dumps(result) + "\n")
        return

    machine = f"{platform.platform()}, {platform.processor() or platform.machine()}"
    rows: list[dict[str, Any]] = []
    OUT.mkdir(exist_ok=True)
    for name in args.models:
        sys.stderr.write(f"{name} ...\n")
        rows.append(run_one_process(name, args))
        sys.stderr.write(f"  {rows[-1]}\n")
        (OUT / "models.json").write_text(
            json.dumps({"machine": machine, "rows": rows}, indent=2), encoding="utf-8"
        )
        (OUT / "models.md").write_text(markdown(machine, rows, args.tokens), encoding="utf-8")


if __name__ == "__main__":
    main()
