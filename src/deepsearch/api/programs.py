"""Which files Windows would *run* instead of open. A result like that is shown in its folder: a
press on Enter in a search box should never start a program that happened to match.

Programs always run. Scripts depend on the computer: ``.js`` runs in Windows' own script host
unless an editor took it over, and ``.py`` runs once Python is installed. So for those Windows is
asked which program opens them.
"""

import ctypes
import sys
from pathlib import Path

PROGRAMS = frozenset(
    {
        *("com", "exe", "pif", "scr", "bat", "cmd", "cpl", "msc", "gadget", "jar"),
        *("msi", "msp", "msix", "msixbundle", "appx", "appxbundle", "appinstaller"),
        *("application", "appref-ms", "lnk", "url", "scf", "library-ms", "search-ms"),
        *("settingcontent-ms", "reg", "chm", "hta", "wsf", "wsh", "vbe", "jse"),
    }
)
SCRIPTS = frozenset(
    {"js", "vbs", "ps1", "psm1", "py", "pyc", "pyw", "pyz", "pyzw", "rb", "pl", "sh"}
)
RUNNERS = ("py", "pyw", "wscript", "cscript", "powershell", "pwsh", "mshta", "bash")
"""Programs that run a script handed to them (and every ``python...``)."""

_ASSOCSTR_EXECUTABLE = 2


def runs(path: Path) -> bool:
    """Whether opening ``path`` would start it as a program."""
    if sys.platform != "win32":
        return False
    # Windows ignores dots and spaces at the end of a name.
    kind = Path(path.name.rstrip(". ")).suffix.lower().lstrip(".")
    if kind in PROGRAMS:
        return True
    return kind in SCRIPTS and is_runner(opened_by(kind))


def is_runner(program: str | None) -> bool:
    """Whether ``program`` runs scripts. Not known: yes, to be safe."""
    if program is None:
        return True
    name = Path(program).stem.lower()
    return name in RUNNERS or name.startswith("python")


def opened_by(kind: str) -> str | None:
    """The program Windows opens ``.kind`` files with; ``None`` when it doesn't say."""
    if sys.platform != "win32":
        return None
    text = ctypes.create_unicode_buffer(1024)
    size = ctypes.c_ulong(len(text))
    failed = ctypes.windll.shlwapi.AssocQueryStringW(
        0, _ASSOCSTR_EXECUTABLE, f".{kind}", None, text, ctypes.byref(size)
    )
    return None if failed or not text.value else text.value
