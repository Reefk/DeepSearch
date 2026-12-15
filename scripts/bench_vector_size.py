"""Index size against search quality (ROADMAP Phase 2, task 13): how small can the vectors get?

The vectors of an index that is already built are read back, made smaller in each way below, and
searched with the evaluation queries. Nothing is embedded again but the queries, so a corpus that
took hours to index is measured in seconds.

Two ways to make a vector smaller, and their combinations:

* **Shorter (Matryoshka)**: keep the first ``d`` numbers and normalize again. Only models trained
  for it (arctic: 256) keep their quality; for others it is measured anyway, as a warning.
* **Fewer bytes per number**:
  * ``float16`` (2 bytes): what the index stores today;
  * ``int8`` (1 byte, plus one 4-byte scale per vector): each vector is divided by its largest
    number and rounded to -127..127, so no number moves by more than half a step;
  * ``binary`` (1 bit): only the sign of each number is kept. The query stays exact (float32) and
    is compared with the signs, which loses less than comparing signs with signs.

Files are ranked as search ranks them: a file scores as its best chunk; ties go by path. The
metrics are ``deepsearch eval``'s.

Run it from the repository root, on an index made by ``deepsearch eval`` or ``eval pool``:

    uv run python scripts/bench_vector_size.py --queries eval/private/queries/private.jsonl \
        --corpus eval/private/corpus --index eval/private/cache/arctic --name private-arctic

Writes bench/vector-size-<name>.json and .md (bench/ is ignored by git).
"""

import argparse
import json
import sqlite3
import sys
import time
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal

import numpy as np
import numpy.typing as npt

from deepsearch.eval.metrics import ndcg_at, recall_at, reciprocal_rank_at
from deepsearch.eval.queries import EvalQuery, load_queries
from deepsearch.eval.runner import under_corpus
from deepsearch.models.embedder import shorten
from deepsearch.models.registry import get_model
from deepsearch.models.sentence_transformer import SentenceTransformerEmbedder
from deepsearch.store import catalog
from deepsearch.store.exact import ExactIndex

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "bench"
TOP = 10

CHUNKS_PER_GB = 716_000
"""Chunks in 1 GB of plain English text at 400 tokens with 50 of overlap (ADR-011)."""
ID_BYTES = 8
"""Each stored vector also carries its chunk id (int64)."""

Precision = Literal["float16", "int8", "binary"]
PRECISIONS: tuple[Precision, ...] = ("float16", "int8", "binary")
Matrix = npt.NDArray[np.float32]


@dataclass(frozen=True, slots=True)
class Variant:
    dims: int
    precision: Precision

    @property
    def bytes_per_vector(self) -> int:
        """On disk, without the chunk id."""
        if self.precision == "float16":
            return 2 * self.dims
        if self.precision == "int8":
            return self.dims + 4  # + the float32 scale
        return (self.dims + 7) // 8

    @property
    def mb_per_gb(self) -> float:
        """MB of vectors (with chunk ids) per GB of plain text."""
        return (self.bytes_per_vector + ID_BYTES) * CHUNKS_PER_GB / 1_000_000


@dataclass(frozen=True, slots=True)
class Row:
    dims: int
    precision: str
    bytes_per_vector: int
    mb_per_gb: float
    ndcg_10: float
    recall_10: float
    mrr_10: float
    ms_per_query: float


def as_int8(vectors: Matrix) -> Matrix:
    """What int8 storage gives back: each row scaled to -127..127 by its largest number, rounded,
    then scaled back (the scores computed with it are the stored version's)."""
    scale = np.abs(vectors).max(axis=1, keepdims=True) / 127
    scale = np.where(scale == 0, 1, scale)
    return (np.round(vectors / scale).clip(-127, 127) * scale).astype(np.float32)


def as_binary(vectors: Matrix) -> Matrix:
    """What binary storage gives back: the sign of each number (+1 or -1)."""
    return np.where(vectors >= 0, 1.0, -1.0).astype(np.float32)


def stored(vectors: Matrix, precision: Precision) -> Matrix:
    if precision == "float16":
        return vectors.astype(np.float16).astype(np.float32)
    if precision == "int8":
        return as_int8(vectors)
    return as_binary(vectors)


def rank_files(scores: npt.NDArray[np.float32], files: Sequence[str], top: int) -> list[str]:
    """The ``top`` files by their best chunk's score; equal scores by path (as search does)."""
    best: dict[str, float] = {}
    for score, path in zip(scores.tolist(), files, strict=True):
        if score > best.get(path, -np.inf):
            best[path] = score
    return sorted(best, key=lambda path: (-best[path], path))[:top]


