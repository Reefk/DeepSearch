"""The crash log: ``crash.log`` in the per-user folder, for the long-running parts (the desktop app
and ``deepsearch serve``). Started from the desktop icon, the app has no console, so without this
file an error would vanish.

It records crashes (an error nothing caught, on any thread) and errors the code logs (``ERROR``
and up, e.g. "the tray icon couldn't start"), from DeepSearch and the libraries it runs.

**Privacy (owner's decision, 2026-12-13):** the owner's files and searches are private, so an
entry holds only

- the time, the level and the logger's name;
- the log message's *template*, the fixed text in the code ("Tray message %#x failed"), never the
  values filled into it;
- for an error: its type, and where it happened (file, line and function, for each step of the
  stack, and for the errors that led to it).

The error's own message is left out: it can hold a file name, a path or a search ("No such file:
'...'"). So are the source lines and the variables.

The file is capped (``MAX_BYTES``, plus one older copy), so it never grows big.
"""

import logging
import logging.handlers
import sys
import threading
import traceback
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from types import TracebackType

CRASH_LOG_NAME = "crash.log"
MAX_BYTES = 1_000_000
BACKUPS = 1
CRASH = "Unhandled error"
"""The template of a crash entry."""

log = logging.getLogger(__name__)


class SafeFormatter(logging.Formatter):
    """Writes an entry with no data in it: see the module's docstring."""

    def format(self, record: logging.LogRecord) -> str:
        when = datetime.fromtimestamp(record.created).astimezone().isoformat(timespec="seconds")
        template = record.msg if isinstance(record.msg, str) else type(record.msg).__name__
        lines = [f"{when} {record.levelname} {record.name}: {template}"]
        if record.exc_info and record.exc_info[1] is not None:
            lines.extend(error_lines(record.exc_info[1]))
        return "\n".join(lines)


def error_lines(error: BaseException) -> list[str]:
    """The error's type and stack, and those of the errors that led to it, without messages."""
    chain: list[BaseException] = []
    current: BaseException | None = error
    while current is not None and current not in chain and len(chain) < 10:
        chain.append(current)
        current = current.__cause__ or current.__context__
    lines: list[str] = []
    for number, step in enumerate(reversed(chain)):  # the first cause first, like Python does
        if number:
            lines.append("  which led to:")
        kind = type(step)
        lines.append(f"  {kind.__module__}.{kind.__qualname__}")
        for frame in traceback.extract_tb(step.__traceback__):
            lines.append(f"    {short_path(frame.filename)}, line {frame.lineno}, in {frame.name}")
    return lines


def short_path(filename: str) -> str:
    """A code file's path from its package on (``deepsearch/cli/app.py``,
    ``uvicorn/server.py``), so the log doesn't hold the folders it is installed in."""
    parts = Path(filename).parts
    for marker in ("site-packages", "src", "Lib", "lib"):
        if marker in parts:
            index = len(parts) - 1 - parts[::-1].index(marker)
            if index + 1 < len(parts):
                return "/".join(parts[index + 1 :])
    return "/".join(parts[-2:])


@dataclass
class _State:
    handler: logging.Handler | None = None
    path: Path | None = None
    hooked: bool = False


_state = _State()
_lock = threading.Lock()


def install(app_folder: Path) -> Path:
    """Start writing ``crash.log`` in ``app_folder``. Safe to call again: the log moves to the new
    folder, and the hooks are set only once. Returns the file's path (it is made at the first
    entry)."""
    path = app_folder / CRASH_LOG_NAME
    with _lock:
        if _state.path != path:
            _remove_handler()
            app_folder.mkdir(parents=True, exist_ok=True)
            handler = logging.handlers.RotatingFileHandler(
                path, maxBytes=MAX_BYTES, backupCount=BACKUPS, encoding="utf-8", delay=True
            )
            handler.setLevel(logging.ERROR)
            handler.setFormatter(SafeFormatter())
            logging.getLogger().addHandler(handler)
            _state.handler, _state.path = handler, path
        if not _state.hooked:
            _hook()
            _state.hooked = True
    return path


def uninstall() -> None:
    """Stop writing the log (tests). The hooks stay; with no log they only pass errors on."""
    with _lock:
        _remove_handler()


def last_entry(app_folder: Path) -> datetime | None:
    """When the crash log was last written, if it exists."""
    path = app_folder / CRASH_LOG_NAME
    try:
        return datetime.fromtimestamp(path.stat().st_mtime).astimezone()
    except OSError:
        return None


def _remove_handler() -> None:
    if _state.handler is not None:
        logging.getLogger().removeHandler(_state.handler)
        _state.handler.close()
    _state.handler, _state.path = None, None


def _hook() -> None:
    """Write crashes to the log, then hand them on to the hooks that were there (which print
    the full error to the console, when there is one)."""
    before_main = sys.excepthook
    before_thread = threading.excepthook

    def on_crash(kind: type[BaseException], error: BaseException, tb: TracebackType | None) -> None:
        if not issubclass(kind, KeyboardInterrupt):  # Ctrl+C is how `serve` stops
            log.critical(CRASH, exc_info=(kind, error, tb))
        before_main(kind, error, tb)

    def on_thread_crash(args: threading.ExceptHookArgs) -> None:
        if args.exc_value is not None and not issubclass(args.exc_type, SystemExit):
            log.critical(CRASH, exc_info=(args.exc_type, args.exc_value, args.exc_traceback))
        before_thread(args)

    sys.excepthook = on_crash
    threading.excepthook = on_thread_crash
