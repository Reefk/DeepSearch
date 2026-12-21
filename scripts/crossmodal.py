"""The Crossmodal-3600 photo benchmark: download it, embed the photos, score the captions.

    uv run python scripts/crossmodal.py [--limit N] [--out FOLDER]

Downloads the captions (17 MB) and the 3,600 photos (316 MB) into ``data/benchmarks/crossmodal``
(git-ignored), and the image model and the translator if they aren't there. Writes
``crossmodal.json`` and ``crossmodal.md`` into ``--out`` (default ``data/benchmarks/reports``).

The whole run takes one to two hours on a laptop CPU (photos ~0.8 s each, translations ~0.4 s
each); stopped, it goes on from where it was. ``--prepare`` does only that slow part (saved),
with no scores; GitHub saves its cache between the two. ``--limit 50`` checks the whole path in
minutes (the scores are then out of 50 photos, not 3,600). Runs on GitHub by hand and at night:
``.github/workflows/crossmodal.yml``.
"""

import argparse
import json
import logging
import sys
from pathlib import Path

from deepsearch.core.config import load_settings
from deepsearch.eval import crossmodal
from deepsearch.models.image_model import DEFAULT_IMAGE_MODEL, OnnxImageEmbedder, get_image_model
from deepsearch.models.translator import OnnxTranslator

DEFAULT_FOLDER = Path("data/benchmarks/crossmodal")
DEFAULT_OUT = Path("data/benchmarks/reports")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(description="The Crossmodal-3600 photo benchmark.")
    parser.add_argument("--folder", type=Path, default=DEFAULT_FOLDER)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--limit", type=int, help="only the first N photos (a quick check)")
    parser.add_argument(
        "--prepare",
        action="store_true",
        help="only embed the photos and translate (saved), no scores",
    )
    args = parser.parse_args()

    crossmodal.download(args.folder)
    photos = crossmodal.load_photos(args.folder / "captions.jsonl", args.limit)
    model = OnnxImageEmbedder.load(get_image_model(DEFAULT_IMAGE_MODEL), download=True)
    translator = OnnxTranslator.load(download=True)
    images, cache = args.folder / "images", args.folder / "cache"
    budget_mb = load_settings().images.decode_budget_mb
    if args.prepare:
        crossmodal.prepare(photos, images, model, translator.translate, cache, budget_mb=budget_mb)
        return
    result = crossmodal.score(
        photos, images, model, translator.translate, cache, budget_mb=budget_mb
    )
    args.out.mkdir(parents=True, exist_ok=True)
    name = "crossmodal" if args.limit is None else f"crossmodal-first{args.limit}"
    (args.out / f"{name}.json").write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    (args.out / f"{name}.md").write_text(crossmodal.markdown(result), encoding="utf-8")
    sys.stdout.write(crossmodal.markdown(result))


if __name__ == "__main__":
    main()
