"""Installing, updating and uninstalling DeepSearch (Phase 14, ADR-030).

:func:`handled` runs first in ``deepsearch app``. Opened from an extracted zip, it offers
to install that version, or to update the installed one. ``deepsearch uninstall`` is what Windows'
Settings → Apps runs. Both show one window (``setup.html``), which asks, shows the progress and says
how it ended. The page only shows a :class:`State` and sends back what was clicked.
"""

import logging
import os
import subprocess
import sys
import threading
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, replace
from enum import StrEnum
from pathlib import Path
from typing import Any

from deepsearch.core import paths
from deepsearch.desktop import installed, instance, program_files, shortcut
from deepsearch.desktop.program_files import ProgramFilesError

log = logging.getLogger(__name__)

PAGE = Path(__file__).with_name("setup.html")
SIZE = (560, 500)


class Kind(StrEnum):
    INSTALL = "install"
    UPDATE = "update"
    UNINSTALL = "uninstall"


@dataclass(frozen=True, slots=True)
class State:
    """What the window shows."""

    kind: Kind
    screen: str
    """``ask``, ``working``, ``done`` or ``failed``."""
    version: str
    old_version: str = ""
    folder: str = ""
    size_mb: int = 0
    step: str = ""
    share: float = 0.0
    error: str = ""


@dataclass(frozen=True, slots=True)
class Plan:
    kind: Kind
    source: Path
    """The folder this version runs from."""
    target: Path
    version: str
    old_version: str = ""


def plan_for(source: Path, target: Path) -> Plan | None:
    """What opening the program in ``source`` should offer. ``None``: nothing, because the same
    version or a newer one is installed."""
    version = program_files.version(source) or "0"
    installed_version = program_files.version(target) if program_files.is_ours(target) else None
    if installed_version is None:
        return Plan(Kind.INSTALL, source, target, version)
    if program_files.is_newer(version, installed_version):
        return Plan(Kind.UPDATE, source, target, version, installed_version)
    return None


def handled(arguments: Sequence[str]) -> bool:
    """Whether setup took care of this start, so the app shouldn't open here. Only for the app
    opened from an extracted zip by an ordinary user: tests and developers set their own folder."""
    if list(arguments) == [installed.REMOVE_ARGUMENT] and shortcut.is_portable():
        folder = Path(sys.executable).parent
        if installed.running_from(installed.program_folder()):
            version = program_files.version(folder) or "0"
            setup = Setup(Plan(Kind.UNINSTALL, folder, folder, version))
            show(setup)
            for moved in setup.moved:  # now this program is about to end
                _delete_later(moved)
            if setup.moved:
                # Python's normal end would look for files that are gone now, and crash in .NET.
                logging.shutdown()
                os._exit(0)
        return True
    if list(arguments) != ["app"] or not shortcut.is_portable() or paths.has_own_folder():
        return False
    source, target = Path(sys.executable).parent, installed.program_folder()
    if installed.running_from(target) or not program_files.is_ours(source):
        return False
    program_files.recover(target)
    plan = plan_for(source, target)
    if plan is None:
        installed.start(target)
        return True
    if plan.kind is Kind.INSTALL and installed.runs_without_installing(source):
        return False
    setup = Setup(plan)
    show(setup)
    return not setup.run_from_here


