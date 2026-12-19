"""The usability test kit (ROADMAP Phase 9): DeepSearch against Windows Search, on made-up files.

Every tester gets the same demo folder: the synthetic test corpus (``tests/fixtures/corpus``,
English, Hebrew and mixed files, all made up), merged into one ordinary-looking folder tree. Ten
"find the file that..." tasks come in two sets of five with the same kinds of task; each tester
does one set in DeepSearch and the other in Windows Search, and who starts with which tool and
set rotates (:func:`plan`), so neither tool gets the easier set or the practice. The guide is
``docs/usability-test.md``.

Three commands, run from the repository root:

    uv run python scripts/usability_kit.py prepare
    uv run python scripts/usability_kit.py start
    uv run python scripts/usability_kit.py summarize

``prepare`` copies the demo folder to ``Documents\\DeepSearch test files`` (Windows indexes
Documents, so Windows Search gets a fair chance), builds a DeepSearch profile of its own that
indexes only that folder, and writes the sheets (tasks, answers and plan, a results table) to a
kit folder outside Documents, where Windows Search won't show the answers. The owner's own index
and settings are never touched: the profile is a separate ``DEEPSEARCH_HOME``.

``start`` opens the DeepSearch app on that profile. ``summarize`` reads the filled-in results
table and prints the success rate and times per tool, ready for ``Metrics.md``.
"""

import argparse
import csv
import os
import shutil
import statistics
import subprocess
import sys
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

REPO = Path(__file__).resolve().parents[1]
CORPUS = REPO / "tests" / "fixtures" / "corpus"
FILES_FOLDER = "DeepSearch test files"
KIT_FOLDER = "DeepSearch usability kit"
RECORD = "demo-folder.txt"
"""In the kit: the demo folder it made, the only folder ``prepare`` may delete and copy again."""
TIME_LIMIT = 120
"""Seconds per task; a task not found by then counts as not found."""
TESTERS = 5

Tool = Literal["deepsearch", "windows"]
TOOLS: tuple[Tool, Tool] = ("deepsearch", "windows")
TOOL_NAMES: dict[Tool, str] = {"deepsearch": "DeepSearch", "windows": "Windows Search"}
RESULT_COLUMNS = ["tester", "order", "tool", "set", "task", "kind", "found", "seconds", "notes"]


@dataclass(frozen=True, slots=True)
class Task:
    id: str
    set: str
    kind: str
    """What the task tests: the same five kinds in each set."""
    text: str
    """What the tester reads: a need, in everyday words, never the file's name."""
    answer: str
    """The file that answers it, inside the demo folder."""


TASKS: tuple[Task, ...] = (
    Task(
        "A1",
        "A",
        "code inside a file",
        "Find the meeting notes that mention ticket OPS-2291.",
        "work/meetings/meeting-notes-q3-planning.txt",
    ),
    Task(
        "A2",
        "A",
        "described in other words",
        "You didn't use all your vacation days this year. Find the document that says what "
        "happens to them.",
        "work/hr/employee-handbook.pdf",
    ),
    Task(
        "A3",
        "A",
        "described in other words",
        "There is white limescale in your coffee maker. Find the instructions for cleaning it.",
        "home/manuals/espresso-machine-manual.pdf",
    ),
    Task(
        "A4",
        "A",
        "Hebrew",
        "יש עבודות בבניין שלך. מצא את ההודעה שאומרת באילו ימים המעלית לא תעבוד.",
        "home/building/הודעה-לדיירים.txt",
    ),
    Task(
        "A5",
        "A",
        "Hebrew need, English file",
        "מצא את פוליסת הביטוח של הרכב.",
        "home/insurance/car-insurance-policy.pdf",
    ),
    Task(
        "B1",
        "B",
        "code inside a file",
        "Your washing machine shows error E18. Find what it means.",
        "home/manuals/washing-machine-error-codes.txt",
    ),
    Task(
        "B2",
        "B",
        "described in other words",
        "You want to remember why you picked a fixed rate for your home loan. Find the notes "
        "where you compared the options.",
        "personal/finance/mortgage-comparison.md",
    ),
    Task(
        "B3",
        "B",
        "described in other words",
        "A storm damaged the roof of your house. Find the document that says whether this is "
        "covered.",
        "home/insurance/home-insurance-policy.pdf",
    ),
    Task(
        "B4",
        "B",
        "Hebrew",
        "הגור החדש שלך צריך חיסונים. מצא את המסמך שאומר אילו זריקות הוא צריך.",
        "home/pets/טיפול-בגור-כלבים.txt",
    ),
    Task(
        "B5",
        "B",
        "Hebrew need, English file",
        "מצא את המתכון ללחם מחמצת.",
        "home/recipes/recipe-sourdough-bread.txt",
    ),
)
SETS = ("A", "B")
PRACTICE: dict[Tool, Task] = {
    "deepsearch": Task(
        "P1", "-", "practice", "Find the plan for the trip to Kyoto.", "travel/kyoto-itinerary.md"
    ),
    "windows": Task(
        "P2",
        "-",
        "practice",
        "Find the packing list for the trip to Iceland.",
        "travel/packing-list-iceland.txt",
    ),
}
"""One untimed task per tool before its set, so the first timed task isn't also a lesson."""


