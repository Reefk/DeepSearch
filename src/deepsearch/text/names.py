"""A file's name and folder as plain words, for the embedding model (owner's addition, Phase 1).

A file called ``Q3_budget-final.pdf`` in ``Finance/2024`` is about the Q3 budget even if its first
page never says so. So each file's first chunk is embedded with its cleaned name and folder in
front, e.g. ``Q3 budget final (Finance / 2024)``. This happens at embedding time only (task 8):
the stored chunk text stays as it was, for snippets.
"""

import re
from pathlib import PurePath

MAX_FOLDERS = 4
"""Only the folders closest to the file are kept: they carry the most meaning, and the text stays
short next to a 400-token chunk."""

# "_" and "-" (and the Hebrew maqaf) separate words in file names; so does "." except inside a
# number such as 3.12.
_SEPARATORS = re.compile(r"[_\-\N{HEBREW PUNCTUATION MAQAF}]|(?<!\d)\.|\.(?!\d)")
_SPACES = re.compile(r"\s+")


def clean_name(name: str) -> str:
    """``quarterly_report-FINAL.v2`` → ``quarterly report FINAL v2``; ``myHTTPServer`` →
    ``my HTTP Server``. Works on any script; letters without case (Hebrew) are left alone."""
    return _SPACES.sub(" ", _split_camel_case(_SEPARATORS.sub(" ", name))).strip()


def name_and_folder(path: PurePath, root: PurePath) -> str:
    """``Docs/Finance/2024/Q3_budget.pdf`` indexed under ``Docs`` → ``Q3 budget (Finance / 2024)``.

    The folder is the path *inside* the indexed folder (not ``C:\\Users\\...``), at most the
    :data:`MAX_FOLDERS` closest folders. Extensions are dropped.
    """
    name = clean_name(path.stem)
    try:
        folders = path.parent.relative_to(root).parts
    except ValueError:  # not under the root: say nothing about the folder
        folders = ()
    folder = " / ".join(filter(None, (clean_name(part) for part in folders[-MAX_FOLDERS:])))
    if not folder:
        return name
    return f"{name} ({folder})" if name else folder


NAME_INDEX_FOLDERS = 2
"""Folders kept in the name index: the closest ones name the topic (``Finance/2024``); the ones
near the drive (``Users``, ``Desktop``) would match almost every file."""


def name_words(path: PurePath) -> str:
    """What the name index searches by words (Phase 3): the cleaned name, the extension and the
    closest folders. ``C:/Docs/Finance/Q3_budget.xlsx`` → ``Q3 budget xlsx Docs Finance``."""
    inside = path.parent.parts[1:] if path.anchor else path.parent.parts  # not the drive (C:\)
    folders = [clean_name(part) for part in inside[-NAME_INDEX_FOLDERS:]]
    parts = [clean_name(path.stem), path.suffix.lstrip("."), *folders]
    return " ".join(part for part in parts if part)


def bare_name(path: PurePath) -> str:
    """The cleaned name without its extension: what typos and exact matches are checked
    against. ``Q3_budget-final.pdf`` → ``Q3 budget final``."""
    return clean_name(path.stem)


def _split_camel_case(text: str) -> str:
    """Put a space where a lower-case letter meets an upper-case one (``myFile``), and before the
    last capital of an acronym followed by a word (``HTTPServer`` → ``HTTP Server``, but
    ``PDFs`` stays)."""
    out: list[str] = []
    for index, char in enumerate(text):
        if index > 0 and char.isupper():
            before = text[index - 1]
            after = text[index + 1] if index + 1 < len(text) else ""
            plural = after == "s" and not text[index + 2 : index + 3].islower()  # PDFs, URLsList
            if before.islower() or (before.isupper() and after.islower() and not plural):
                out.append(" ")
        out.append(char)
    return "".join(out)
