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
"""

import logging
import sys
from pathlib import Path

from deepsearch.eval.kolzchut import prepare

DEFAULT_FOLDER = Path("data/benchmarks/kolzchut")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_FOLDER
    done = prepare(folder)
    sys.stdout.write(
        f"{done.paragraphs:,} paragraphs, {done.queries:,} questions "
        f"({done.unmatched} question rows without their paragraph, left out) in {folder}\n"
    )


if __name__ == "__main__":
    main()
