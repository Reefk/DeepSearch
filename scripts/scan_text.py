"""Count-only scan (ROADMAP task 14): how much text real folders hold, without running the model.

It finds files with the same rules as ``deepsearch index`` (types, excluded folders, sensitive
names, size limit), reads their text with the same extractors and cuts it into chunks with the same
chunker and the model's own tokenizer. Then it reports, as numbers only:

* files, text and chunks: what a first indexing would have to embed;
* the time that takes at measured speeds (``--speed``), and the size of the vectors on disk;
* how much sits in duplicate files (same content in several places: ADR-006 shares them);
* how much sits in long files, and what a cap of 48 / 100 / 200 chunks per file would save
  (the "Long files" task).

**Private by design:** no file name, path or text is printed or saved, only counts. The output is
bench/scan.json (bench/ is ignored by git).

    uv run python scripts/scan_text.py "C:/Users/me/Downloads" "C:/Users/me/Desktop/work"

Speeds are chunks per second on full-size chunks; real chunks are often shorter, so the time is
also given for the token count ("full-chunk equivalents"), which is the closer guess.
"""

import argparse
import json
import sys
import time
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from bench_models import OUT

from deepsearch.core.config import ChunkingSettings, IndexSettings
from deepsearch.ingest.extract import extract
from deepsearch.ingest.pipeline import _sha256  # pyright: ignore[reportPrivateUsage]
from deepsearch.ingest.scanner import ScanRules, SkipReason, scan
from deepsearch.models.registry import get_model
from deepsearch.text.chunker import chunk_segments

MODEL = "Snowflake/snowflake-arctic-embed-l-v2.0"  # its tokenizer decides the chunks
CAPS = (48, 100, 200)
VECTOR_BYTES = 512  # 512 numbers x 1 byte: the default vector format (ADR-011 amendment)
DEFAULT_SPEEDS = [
    "arctic-l PyTorch, dev laptop 2026-12-10=0.31",
    "arctic-l PyTorch, dev laptop 2026-12-09=0.87",
    "arctic-l ONNX int8, dev laptop 2026-12-10=0.55",
]


@dataclass(slots=True)
class FileCount:
    ext: str
    chunks: int
    tokens: int
    text_bytes: int
    content_hash: str


@dataclass(slots=True)
class Scan:
    files: list[FileCount] = field(default_factory=list[FileCount])
    empty: Counter[str] = field(default_factory=Counter[str])
    """Files with no text, by type (e.g. scanned PDFs)."""
    failed: Counter[str] = field(default_factory=Counter[str])
    """Files that couldn't be read, by kind of error."""
    skipped: Counter[SkipReason] = field(default_factory=Counter[SkipReason])
    seconds: float = 0.0


def summarize(found: Scan, *, speeds: dict[str, float], tokens_per_chunk: int) -> dict[str, Any]:
    """Everything the report shows, from the per-file counts (numbers only)."""
    files = found.files
    chunks = sum(f.chunks for f in files)
    tokens = sum(f.tokens for f in files)
    by_type: dict[str, dict[str, float]] = {}
    for f in files:
        row = by_type.setdefault(f.ext, {"files": 0, "chunks": 0, "text_mb": 0.0})
        row["files"] += 1
        row["chunks"] += f.chunks
        row["text_mb"] += f.text_bytes / 1e6
    for row in by_type.values():
        row["text_mb"] = round(row["text_mb"], 1)

    seen: set[str] = set()
    duplicate_files = duplicate_chunks = 0
    for f in files:
        if f.content_hash in seen:  # every copy after the first
            duplicate_files += 1
            duplicate_chunks += f.chunks
        seen.add(f.content_hash)

    caps = {
        str(cap): {
            "files_over": sum(1 for f in files if f.chunks > cap),
            "chunks_in_them": sum(f.chunks for f in files if f.chunks > cap),
            "chunks_saved": sum(max(0, f.chunks - cap) for f in files),
        }
        for cap in CAPS
    }
    equivalents = tokens / tokens_per_chunk  # in full-size chunks
    hours = {
        label: {
            "every_chunk_full_size": round(chunks / speed / 3600, 1),
            "by_tokens": round(equivalents / speed / 3600, 1),
        }
        for label, speed in speeds.items()
    }
    return {
        "files_with_text": len(files),
        "files_without_text": dict(found.empty),
        "files_failed": dict(found.failed),
        "skipped": {str(reason): count for reason, count in found.skipped.items()},
        "by_type": by_type,
        "chunks": chunks,
        "tokens": tokens,
        "full_chunk_equivalents": round(equivalents),
        "text_mb": round(sum(f.text_bytes for f in files) / 1e6, 1),
        "vectors_mb": round(chunks * VECTOR_BYTES / 1e6, 1),
        "duplicates": {"files": duplicate_files, "chunks": duplicate_chunks},
        "caps": caps,
        "largest_files_chunks": sorted((f.chunks for f in files), reverse=True)[:10],
        "hours_to_index": hours,
        "scan_seconds": round(found.seconds),
    }


def parse_speeds(texts: Sequence[str]) -> dict[str, float]:
    speeds: dict[str, float] = {}
    for text in texts:
        label, equals, number = text.rpartition("=")
        if not equals or not label:
            raise ValueError(f"{text!r}: write <label>=<chunks per second>")
        speed = float(number)
        if speed <= 0:
            raise ValueError(f"{text!r}: the speed must be above 0")
        speeds[label] = speed
    return speeds


def run_scan(roots: Sequence[Path], chunking: ChunkingSettings) -> Scan:
    from transformers import AutoTokenizer

    spec = get_model(MODEL)
    tokenizer = AutoTokenizer.from_pretrained(
        spec.name, revision=spec.revision, local_files_only=True
    )

    def count_tokens(text: str) -> int:
        return len(tokenizer(text, add_special_tokens=False, verbose=False)["input_ids"])

    found = Scan()
    start = time.perf_counter()
    rules = ScanRules.from_settings(IndexSettings())
    for number, file in enumerate(scan(roots, rules, found.skipped), start=1):
        if number % 200 == 0:
            sys.stderr.write(f"{number} files, {sum(f.chunks for f in found.files)} chunks\n")
        try:
            chunks = chunk_segments(
                extract(file.path),
                count_tokens,
                max_tokens=chunking.max_tokens,
                overlap_tokens=chunking.overlap_tokens,
            )
            content_hash = _sha256(file.path)
        except Exception as exc:  # a damaged file: counted by kind of error, never by name
            found.failed[type(exc).__name__] += 1
            continue
        if not chunks:
            found.empty[file.ext] += 1
            continue
        found.files.append(
            FileCount(
                ext=file.ext,
                chunks=len(chunks),
                tokens=sum(chunk.tokens for chunk in chunks),
                text_bytes=sum(len(chunk.text.encode("utf-8")) for chunk in chunks),
                content_hash=content_hash,
            )
        )
    found.seconds = time.perf_counter() - start
    return found


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("roots", nargs="+", type=Path, help="folders to scan")
    parser.add_argument(
        "--speed",
        nargs="*",
        default=DEFAULT_SPEEDS,
        help="<label>=<chunks per second> on full-size chunks",
    )
    args = parser.parse_args(argv)

    chunking = ChunkingSettings()
    speeds = parse_speeds(args.speed)
    found = run_scan(args.roots, chunking)
    summary = summarize(found, speeds=speeds, tokens_per_chunk=chunking.max_tokens)
    OUT.mkdir(exist_ok=True)
    (OUT / "scan.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    sys.stdout.write(json.dumps(summary, indent=2) + "\n")


if __name__ == "__main__":
    main()
