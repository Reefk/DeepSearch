"""The folder watcher (api/watcher.py) with made-up events and a fake clock: what it hands on,
when, and what it leaves out."""

from pathlib import Path

import pytest
from watchdog.events import (
    DirCreatedEvent,
    DirDeletedEvent,
    DirModifiedEvent,
    DirMovedEvent,
    EventsLostEvent,
    FileClosedEvent,
    FileCreatedEvent,
    FileDeletedEvent,
    FileModifiedEvent,
    FileMovedEvent,
    FileOpenedEvent,
)

from deepsearch.api.watcher import Change, Watcher
from deepsearch.core.config import IndexSettings, Settings, StorageSettings

ROOT = Path("C:/Users/me/Documents") if Path("C:/").drive else Path("/home/me/Documents")


class Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


class Setup:
    def __init__(self, **index: object) -> None:
        self.clock = Clock()
        self.changes: list[Change] = []
        self.checks = 0
        self.settings = Settings(
            index=IndexSettings.model_validate({"roots": [ROOT], "settle_seconds": 3, **index}),
            storage=StorageSettings(
                db_path=ROOT / "DeepSearch data" / "index.db",
                vectors_path=ROOT / "DeepSearch data" / "vectors.usearch",
            ),
        )
        self.watcher = Watcher(
            lambda: self.settings, self.changes.extend, self.check, clock=self.clock
        )

    def check(self) -> None:
        self.checks += 1

    def after(self, seconds: float) -> list[Change]:
        self.clock.now += seconds
        self.watcher.hand_on()
        return self.changes


def path(*parts: str) -> str:
    return str(ROOT.joinpath(*parts))


@pytest.fixture
def setup() -> Setup:
    return Setup()


def test_a_change_is_handed_on_once_the_file_is_quiet(setup: Setup) -> None:
    setup.watcher.heard(FileCreatedEvent(path("report.docx")))

    assert setup.after(2.9) == []
    assert setup.after(0.1) == [Change(ROOT / "report.docx")]
    assert setup.after(10) == [Change(ROOT / "report.docx")]  # once


def test_writes_in_a_row_make_one_change_after_the_last(setup: Setup) -> None:
    setup.watcher.heard(FileCreatedEvent(path("report.docx")))
    for _ in range(5):
        setup.after(2)
        setup.watcher.heard(FileModifiedEvent(path("report.docx")))

    assert setup.after(2.9) == []
    assert setup.after(0.1) == [Change(ROOT / "report.docx")]


def test_a_deleted_file_is_a_change(setup: Setup) -> None:
    setup.watcher.heard(FileDeletedEvent(path("old.txt")))

    assert setup.after(3) == [Change(ROOT / "old.txt")]


def test_a_renamed_file_is_one_change_that_knows_its_old_name(setup: Setup) -> None:
    setup.watcher.heard(FileMovedEvent(path("draft.txt"), path("final.txt")))
    setup.watcher.heard(FileModifiedEvent(path("final.txt")))  # still the move

    assert setup.after(3) == [Change(ROOT / "final.txt", from_path=ROOT / "draft.txt")]


def test_a_file_renamed_to_a_temporary_name_leaves_by_its_old_name(setup: Setup) -> None:
    setup.watcher.heard(FileMovedEvent(path("report.docx"), path("~WRL0001.tmp")))

    assert setup.after(3) == [Change(ROOT / "report.docx")]


def test_word_s_save_dance_ends_as_one_change(setup: Setup) -> None:
    """Word writes a temporary file, deletes the document, renames the temporary file."""
    setup.watcher.heard(FileCreatedEvent(path("~WRD0002.tmp")))
    setup.watcher.heard(FileModifiedEvent(path("~WRD0002.tmp")))
    setup.watcher.heard(FileDeletedEvent(path("report.docx")))
    setup.watcher.heard(FileMovedEvent(path("~WRD0002.tmp"), path("report.docx")))

    assert setup.after(3) == [Change(ROOT / "report.docx")]


@pytest.mark.parametrize(
    "name",
    [
        "~$report.docx",
        "notes.tmp",
        "movie.mp4.crdownload",
        "big.zip.part",
        ".~lock.sheet.ods#",
        "backup.txt~",
    ],
)
def test_temporary_files_are_left_out(setup: Setup, name: str) -> None:
    setup.watcher.heard(FileCreatedEvent(path(name)))

    assert setup.after(3) == []


@pytest.mark.parametrize(
    "parts",
    [
        (".git", "index"),
        ("project", ".venv", "lib.py"),
        (".env",),
        ("id_rsa",),
        ("DeepSearch data", "index.db"),  # the index's own files
        ("node_modules", "pkg", "readme.md"),  # index.exclude
        ("skipped", "a.txt"),  # a folder the owner skips
    ],
)
def test_names_the_scan_never_reads_are_left_out(parts: tuple[str, ...]) -> None:
    setup = Setup(exclude_folders=[ROOT / "skipped"])

    setup.watcher.heard(FileModifiedEvent(path(*parts)))

    assert setup.after(3) == []


def test_files_outside_the_folders_are_left_out(setup: Setup) -> None:
    setup.watcher.heard(FileCreatedEvent(str(ROOT.parent / "Desktop" / "a.txt")))

    assert setup.after(3) == []


@pytest.mark.parametrize("event", [FileOpenedEvent, FileClosedEvent])
def test_opening_or_closing_a_file_is_no_change(setup: Setup, event: type) -> None:
    """Reading a file must not start a run: indexing reads files."""
    setup.watcher.heard(event(path("report.docx")))

    assert setup.after(3) == []


@pytest.mark.parametrize(
    "event",
    [
        DirCreatedEvent(path("new folder")),
        DirDeletedEvent(path("old folder")),
        DirMovedEvent(path("old folder"), path("new name")),
        EventsLostEvent(str(ROOT), is_directory=True),
    ],
)
def test_folder_changes_and_lost_events_ask_for_a_check(setup: Setup, event: object) -> None:
    setup.watcher.heard(event)  # pyright: ignore[reportArgumentType]

    setup.after(2.9)
    assert setup.checks == 0
    setup.after(0.1)
    assert setup.checks == 1
    setup.after(10)
    assert setup.checks == 1


def test_a_folder_s_own_modified_event_is_no_check(setup: Setup) -> None:
    setup.watcher.heard(DirModifiedEvent(path("folder")))

    setup.after(3)
    assert setup.checks == 0
