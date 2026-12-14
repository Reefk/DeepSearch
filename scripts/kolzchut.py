"""The Kol-Zchut Hebrew benchmark: download the data and turn it into a corpus and queries.

    uv run python scripts/kolzchut.py [folder]

Writes ``corpus/`` and ``queries.jsonl`` into the folder (default ``data/benchmarks/kolzchut``,
git-ignored: the paragraphs are CC BY-NC-SA 2.5, evaluation only). Then score it, e.g.::

    uv run python -m deepsearch eval --queries data/benchmarks/kolzchut/queries.jsonl \
        --corpus data/benchmarks/kolzchut/corpus \
        --config eval/configs/kolzchut-arctic-onnx-int8.yaml --name kolzchut-arctic

Indexing the ~24,500 paragraphs takes hours on a laptop CPU: run it overnight. The published
numbers are meaning-only search; for that comparison, rerun on the same index (minutes)::

    uv run python -m deepsearch eval --queries data/benchmarks/kolzchut/queries.jsonl \
        --corpus data/benchmarks/kolzchut/corpus --index kolzchut-arctic \
        --config eval/configs/kolzchut-arctic-onnx-int8-semantic.yaml --name kolzchut-semantic

To score a finished run as if repeated paragraphs were there once, as some published numbers do
(seconds, nothing is searched again; writes ``...-unique.json`` and ``.md`` next to the report)::

    uv run python scripts/kolzchut.py --unique data/benchmarks/reports/<report>.json
"""

import argparse
import logging
import sys
from pathlib import Path

from deepsearch.core.config import load_settings
from deepsearch.eval.kolzchut import first_copies, index_key, load_paragraphs, merge_copies, prepare
from deepsearch.eval.report import load_result, write_report

DEFAULT_FOLDER = Path("data/benchmarks/kolzchut")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(description="The Kol-Zchut Hebrew benchmark.")
    parser.add_argument("folder", nargs="?", type=Path, default=DEFAULT_FOLDER)
    parser.add_argument(
        "--unique", nargs="+", type=Path, metavar="REPORT", help="score these runs without copies"
    )
    parser.add_argument(
        "--key", type=Path, metavar="CONFIG", help="only print the name of this config's index"
    )
    args = parser.parse_args()
    if args.key is not None:
        sys.stdout.write(index_key(load_settings(args.key)) + "\n")
        return
    folder: Path = args.folder
    if args.unique:
        first = first_copies(load_paragraphs(folder / "raw" / "corpus.json"))
        for report in args.unique:
            run = merge_copies(load_result(report), first)
            _, written = write_report(run, report.parent)
            sys.stdout.write(f"{run.name}: NDCG@20 {run.overall.ndcg_20}, in {written}\n")
        return
    done = prepare(folder)
    sys.stdout.write(
        f"{done.paragraphs:,} paragraphs, {done.queries:,} questions "
        f"({done.unmatched} question rows without their paragraph, left out) in {folder}\n"
    )


if __name__ == "__main__":
    main()
