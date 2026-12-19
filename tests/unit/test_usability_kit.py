"""The usability test kit (scripts/usability_kit.py): tasks, plan, sheets, profile and summary.
Everything is written under tmp_path, never the real Documents or LOCALAPPDATA."""

import csv
from collections import Counter
from pathlib import Path

import pytest
import yaml
from usability_kit import (
    CORPUS,
    PRACTICE,
    RECORD,
    RESULT_COLUMNS,
    SETS,
    TASKS,
    TIME_LIMIT,
    TOOLS,
    copy_demo_files,
    demo_path,
    facilitator_sheet,
    markdown,
    plan,
    prepare,
    profile_config,
    profile_env,
    read_results,
    result_rows,
    summarize,
    task_cards,
)


def _demo_files() -> set[str]:
    return {
        demo_path(path.relative_to(CORPUS)).as_posix()
        for path in CORPUS.rglob("*")
        if path.is_file()
    }


def test_both_sets_hold_the_same_kinds_of_task() -> None:
    kinds = {name: Counter(task.kind for task in TASKS if task.set == name) for name in SETS}

    assert kinds["A"] == kinds["B"]
    assert sum(kinds["A"].values()) == 5


def test_every_answer_is_a_file_of_the_demo_folder() -> None:
    files = _demo_files()

    assert all(task.answer in files for task in (*TASKS, *PRACTICE.values()))


def test_no_two_tasks_share_an_answer_or_an_id() -> None:
    tasks = [*TASKS, *PRACTICE.values()]

    assert len({task.answer for task in tasks}) == len(tasks)
    assert len({task.id for task in tasks}) == len(tasks)


def test_merging_the_corpus_folders_loses_no_file() -> None:
    corpus_files = [path for path in CORPUS.rglob("*") if path.is_file()]

    assert len(_demo_files()) == len(corpus_files)


def test_a_task_never_gives_away_its_file_name() -> None:
    for task in TASKS:
        name = Path(task.answer).stem.lower().replace("-", " ")
        assert name not in task.text.lower(), task.id


def test_every_four_testers_balance_tools_sets_and_order() -> None:
    sessions = [session for tester in range(1, 5) for session in plan(tester)]

    assert Counter((s.tool, s.set) for s in sessions) == {
        (tool, name): 2 for tool in TOOLS for name in SETS
    }
    assert Counter(s.tool for s in sessions if s.order == 1) == {tool: 2 for tool in TOOLS}
    for tester in range(1, 9):
        first, second = plan(tester)
        assert {first.tool, second.tool} == set(TOOLS)
        assert {first.set, second.set} == set(SETS)


def test_the_results_table_lists_every_task_of_every_tester_once() -> None:
    rows = result_rows(testers=3)

    assert len(rows) == 3 * len(TASKS)
    assert {row["tester"] for row in rows} == {"T1", "T2", "T3"}
    for tester in ("T1", "T2", "T3"):
        assert sorted(row["task"] for row in rows if row["tester"] == tester) == sorted(
            task.id for task in TASKS
        )
    assert all(row["found"] == row["seconds"] == "" for row in rows)


def test_the_task_cards_hold_no_answer() -> None:
    cards = task_cards()

    assert all(task.text in cards for task in TASKS)
    assert not any(task.answer in cards for task in (*TASKS, *PRACTICE.values()))


def test_the_facilitator_sheet_holds_the_plan_and_every_answer(tmp_path: Path) -> None:
    sheet = facilitator_sheet(tmp_path / "files", testers=4)

    assert all(task.answer in sheet for task in TASKS)
    assert "| T4 |" in sheet and "| T5 |" not in sheet


def test_the_profile_indexes_only_the_demo_folder(tmp_path: Path) -> None:
    folder = tmp_path / "it's a folder" / "קבצים"

    config = yaml.safe_load(profile_config(folder))

    assert config == {"index": {"roots": [str(folder)]}}


def test_the_profile_environment_points_away_from_the_user_s_own(tmp_path: Path) -> None:
    env = profile_env(tmp_path / "profile", base={"DEEPSEARCH_HOME": "C:/Users/me/real"})

    assert env["DEEPSEARCH_HOME"] == str(tmp_path / "profile")
    assert env["DEEPSEARCH_CONFIG"] == str(tmp_path / "profile" / "config.yaml")