@dataclass(frozen=True, slots=True)
class Session:
    """One tester's half: which tool, with which set, first or second."""

    order: int
    tool: Tool
    set: str


def plan(tester: int) -> tuple[Session, Session]:
    """Tester ``tester`` (from 1): the tool that starts and the set it gets rotate, so that over
    every four testers each set meets each tool twice and each tool goes first twice."""
    first_tool, second_tool = TOOLS if tester % 2 == 1 else TOOLS[::-1]
    first_set, second_set = SETS if ((tester - 1) // 2) % 2 == 0 else SETS[::-1]
    return Session(1, first_tool, first_set), Session(2, second_tool, second_set)


def demo_path(corpus_path: Path) -> Path:
    """Where a corpus file goes in the demo folder: ``en/``, ``he/`` and ``mixed/`` merged into
    one tree, as on a real PC (``he/home/x`` -> ``home/x``)."""
    return Path(*corpus_path.parts[1:])


def copy_demo_files(destination: Path, corpus: Path = CORPUS) -> int:
    """Copy the corpus into ``destination`` as one tree. Returns how many files."""
    copied = 0
    for source in sorted(corpus.rglob("*")):
        if not source.is_file():
            continue
        target = destination / demo_path(source.relative_to(corpus))
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        copied += 1
    return copied


# --- the sheets ----------------------------------------------------------------------------------


def task_cards() -> str:
    """What the tester sees: the tasks of each set, no answers."""
    lines = [
        "# Find the file",
        "",
        'Use only the search tool you are given. Say "found" when the right file is open, or',
        f'"skip" to give up. Each task has {TIME_LIMIT // 60} minutes. There are no wrong ways to '
        "search.",
        "",
    ]
    for tool, task in PRACTICE.items():
        lines += [f"## Practice ({TOOL_NAMES[tool]})", "", f"- {task.text}", ""]
    for name in SETS:
        lines += [f"## Set {name}", ""]
        lines += [f"{n}. {task.text}" for n, task in enumerate(_set(name), start=1)]
        lines.append("")
    return "\n".join(lines)


def facilitator_sheet(files: Path, testers: int = TESTERS) -> str:
    """For the person running the test: the plan per tester, the answers, what to write down."""
    lines = [
        "# Usability test: facilitator sheet",
        "",
        "Keep this sheet away from the tester. Guide: `docs/usability-test.md` in the repository.",
        "",
        f"Demo folder: `{files}`",
        "",
        "## Plan",
        "",
        "| Tester | First | Second |",
        "|---|---|---|",
    ]
    for tester in range(1, testers + 1):
        first, second = plan(tester)
        lines.append(
            f"| T{tester} | {TOOL_NAMES[first.tool]}, set {first.set} "
            f"| {TOOL_NAMES[second.tool]}, set {second.set} |"
        )
    lines += [
        "",
        "Before each half: the practice task for that tool (not timed, not written down).",
        "",
        "## Answers",
        "",
        "| Task | Kind | The right file |",
        "|---|---|---|",
    ]
    for task in (*PRACTICE.values(), *TASKS):
        lines.append(f"| {task.id} | {task.kind} | `{task.answer}` |")
    lines += [
        "",
        "## For each task, write in results.csv",
        "",
        "- `found`: `yes` if the right file was opened within the time, else `no` (also a wrong",
        "  file the tester was sure of, or a skip).",
        f"- `seconds`: from reading the task to opening the file; {TIME_LIMIT} for a `no`.",
        "- `notes`: what they typed, where they got stuck (no names or personal details).",
        "",
        "## After both halves, ask",
        "",
        "1. Which tool would you rather use to find a file, and why?",
        "2. What was confusing in DeepSearch?",
        "3. Would you install it on your own computer? (yes / maybe / no)",
        "",
    ]
    return "\n".join(lines)


def result_rows(testers: int = TESTERS) -> list[dict[str, str]]:
    """The results table, one row per tester and task in the order they are done, with
    ``found``, ``seconds`` and ``notes`` left to fill in."""
    rows: list[dict[str, str]] = []
    for tester in range(1, testers + 1):
        for session in plan(tester):
            for task in _set(session.set):
                rows.append(
                    {
                        "tester": f"T{tester}",
                        "order": str(session.order),
                        "tool": session.tool,
                        "set": session.set,
                        "task": task.id,
                        "kind": task.kind,
                        "found": "",
                        "seconds": "",
                        "notes": "",
                    }
                )
    return rows


def write_results_template(path: Path, testers: int = TESTERS) -> None:
    """UTF-8 with a byte-order mark: Excel then shows Hebrew notes correctly."""
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=RESULT_COLUMNS)
        writer.writeheader()
        writer.writerows(result_rows(testers))


