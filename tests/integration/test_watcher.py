"""The folder watcher with the operating system's real events (watchdog): files created,
changed, renamed and deleted in a temporary folder."""

import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from deepsearch.api.watcher import Change, Watcher
from deepsearch.core.config import IndexSettings, Settings, StorageSettings

DEADLINE = 10.0
SETTLE = 0.3


class Seen:
    def __init__(self) -> None:
        self.changes: list[Change] = []
        self.checks = 0
        self._lock = threading.Lock()

    def changed(self, changes: list[Change]) -> None:
        with self._lock:
            self.changes.extend(changes)

    def check(self) -> None:
        with self._lock:
            self.checks += 1

    def wait_for(self, what: str, condition: object) -> None:
        deadline = time.monotonic() + DEADLINE
        while not condition():  # pyright: ignore[reportCallIssue]
            if time.monotonic() > deadline:
                pytest.fail(f"no {what} within {DEADLINE} s: {self.changes}, {self.checks} checks")
            time.sleep(0.05)

    def paths(self) -> set[Path]:
        with self._lock:
            return {change.path for change in self.changes}


def settings_for(*roots: Path, data: Path) -> Settings:
    return Settings(
        index=IndexSettings(roots=list(roots), settle_seconds=SETTLE),
        storage=StorageSettings(db_path=data / "index.db", vectors_path=data / "vectors.usearch"),
    )


@pytest.fixture
def docs(tmp_path: Path) -> Path:
    folder = (tmp_path / "מסמכים").resolve()
    folder.mkdir()
    return folder


@pytest.fixture
def seen() -> Seen:
    return Seen()


@pytest.fixture
def watching(docs: Path, tmp_path: Path, seen: Seen) -> Iterator[Watcher]:
    settings = settings_for(docs, data=tmp_path / "data")
    watcher = Watcher(lambda: settings, seen.changed, seen.check)
    watcher.start()
    time.sleep(0.3)  # the system needs a moment before it reports
    yield watcher
    watcher.stop()


def test_a_new_file_is_seen(watching: Watcher, docs: Path, seen: Seen) -> None:
    (docs / "שלום.txt").write_text("hello", encoding="utf-8")

    seen.wait_for("change", lambda: docs / "שלום.txt" in seen.paths())


def test_a_file_written_many_times_is_one_change(watching: Watcher, docs: Path, seen: Seen) -> None:
    path = docs / "notes.txt"
    for line in range(5):
        with path.open("a", encoding="utf-8") as file:
            file.write(f"line {line}\n")
        time.sleep(0.05)

    seen.wait_for("change", lambda: path in seen.paths())
    time.sleep(SETTLE * 3)
    assert [change.path for change in seen.changes] == [path]


def test_a_renamed_file_comes_with_its_old_name(watching: Watcher, docs: Path, seen: Seen) -> None:
    old = docs / "draft.txt"
    old.write_text("draft", encoding="utf-8")
    seen.wait_for("change", lambda: old in seen.paths())
    seen.changes.clear()

    old.rename(docs / "final.txt")

    seen.wait_for("move", lambda: docs / "final.txt" in seen.paths())
    assert Change(docs / "final.txt", from_path=old) in seen.changes


def test_a_deleted_file_is_seen(watching: Watcher, docs: Path, seen: Seen) -> None:
    path = docs / "old.txt"
    path.write_text("old", encoding="utf-8")
    seen.wait_for("change", lambda: path in seen.paths())
    seen.changes.clear()

    path.unlink()

    seen.wait_for("deletion", lambda: path in seen.paths())


def test_files_in_new_subfolders_are_seen_and_the_folder_asks_for_a_check(
    watching: Watcher, docs: Path, seen: Seen
) -> None:
    (docs / "trip" / "photos").mkdir(parents=True)
    (docs / "trip" / "photos" / "plan.md").write_text("# Plan", encoding="utf-8")

    seen.wait_for("check", lambda: seen.checks >= 1)
    seen.wait_for("change", lambda: docs / "trip" / "photos" / "plan.md" in seen.paths())


def test_temporary_and_hidden_files_are_left_out(watching: Watcher, docs: Path, seen: Seen) -> None:
    (docs / "~$report.docx").write_text("lock", encoding="utf-8")
    (docs / ".hidden.txt").write_text("hidden", encoding="utf-8")
    (docs / "kept.txt").write_text("kept", encoding="utf-8")

    seen.wait_for("change", lambda: docs / "kept.txt" in seen.paths())
    time.sleep(SETTLE * 2)
    assert seen.paths() == {docs / "kept.txt"}


def test_a_folder_added_to_the_list_is_watched(tmp_path: Path, docs: Path, seen: Seen) -> None:
    other = (tmp_path / "other").resolve()
    other.mkdir()
    now = [settings_for(docs, data=tmp_path / "data")]
    watcher = Watcher(lambda: now[0], seen.changed, seen.check)
    watcher.start()
    try:
        now[0] = settings_for(docs, other, data=tmp_path / "data")
        watcher.refresh()
        time.sleep(0.3)
        (other / "new.txt").write_text("new", encoding="utf-8")

        seen.wait_for("change", lambda: other / "new.txt" in seen.paths())
    finally:
        watcher.stop()


def test_a_folder_that_appears_later_is_watched_and_checked(
    tmp_path: Path, docs: Path, seen: Seen
) -> None:
    """An unplugged drive plugged in again: watched from then on, and checked (its files may
    have changed on another computer)."""
    drive = (tmp_path / "usb").resolve()
    settings = settings_for(docs, drive, data=tmp_path / "data")
    watcher = Watcher(lambda: settings, seen.changed, seen.check)
    watcher.start()
    try:
        drive.mkdir()
        watcher.refresh()  # the watcher does this every minute

        seen.wait_for("check", lambda: seen.checks == 1)
        time.sleep(0.3)
        (drive / "photo-list.txt").write_text("list", encoding="utf-8")
        seen.wait_for("change", lambda: drive / "photo-list.txt" in seen.paths())
    finally:
        watcher.stop()
