"""People who use the app never open a terminal: no text it can show tells them to."""

import ast
import re
from pathlib import Path

import deepsearch

PACKAGE = Path(deepsearch.__file__).parent
TERMINAL_ONLY = {"cli", "eval"}
"""These parts only run in a terminal."""
COMMAND = re.compile(
    r"\bdeepsearch(</?\w+>)? [a-z]|(?<!Reefk/)DeepSearch"
)  # the repo keeps its address
NOT_SHOWN = {"-m deepsearch app"}
"""What the shortcut starts."""
OLD_NAME_ALLOWED = {"setup.py", "setup.html", "takeover.py", "program_files.py"}
"""The installer takes over from the app's old name, so it has to say it."""


def shown_texts(source: str) -> list[str]:
    """The texts in ``source`` that aren't documentation, f-strings' fixed parts included."""
    tree = ast.parse(source)
    notes = {
        id(node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
    }
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in notes
    ]


def test_the_app_shows_no_terminal_command_and_no_old_name() -> None:
    found = [
        f"{path.relative_to(PACKAGE)}: {text}"
        for path in sorted(PACKAGE.rglob("*.py"))
        if path.relative_to(PACKAGE).parts[0] not in TERMINAL_ONLY
        and path.name not in OLD_NAME_ALLOWED
        for text in shown_texts(path.read_text(encoding="utf-8"))
        if COMMAND.search(text) and text not in NOT_SHOWN
    ]
    found += [
        path.name
        for kind in ("*.html", "*.js", "*.css")
        for path in PACKAGE.rglob(kind)
        if path.name not in OLD_NAME_ALLOWED and COMMAND.search(path.read_text(encoding="utf-8"))
    ]

    assert found == []