# --- the profile ---------------------------------------------------------------------------------


def profile_config(files: Path) -> str:
    """The demo profile's config.yaml: only the demo folder, nothing else of this PC."""
    folder = str(files).replace("'", "''")
    return (
        "# The usability test's own DeepSearch profile (scripts/usability_kit.py). It indexes\n"
        "# only the demo folder; the owner's own index and settings are elsewhere.\n"
        "index:\n"
        f"  roots: ['{folder}']\n"
    )


def profile_env(profile: Path, base: Mapping[str, str] | None = None) -> dict[str, str]:
    """The environment that points DeepSearch at the demo profile, whatever the folder it runs
    from: ``DEEPSEARCH_CONFIG`` comes before a ``config.yaml`` in the current folder."""
    env = dict(os.environ if base is None else base)
    env["DEEPSEARCH_HOME"] = str(profile)
    env["DEEPSEARCH_CONFIG"] = str(profile / "config.yaml")
    env["PYTHONUTF8"] = "1"
    return env


def prepare(files: Path, kit: Path, *, index: bool = True, testers: int = TESTERS) -> None:
    """Copy the demo folder, make the profile and write the sheets.

    An existing demo folder is replaced only if this kit made it (``RECORD``): any other folder
    that isn't empty is refused, so nothing of the user's is mixed in or deleted."""
    files, record = files.resolve(), kit / RECORD
    if files.exists() and any(files.iterdir()):
        made_here = record.exists() and record.read_text(encoding="utf-8").strip() == str(files)
        if not made_here:
            raise SystemExit(f"{files} already holds files that aren't this kit's: use --files")
        shutil.rmtree(files)  # this kit's earlier copy: start clean
    kit.mkdir(parents=True, exist_ok=True)
    record.write_text(str(files), encoding="utf-8")
    copied = copy_demo_files(files)
    profile = kit / "profile"
    profile.mkdir(exist_ok=True)
    (profile / "config.yaml").write_text(profile_config(files), encoding="utf-8")
    (kit / "tasks-for-testers.md").write_text(task_cards(), encoding="utf-8")
    (kit / "facilitator-sheet.md").write_text(facilitator_sheet(files, testers), encoding="utf-8")
    results = kit / "results.csv"
    if not results.exists():  # never wipe results already written down
        write_results_template(results, testers)
    _say(f"Copied {copied} made-up files to {files}")
    _say(f"Wrote the sheets and the test profile to {kit}")
    if index:
        _say("Indexing the demo folder in the test profile (a few minutes)...")
        command = [sys.executable, "-m", "deepsearch", "index"]
        subprocess.run(command, env=profile_env(profile), check=True)


def start(kit: Path) -> None:
    """Open the DeepSearch app on the test profile; quit it from its tray icon after the test."""
    profile = kit / "profile"
    if not (profile / "config.yaml").exists():
        raise SystemExit(f"No test profile in {kit}: run `prepare` first")
    command = [sys.executable, "-m", "deepsearch", "app"]
    subprocess.Popen(command, env=profile_env(profile))
    _say("DeepSearch (test profile) is starting. Quit it from its tray icon after the test.")