def test_prepare_writes_the_demo_folder_profile_and_sheets(tmp_path: Path) -> None:
    files, kit = tmp_path / "Documents" / "test files", tmp_path / "kit"

    prepare(files, kit, index=False, testers=2)

    copied = {path.relative_to(files).as_posix() for path in files.rglob("*") if path.is_file()}
    assert copied == _demo_files()
    config = yaml.safe_load((kit / "profile" / "config.yaml").read_text(encoding="utf-8"))
    assert config["index"]["roots"] == [str(files.resolve())]
    assert (kit / "tasks-for-testers.md").is_file() and (kit / "facilitator-sheet.md").is_file()
    with (kit / "results.csv").open(encoding="utf-8-sig", newline="") as file:  # Excel's
        reader = csv.DictReader(file)
        assert reader.fieldnames == RESULT_COLUMNS
        assert len(list(reader)) == 2 * len(TASKS)


def test_prepare_again_keeps_the_results_written_down(tmp_path: Path) -> None:
    files, kit = tmp_path / "files", tmp_path / "kit"
    prepare(files, kit, index=False)
    (kit / "results.csv").write_text("written down\n", encoding="utf-8")
    (files / "stray.txt").write_text("left from the last test", encoding="utf-8")

    prepare(files, kit, index=False)

    assert (kit / "results.csv").read_text(encoding="utf-8") == "written down\n"
    assert not (files / "stray.txt").exists()  # the kit's own folder is copied again, clean


def test_prepare_refuses_a_folder_it_did_not_make(tmp_path: Path) -> None:
    files = tmp_path / "my documents"
    files.mkdir()
    (files / "mine.txt").write_text("the user's own file", encoding="utf-8")

    with pytest.raises(SystemExit):
        prepare(files, tmp_path / "kit", index=False)

    assert (files / "mine.txt").read_text(encoding="utf-8") == "the user's own file"
    assert not (tmp_path / "kit" / RECORD).exists()


def test_copy_demo_files_counts_what_it_copies(tmp_path: Path) -> None:
    corpus = tmp_path / "corpus"
    for path in ("en/home/a.txt", "he/home/ב.txt", "mixed/tech/c.md"):
        (corpus / path).parent.mkdir(parents=True, exist_ok=True)
        (corpus / path).write_text("x", encoding="utf-8")

    assert copy_demo_files(tmp_path / "out", corpus) == 3
    assert (tmp_path / "out" / "home" / "ב.txt").is_file()


def _row(tool: str, kind: str, found: str, seconds: str) -> dict[str, str]:
    return {"tool": tool, "kind": kind, "found": found, "seconds": seconds}


def test_summarize_counts_found_tasks_and_median_times() -> None:
    rows = [
        _row("deepsearch", "Hebrew", "yes", "10"),
        _row("deepsearch", "Hebrew", "yes", "30"),
        _row("deepsearch", "code inside a file", "no", "120"),
        _row("windows", "Hebrew", "no", "95"),  # a skip: counts as the limit in "all"
        _row("windows", "code inside a file", "yes", "20"),
        _row("windows", "Hebrew", "", ""),  # not done yet: left out
    ]

    deepsearch, windows = summarize(rows)

    assert (deepsearch.tasks, deepsearch.found, deepsearch.median_seconds_found) == (3, 2, 20)
    assert deepsearch.median_seconds_all == 30
    assert deepsearch.found_by_kind == {"Hebrew": (2, 2), "code inside a file": (0, 1)}
    assert (windows.tasks, windows.found) == (2, 1)
    assert windows.median_seconds_all == (20 + TIME_LIMIT) / 2


def test_the_summary_table_shows_every_tool_and_kind() -> None:
    table = markdown(summarize([_row("deepsearch", "Hebrew", "yes", "12")]))

    assert "| DeepSearch | 1 | 1 (100%) | 12 s | 12 s |" in table
    assert "| Windows Search | 0 | 0 (0%) | - | - |" in table
    assert "| Hebrew | 1/1 | - |" in table


def test_the_results_read_back_whether_excel_kept_the_mark_or_not(tmp_path: Path) -> None:
    with_mark, without = tmp_path / "a.csv", tmp_path / "b.csv"
    text = "tester,tool,kind,found,seconds,notes\nT1,deepsearch,Hebrew,yes,9,חיפש מעלית\n"
    with_mark.write_text(text, encoding="utf-8-sig")
    without.write_text(text, encoding="utf-8")

    assert read_results(with_mark) == read_results(without)
    assert read_results(without)[0]["notes"] == "חיפש מעלית"
