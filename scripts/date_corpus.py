"""Copy the test corpus and give its files fixed dates, for the filter questions (Phase 11).

    uv run python scripts/date_corpus.py <corpus> <copy>

"invoices from last month" needs files with known dates, and git doesn't keep them. The dates are
in ``eval/filter-dates.yaml``; a file not listed there gets one worked out from its path, the same
on every computer. The corpus itself isn't touched. Then::

    uv run python -m deepsearch eval --queries eval/queries/filters.jsonl --corpus <copy> \\
        --today 2026-12-22
"""

import argparse
import hashlib
import os
import shutil
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import yaml

DATES = Path(__file__).parents[1] / "eval" / "filter-dates.yaml"
FIRST, DAYS = date(2024, 1, 1), 1000
"""Files not listed: a day in the 1,000 from January 1, 2024 (to September 26, 2026), so never in
the last months, which the questions ask about most."""


def load_dates(path: Path = DATES) -> dict[str, date]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))["dates"]


def day_of(name: str, dates: dict[str, date]) -> date:
    """The day the file ``name`` (its path under the corpus, with ``/``) was last changed."""
    if name in dates:
        return dates[name]
    digest = hashlib.sha256(name.encode("utf-8")).digest()
    return FIRST + timedelta(days=int.from_bytes(digest[:4]) % DAYS)


def copy_with_dates(corpus: Path, copy: Path, dates: dict[str, date]) -> int:
    """Copy ``corpus`` into ``copy``, each file changed at noon of its day. Returns how many."""
    missing = [name for name in dates if not (corpus / name).is_file()]
    if missing:
        raise SystemExit(f"Not in {corpus}: {', '.join(missing)}")
    shutil.copytree(corpus, copy, dirs_exist_ok=True)
    files = [path for path in corpus.rglob("*") if path.is_file()]
    for path in files:
        name = path.relative_to(corpus).as_posix()
        day = day_of(name, dates)
        noon = datetime(day.year, day.month, day.day, 12).timestamp()
        os.utime(copy / name, (noon, noon))
    return len(files)


def main() -> None:
    parser = argparse.ArgumentParser(description="Copy the test corpus with fixed file dates.")
    parser.add_argument("corpus", type=Path)
    parser.add_argument("copy", type=Path)
    args = parser.parse_args()
    count = copy_with_dates(args.corpus, args.copy, load_dates())
    sys.stdout.write(f"{count} files copied to {args.copy}\n")


if __name__ == "__main__":
    main()