# --- the results ---------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ToolResult:
    tool: Tool
    tasks: int
    found: int
    median_seconds_found: float | None
    """Median time of the tasks found."""
    median_seconds_all: float | None
    """Median time of every task, a not-found task counting as the time limit."""
    found_by_kind: dict[str, tuple[int, int]]
    """``kind: (found, tasks)``."""

    @property
    def success_rate(self) -> float:
        return self.found / self.tasks if self.tasks else 0.0


def read_results(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as file:  # with or without the mark
        return list(csv.DictReader(file))


def summarize(rows: Iterable[Mapping[str, str]]) -> list[ToolResult]:
    """Per tool, over the rows filled in (``found`` is yes or no; empty rows are left out)."""
    done = [row for row in rows if row.get("found", "").strip().lower() in ("yes", "no")]
    results: list[ToolResult] = []
    for tool in TOOLS:
        mine = [row for row in done if row["tool"] == tool]
        found = [row for row in mine if _found(row)]
        all_times = [_seconds(row) if _found(row) else float(TIME_LIMIT) for row in mine]
        by_kind: dict[str, tuple[int, int]] = {}
        for row in mine:
            hits, total = by_kind.get(row["kind"], (0, 0))
            by_kind[row["kind"]] = (hits + _found(row), total + 1)
        results.append(
            ToolResult(
                tool,
                len(mine),
                len(found),
                statistics.median(_seconds(row) for row in found) if found else None,
                statistics.median(all_times) if all_times else None,
                by_kind,
            )
        )
    return results


def markdown(results: Sequence[ToolResult]) -> str:
    """The summary as tables for Metrics.md."""
    lines = [
        "| Tool | Tasks | Found | Median time (found) | Median time (all, not found = limit) |",
        "|---|---|---|---|---|",
    ]
    for result in results:
        lines.append(
            f"| {TOOL_NAMES[result.tool]} | {result.tasks} | {result.found} "
            f"({result.success_rate:.0%}) | {_time(result.median_seconds_found)} "
            f"| {_time(result.median_seconds_all)} |"
        )
    kinds = sorted({kind for result in results for kind in result.found_by_kind})
    lines += ["", "| Kind of task | " + " | ".join(TOOL_NAMES[r.tool] for r in results) + " |"]
    lines.append("|---|" + "---|" * len(results))
    for kind in kinds:
        cells: list[str] = []
        for result in results:
            hits, total = result.found_by_kind.get(kind, (0, 0))
            cells.append(f"{hits}/{total}" if total else "-")
        lines.append(f"| {kind} | " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


# -------------------------------------------------------------------------------------------------


def _set(name: str) -> list[Task]:
    return [task for task in TASKS if task.set == name]


def _found(row: Mapping[str, str]) -> bool:
    return row["found"].strip().lower() == "yes"


def _seconds(row: Mapping[str, str]) -> float:
    return float(row["seconds"])


def _time(seconds: float | None) -> str:
    return "-" if seconds is None else f"{seconds:.0f} s"


def _say(text: str) -> None:
    sys.stdout.write(text + "\n")


def _documents() -> Path:
    return Path.home() / "Documents"


def _kit_home() -> Path:
    local = os.environ.get("LOCALAPPDATA")
    return (Path(local) if local else Path.home()) / KIT_FOLDER


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="The usability test kit (Phase 9).")
    sub = parser.add_subparsers(dest="command", required=True)
    commands: dict[str, argparse.ArgumentParser] = {}
    for name, text in (
        ("prepare", "copy the demo folder, make the test profile, write the sheets"),
        ("start", "open DeepSearch on the test profile"),
        ("summarize", "success rate and times per tool from results.csv"),
    ):
        commands[name] = sub.add_parser(name, help=text)
        commands[name].add_argument(
            "--kit", type=Path, help=f"default: %%LOCALAPPDATA%%\\{KIT_FOLDER}"
        )
    commands["prepare"].add_argument(
        "--files", type=Path, help=f"the demo folder; default: Documents\\{FILES_FOLDER}"
    )
    commands["prepare"].add_argument("--no-index", action="store_true")
    commands["prepare"].add_argument("--testers", type=int, default=TESTERS)
    args = parser.parse_args(argv)

    kit: Path = args.kit or _kit_home()
    if args.command == "prepare":
        files: Path = args.files or _documents() / FILES_FOLDER
        prepare(files, kit, index=not args.no_index, testers=args.testers)
    elif args.command == "start":
        start(kit)
    else:
        sys.stdout.write(markdown(summarize(read_results(kit / "results.csv"))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
