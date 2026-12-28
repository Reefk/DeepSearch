"""A small stand-in for Unbury's program folder, for the installer's tests."""

from pathlib import Path

from deepsearch.desktop import program_files
from deepsearch.desktop.program_files import LIST_NAME


def make_program(
    folder: Path, version: str = "0.14.0", program: str = "Unbury.exe", **extra: str
) -> Path:
    files = {
        program: f"program {version}",
        "pythonw.exe": "python",
        "lib/deepsearch/__init__.py": f"version = {version!r}",
        f"lib/deepsearch-{version}.dist-info/METADATA": "",
        **extra,
    }
    for name, text in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text, encoding="utf-8")
    listed = [(name, (folder / name).stat().st_size) for name in files]
    (folder / LIST_NAME).write_text(program_files.list_text(listed), encoding="utf-8")
    return folder
