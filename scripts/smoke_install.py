"""Check an installed DeepSearch end to end, as a new user would first use it (Phase 9).

Given a Python that has DeepSearch installed (the dev environment, a ``--no-dev`` install or the
portable build's ``python.exe``), it:

1. checks that PyTorch is not installed (it is an optional extra, ADR-025), unless
   ``--allow-torch``;
2. downloads the model (``deepsearch models download``; instant when it is already cached);
3. indexes a small demo folder with a Hebrew name, made up here (no real files);
4. searches in English and in Hebrew, and checks the right file comes first;
5. with ``--photos`` (Phase 10): three of the test photos join the folder, so indexing downloads the
   image model (~0.9 GB) and the first Hebrew photo search the translator (~365 MB), as on a new
   user's first run; a photo is then found by what it shows, in English and in Hebrew, and the
   document searches must still find their documents first;
6. checks that no library printed its "PyTorch was not found" advice.

Everything runs in a temporary data folder (``DEEPSEARCH_HOME``), never the user's own index.
It prints each step's time, and exits with 1 if a check fails.

    uv run python scripts/smoke_install.py
    uv run python scripts/smoke_install.py --python C:\\path\\to\\DeepSearch\\python\\python.exe
    uv run python scripts/smoke_install.py --photos
"""

import argparse
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

DOCUMENTS = {
    "lease.txt": "Lease agreement for the apartment on Elm Avenue. Monthly rent 4,200, two years.",
    "recipe.txt": "Grandma's apple pie: flour, butter, apples and cinnamon. Bake 45 minutes.",
    "חוזה.txt": "חוזה שכירות לדירה ברחוב הרצל: שכר דירה חודשי ותקופת שכירות של שנה.",
}
SEARCHES = {
    "rental agreement for a flat": "lease.txt",
    "מתכון לעוגת תפוחים": "recipe.txt",  # Hebrew query, English file: cross-language
}
PHOTOS = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "images" / "photos"
"""The repository's public-domain test photos (sources: tests/fixtures/images/sources.json)."""
PHOTO_FILES = (
    "Camera Roll/2024/IMG_2034.jpg",  # a dog running in a field
    "Camera Roll/2023/IMG_0902.jpg",  # a black cat
    "Trips/2025-04 Dead Sea/IMG_5104.jpg",  # a camel in the desert
)
PHOTO_SEARCHES = {
    "a dog running in a field": "IMG_2034.jpg",
    "חתול שחור": "IMG_0902.jpg",  # "black cat": translated to English for the photo part
}
TORCH_ADVICE = "PyTorch was not found"


@dataclass
class Step:
    name: str
    seconds: float
    output: str


class SmokeError(Exception):
    """A check failed."""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check an installed DeepSearch end to end.")
    parser.add_argument("--python", default=sys.executable, help="the Python to check")
    parser.add_argument("--allow-torch", action="store_true", help="PyTorch may be installed")
    parser.add_argument(
        "--photos", action="store_true", help="photo search too (downloads ~1.3 GB the first time)"
    )
    args = parser.parse_args(argv)
    try:
        steps = run(Path(args.python), allow_torch=args.allow_torch, photos=args.photos)
    except SmokeError as exc:
        _say(f"FAILED: {exc}")
        return 1
    total = sum(step.seconds for step in steps)
    _say("\n".join(f"{step.name:<28} {step.seconds:6.1f} s" for step in steps))
    _say(f"{'total':<28} {total:6.1f} s\nAll checks passed.")
    return 0


def run(python: Path, *, allow_torch: bool, photos: bool = False) -> list[Step]:
    if not allow_torch and _has_torch(python):
        raise SmokeError(f"PyTorch is installed for {python}; it should be an optional extra")
    with tempfile.TemporaryDirectory(prefix="deepsearch-smoke-") as temp:
        home = Path(temp) / "home"
        documents = Path(temp) / "מסמכים לבדיקה"
        documents.mkdir()
        for name, text in DOCUMENTS.items():
            (documents / name).write_text(text, encoding="utf-8")
        searches = dict(SEARCHES)
        if photos:
            for name in PHOTO_FILES:
                shutil.copy2(PHOTOS / name, documents / Path(name).name)
            searches |= PHOTO_SEARCHES
        env = {
            **{key: value for key, value in os.environ.items() if key != "DEEPSEARCH_HOME"},
            "DEEPSEARCH_HOME": str(home),
            "PYTHONUTF8": "1",
        }
        steps = [
            _step("model download", python, ["models", "download"], env),
            _step(
                "index (+ image model)" if photos else "index",
                python,
                ["index", str(documents)],
                env,
            ),
        ]
        for query, expected in searches.items():
            step = _step(f"search ({expected})", python, ["search", query, "--no-service"], env)
            first = next((line for line in step.output.splitlines() if " 1. " in line), "")
            if expected not in first:
                raise SmokeError(f"{query!r} should find {expected} first:\n{step.output}")
            steps.append(step)
    for step in steps:
        if TORCH_ADVICE in step.output:
            raise SmokeError(f"{step.name} printed the PyTorch advice:\n{step.output}")
    return steps


def _has_torch(python: Path) -> bool:
    if python.resolve() == Path(sys.executable).resolve():
        return importlib.util.find_spec("torch") is not None
    code = "import importlib.util, sys; sys.exit(importlib.util.find_spec('torch') is None)"
    return subprocess.run([str(python), "-c", code], check=False).returncode == 0


def _step(name: str, python: Path, args: list[str], env: dict[str, str]) -> Step:
    start = time.perf_counter()
    result = subprocess.run(
        [str(python), "-m", "deepsearch", *args],
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    seconds = time.perf_counter() - start
    output = result.stdout + result.stderr
    if result.returncode != 0:
        raise SmokeError(f"`deepsearch {' '.join(args)}` failed ({result.returncode}):\n{output}")
    return Step(name, seconds, output)


def _say(text: str) -> None:
    sys.stdout.buffer.write((text + "\n").encode("utf-8"))
    sys.stdout.flush()


if __name__ == "__main__":
    sys.exit(main())
