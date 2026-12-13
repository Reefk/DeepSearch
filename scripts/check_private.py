"""Pre-commit check: nothing private goes into git (owner's rule, 2026-12-13).

It refuses a commit when a staged file:

- is a kind that is always private: the private test set (``eval/private/``), an index
  (``*.db``, ``*.usearch``, ``data/``), an environment file (``.env``), the vault; or
- contains, in its text or its path, a word from the local list ``.private-words`` (one word
  per line, ``#`` starts a comment, case doesn't matter): the owner's user name, email, personal
  folder names and so on. Binary files (pictures, PDFs) are searched too, as UTF-8 and UTF-16.

``.private-words`` is itself never committed (``.gitignore``): a list of private words in a
public repository would publish them. Without the file (CI, another clone), only the first rule
applies, and a warning says so.

Run by pre-commit with the staged files' paths; also ``uv run python scripts/check_private.py
<files>`` by hand.
"""

import fnmatch
import sys
from collections.abc import Sequence
from pathlib import Path

WORDS_FILE = Path(".private-words")

ALWAYS_PRIVATE = (
    "eval/private/*",
    "data/*",
    "*.db",
    "*.db-wal",
    "*.db-shm",
    "*.usearch",
    "*.npy",
    ".env",
    ".env.*",
    "*/.env",
    "*.gguf",
    "*.safetensors",
    "*.onnx",
    "*obsidian*/*",
    ".private-words",
)
"""Paths (with ``/``) that are never committed, whatever they hold."""


def load_words(path: Path) -> list[str]:
    if not path.is_file():
        return []
    words: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        word = line.split("#", 1)[0].strip()
        if word:
            words.append(word)
    return words


def problems(files: Sequence[str], words: Sequence[str]) -> list[str]:
    """What's wrong with each file, in plain words; empty when all are fine."""
    found: list[str] = []
    for name in files:
        posix = name.replace("\\", "/")
        if any(fnmatch.fnmatch(posix.lower(), pattern) for pattern in ALWAYS_PRIVATE):
            found.append(f"{name}: this kind of file is private and never committed")
            continue
        for word in words:
            if word.lower() in posix.lower():
                found.append(f"{name}: its path contains a private word ({word!r})")
        found.extend(f"{name}: {issue}" for issue in _content_issues(Path(name), words))
    return found


def _content_issues(path: Path, words: Sequence[str]) -> list[str]:
    try:
        data = path.read_bytes()
    except OSError:
        return []  # deleted in this commit: nothing to upload
    lowered_text = data.decode("utf-8", errors="ignore").lower()
    issues: list[str] = []
    for word in words:
        lowered = word.lower()
        if lowered in lowered_text:
            line = lowered_text[: lowered_text.index(lowered)].count("\n") + 1
            issues.append(f"line {line} contains a private word ({word!r})")
        elif word.encode("utf-16-le") in data or lowered.encode("utf-16-le") in data.lower():
            issues.append(f"contains a private word ({word!r}) in UTF-16")
    return issues


def main(argv: Sequence[str], words_file: Path = WORDS_FILE) -> int:
    words = load_words(words_file)
    if not words:
        sys.stderr.write(
            f"check-private: no {words_file} here, so only private file kinds are checked.\n"
        )
    found = problems(argv, words)
    for problem in found:
        sys.stderr.write(f"check-private: {problem}\n")
    if found:
        sys.stderr.write(
            "check-private: commit refused. Remove the private text or file (or unstage it).\n"
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