def measure(
    chunks: Matrix,
    files: Sequence[str],
    queries: Matrix,
    graded: Sequence[EvalQuery],
    variant: Variant,
) -> Row:
    """Search every graded query with the chunk vectors stored as ``variant`` and score it."""
    docs = stored(shorten(chunks, variant.dims), variant.precision)
    asked = shorten(queries, variant.dims)
    ndcg: list[float] = []
    recall: list[float] = []
    mrr: list[float] = []
    start = time.perf_counter()
    for query, vector in zip(graded, asked, strict=True):
        found = rank_files(docs @ vector, files, TOP)
        relevant: Mapping[str, int] = query.relevant
        ndcg.append(ndcg_at(TOP, found, relevant) or 0.0)
        recall.append(recall_at(TOP, found, relevant) or 0.0)
        mrr.append(reciprocal_rank_at(TOP, found, relevant) or 0.0)
    elapsed = time.perf_counter() - start
    return Row(
        dims=variant.dims,
        precision=variant.precision,
        bytes_per_vector=variant.bytes_per_vector,
        mb_per_gb=round(variant.mb_per_gb),
        ndcg_10=round(float(np.mean(ndcg)), 3),
        recall_10=round(float(np.mean(recall)), 3),
        mrr_10=round(float(np.mean(mrr)), 3),
        ms_per_query=round(elapsed * 1000 / len(graded), 2),
    )


def variants(full_dims: int, sizes: Sequence[int]) -> list[Variant]:
    lengths = sorted({full_dims, *(size for size in sizes if size < full_dims)}, reverse=True)
    return [Variant(dims, precision) for dims in lengths for precision in PRECISIONS]


def markdown(name: str, model: str, chunk_count: int, query_count: int, rows: Sequence[Row]) -> str:
    lines = [
        f"# Vector size: {name}",
        "",
        f"- Model: {model}; {chunk_count:,} chunks; {query_count} queries with answers.",
        f"- MB per GB: vectors + chunk ids for {CHUNKS_PER_GB:,} chunks (1 GB of plain text).",
        "",
        "| Length | Numbers | Bytes per vector | MB per GB of text | nDCG@10 | Recall@10 | MRR@10 |"
        " ms per query |",
        "|---|---|---|---|---|---|---|---|",
    ]
    lines += [
        f"| {row.dims} | {row.precision} | {row.bytes_per_vector:,} | {row.mb_per_gb:,.0f} |"
        f" {row.ndcg_10:.3f} | {row.recall_10:.3f} | {row.mrr_10:.3f} | {row.ms_per_query} |"
        for row in rows
    ]
    return "\n".join(lines) + "\n"


def read_index(index: Path, corpus: Path) -> tuple[str, Matrix, list[str]]:
    """The index's model name, its chunk vectors, and each chunk's file (under ``corpus``)."""
    conn = sqlite3.connect(index / "index.db")
    try:
        model = catalog.index_model(conn)
        if model is None:
            raise SystemExit(f"{index} holds no indexed files")
        vectors = ExactIndex.load(index / "vectors.index", dims=model.dims)
        ids = vectors.chunk_ids()
        rows = catalog.searchable_chunk_rows(conn, ids)
    finally:
        conn.close()
    # Copies share a chunk (ADR-016): its vector is repeated for each, as search's results are
    # expanded for the evaluation.
    kept = [
        (chunk_id, path) for chunk_id in ids if chunk_id in rows for path in rows[chunk_id].paths
    ]
    root = corpus.resolve()
    files = [under_corpus(root, path) for _, path in kept]
    return model.name, vectors.vectors([chunk_id for chunk_id, _ in kept]), files


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--queries", type=Path, required=True)
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument("--index", type=Path, required=True, help="folder with index.db")
    parser.add_argument("--name", required=True)
    parser.add_argument("--sizes", type=int, nargs="*", default=[512, 256])
    args = parser.parse_args(argv)

    model_name, chunks, files = read_index(args.index, args.corpus)
    graded = [query for query in load_queries(args.queries) if query.relevant]
    full = chunks.shape[1]  # the index's size: the model's default may be shorter
    embedder = SentenceTransformerEmbedder.load(get_model(model_name), dims=full, device="cpu")
    queries = embedder.embed_queries([query.query for query in graded])

    rows = [
        measure(chunks, files, queries, graded, variant) for variant in variants(full, args.sizes)
    ]
    OUT.mkdir(exist_ok=True)
    table = markdown(args.name, model_name, len(files), len(graded), rows)
    (OUT / f"vector-size-{args.name}.md").write_text(table, encoding="utf-8")
    (OUT / f"vector-size-{args.name}.json").write_text(
        json.dumps([asdict(row) for row in rows], indent=2), encoding="utf-8"
    )
    sys.stdout.write(table)


if __name__ == "__main__":
    main()
