"""Results that would run are shown in their folder, not opened (``api/programs.py``)."""

import sys
from pathlib import Path

import pytest

from deepsearch.api import programs

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="Windows decides what runs")


@windows_only
@pytest.mark.parametrize(
    "name", ["setup.exe", "RUN.BAT", "a.pdf.scr", "link.lnk", "x.exe. ", "i.msi"]
)
def test_programs_run(name: str) -> None:
    assert programs.runs(Path("C:/Users/me/Downloads") / name)


@pytest.mark.parametrize("name", ["report.pdf", "notes.txt", "photo.jpg", "exe", "budget.exe.docx"])
def test_documents_open(name: str) -> None:
    assert not programs.runs(Path("C:/Users/me/Documents") / name)


@windows_only
@pytest.mark.parametrize(
    ("program", "runs"),
    [
        (r"C:\Windows\System32\WScript.exe", True),
        (r"C:\Python314\python.exe", True),
        (r"C:\Windows\py.exe", True),
        (r"C:\Programs\Microsoft VS Code\Code.exe", False),
        (r"C:\Windows\notepad.exe", False),
        (None, True),
    ],
)
def test_a_script_runs_unless_an_editor_opens_it(
    monkeypatch: pytest.MonkeyPatch, program: str | None, runs: bool
) -> None:
    def opened_by(kind: str) -> str | None:
        return program

    monkeypatch.setattr(programs, "opened_by", opened_by)

    assert programs.runs(Path("tool.js")) is runs


@windows_only
def test_windows_says_what_opens_a_text_file() -> None:
    assert programs.opened_by("txt")