class Setup:
    """The steps behind the window's buttons. Public methods are what the page may call; each
    returns at once, and the page asks for :meth:`state` until the work is done."""

    def __init__(self, plan: Plan) -> None:
        self._plan = plan
        self._lock = threading.Lock()
        self.run_from_here = False
        self.moved: list[Path] = []
        try:
            size = sum(program_files.read_list(plan.source).values())
        except ProgramFilesError:
            size = 0
        self._size = size
        self._state = State(
            plan.kind, "ask", plan.version, plan.old_version, str(plan.target), round(size / 1e6)
        )
        self._close: Callable[[], None] = lambda: None

    def state(self) -> dict[str, Any]:
        return asdict(self._state)

    def start(self, option: bool) -> None:
        """The main button. ``option``: the tick box (a Desktop shortcut; for an uninstall, delete
        the index too)."""
        with self._lock:
            if self._state.screen == "working":
                return
            self._show("working", step="Getting ready", share=0.0, error="")
        threading.Thread(target=self._work, args=(option,), name="deepsearch-setup").start()

    def skip(self) -> None:
        """The other button: run without installing, open the installed version, or cancel."""
        if self._plan.kind is Kind.INSTALL:
            installed.run_without_installing(self._plan.source)
            self.run_from_here = True
        elif self._plan.kind is Kind.UPDATE:
            installed.start(self._plan.target)
        self._close()

    def open_app(self) -> None:
        installed.start(self._plan.target)
        self._close()

    def close(self) -> None:
        self._close()

    def _show(self, screen: str, **changes: Any) -> None:
        self._state = replace(self._state, screen=screen, **changes)

    def _work(self, option: bool) -> None:
        try:
            if not instance.close_running(paths.app_dir()):
                raise ProgramFilesError(
                    "DeepSearch is still open. Quit it from its icon near the clock (right-click, "
                    "Quit), then press Try again."
                )
            if self._plan.kind is Kind.UNINSTALL:
                self._uninstall(delete_data=option)
            else:
                self._install(desktop=option if self._plan.kind is Kind.INSTALL else None)
        except Exception as exc:
            log.exception("Setup failed")
            known = isinstance(exc, ProgramFilesError)
            self._show("failed", error=str(exc) if known else f"Windows refused a step: {exc}")
        else:
            self._show("done", share=1.0)

    def _install(self, *, desktop: bool | None) -> None:
        def on_share(share: float) -> None:
            self._show("working", step="Copying the program", share=share * 0.95)

        program_files.install(self._plan.source, self._plan.target, on_share)
        self._show("working", step="Adding the shortcuts", share=0.97)
        installed.make_links(self._plan.target, desktop=desktop)
        installed.register(self._plan.target, self._plan.version, self._size)

    def _uninstall(self, *, delete_data: bool) -> None:
        if delete_data:
            self._show("working", step="Deleting the index and settings", share=0.1)
            try:
                installed.delete_data()
            except PermissionError as exc:
                raise ProgramFilesError(
                    "The index is in use. DeepSearch may still be indexing in the background: try "
                    "again when it has finished."
                ) from exc
        self._show("working", step="Removing the program", share=0.5)
        self.moved += program_files.delete(self._plan.target)
        installed.delete_links()
        installed.unregister()


def _delete_later(folder: Path) -> None:
    """Delete the Temp folder with this running program's last files, once it has ended. ``folder``
    was just made by us; if this fails, Windows' own clean-up of Temp takes it."""
    command = f'ping -n 20 127.0.0.1 >nul & rd /s /q "{folder}"'
    if sys.platform == "win32" and "%" not in str(folder):
        subprocess.Popen(
            f'cmd.exe /d /s /c "{command}"',
            cwd=folder.parent,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )


def show(setup: Setup) -> None:
    """The setup window, until it is closed."""
    import webview

    window = webview.create_window(
        "DeepSearch Setup",
        html=PAGE.read_text(encoding="utf-8"),
        js_api=setup,
        width=SIZE[0],
        height=SIZE[1],
        resizable=False,
        background_color="#f5f4ee",
    )
    assert window is not None
    setup._close = window.destroy  # pyright: ignore[reportPrivateUsage]
    window.events.closing += lambda: setup.state()["screen"] != "working"
    icon = shortcut.write_icon(paths.app_dir())

    def in_front() -> None:  # of the folder it was opened from
        # Earlier, asking for the handle can hang both threads (``app._window_handle``).
        shown = window.events.before_show.wait(10)
        if sys.platform == "win32" and shown and window.native is not None:
            from deepsearch.desktop import winapi

            winapi.raise_window(int(window.native.Handle.ToInt64()))

    # Not pywebview's ``on_top``: switching it off again while the page loads hangs the window.
    webview.start(in_front, private_mode=True, icon=str(icon))
