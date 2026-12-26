"""The ``deepsearch`` command-line entry point.

``index`` and ``search`` load the embedding model from the local cache. ``stats``, ``--version`` and
``--help`` never import torch (~9 s): ``models/sentence_transformer.py`` imports it only when a
model is loaded.

Results go to stdout; progress, warnings and errors go to stderr, so ``deepsearch search ... > out``
saves only the results.
"""

import contextlib
import io
import sqlite3
import sys
import time
from collections.abc import Callable, Iterator
from datetime import date, datetime
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, NoReturn

import typer
from rich.console import Console
from rich.progress import (
    BarColumn,
    DownloadColumn,
    Progress,
    SpinnerColumn,
    TextColumn,
    TimeElapsedColumn,
    TransferSpeedColumn,
)
from rich.text import Text

from deepsearch import __version__
from deepsearch.api.client import ServiceUnavailableError, find_service
from deepsearch.api.schemas import MAX_TOP, SearchResponse
from deepsearch.cli import output
from deepsearch.core import crash_log, paths
from deepsearch.core.config import ConfigError, Settings, config_file_for_writing, load_settings
from deepsearch.core.priority import full_speed
from deepsearch.eval.compare import GATED, LABELS, CompareError, compare, drops, latency
from deepsearch.eval.pool import (
    KEYWORDS,
    NAMES,
    Hit,
    SheetError,
    apply_marks,
    dump_queries,
    keyword_hits,
    marks_from_queries,
    merge,
    name_hits,
    read_sheet,
    search_corpus,
    write_sheet,
)
from deepsearch.eval.queries import QueryFileError, load_queries
from deepsearch.eval.report import read_json, safe_name, write_report
from deepsearch.eval.runner import run_eval
from deepsearch.ingest.photos import PhotoReport
from deepsearch.ingest.pipeline import IndexingError, IndexReport, index_folders
from deepsearch.models.embedder import Embedder
from deepsearch.models.loader import (
    load_embedder,
    load_image_model,
    load_page_reader,
    load_translator,
)
from deepsearch.models.onnx import download_onnx_model
from deepsearch.models.registry import ModelError, get_model
from deepsearch.models.sentence_transformer import download_model
from deepsearch.search import factory, trust
from deepsearch.search.filtered import date_label, search_filtered, type_label
from deepsearch.search.query_parser import parse
from deepsearch.search.query_words import CATEGORY_EXTENSIONS
from deepsearch.search.semantic import SearchError
from deepsearch.store import catalog, maintenance
from deepsearch.store.db import StoreError, connect

if TYPE_CHECKING:  # the web stack loads only for the commands that use it
    from deepsearch.api.library import Library
    from deepsearch.api.service import SearchService
    from deepsearch.models.download import Bytes

EXIT_INTERRUPTED = 130
"""The usual exit code after Ctrl+C."""

app = typer.Typer(
    name="deepsearch",
    help="Local, bilingual (Hebrew + English) file search by content and meaning.",
    no_args_is_help=True,
    add_completion=False,
)


def _print_version(value: bool) -> None:
    """Eager ``--version`` callback: print and stop before any command runs."""
    if value:
        typer.echo(f"deepsearch {__version__}")
        raise typer.Exit


@app.callback()
def main(
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            callback=_print_version,
            is_eager=True,
            help="Show the version and exit.",
        ),
    ] = False,
) -> None:
    """DeepSearch command-line interface."""
    _utf8_output()


def _utf8_output() -> None:
    """Write UTF-8 when the output is a pipe or a file. A Windows console takes any text already,
    but a pipe uses the system code page (cp1255 on the owner's machine), which can't encode e.g.
    "é" in a file name, and printing it would crash."""
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper) and stream.encoding.lower() not in (
            "utf-8",
            "utf8",
        ):
            stream.reconfigure(encoding="utf-8", errors="replace")


@app.command()
def index(
    folders: Annotated[
        list[Path] | None,
        typer.Argument(
            help="Folders to index. Default: the folders under index.roots in config.yaml.",
            show_default=False,
        ),
    ] = None,
    profile: Annotated[
        bool,
        typer.Option("--profile", help="Show where the time went: seconds per stage."),
    ] = False,
) -> None:
    """Index folders: new and changed files are read and embedded, unchanged ones are skipped.

    Files deleted from these folders leave the index. A folder that can't be reached (e.g. an
    unplugged drive) keeps its files in the index, and so do files OneDrive made online-only
    (nothing is downloaded).
    """
    out, err = _consoles()
    settings = _settings(err)
    roots = [folder.expanduser().resolve() for folder in (folders or settings.index.roots)]
    if not roots:
        _fail(
            err,
            "No folders to index. Name them, e.g. `deepsearch index C:\\Users\\me\\Documents`, "
            "or list them under index.roots in config.yaml.",
        )
    embedder = _load_model(err, settings)
    started = time.monotonic()
    conn = _open_database(err, settings)
    try:
        report = _index_with_progress(roots, conn, embedder, settings, err)
        free = maintenance.free_bytes(conn)
    except KeyboardInterrupt:
        message = (
            "Stopped. The files done so far are saved; run `deepsearch index` again to continue."
        )
        _print(err, [Text(message, style="yellow")])
        raise typer.Exit(EXIT_INTERRUPTED) from None
    except (IndexingError, StoreError, sqlite3.Error, OSError) as exc:
        _fail(err, str(exc))
    finally:
        conn.close()
    _print(out, output.index_report(report, time.monotonic() - started))
    if profile:
        _print(out, output.profile(report))
    db_bytes = maintenance.size_on_disk(settings.storage.db_path.resolve())
    _print(out, output.compact_hint(free, db_bytes))
    if len(report.missing_roots) == len(roots):
        raise typer.Exit(1)  # nothing could be indexed


class SearchMode(StrEnum):
    SEMANTIC = "semantic"
    LEXICAL = "lexical"
    HYBRID = "hybrid"


@app.command()
def search(
    query: Annotated[str, typer.Argument(help="What to look for, in your own words.")],
    top: Annotated[
        int, typer.Option("--top", "-n", min=1, max=100, help="How many files to show.")
    ] = 10,
    mode: Annotated[
        SearchMode | None,
        typer.Option(
            "--mode",
            help="semantic: by meaning; lexical: by words (no model); hybrid: both. "
            "Default: search.mode in config.yaml.",
            show_default=False,
        ),
    ] = None,
    no_service: Annotated[
        bool,
        typer.Option("--no-service", help="Search here even when `deepsearch serve` is running."),
    ] = False,
    no_filters: Annotated[
        bool,
        typer.Option("--no-filters", help='Search for types and dates ("PDF", "last week") too.'),
    ] = False,
) -> None:
    """Find the files that best match QUERY, best first: by meaning, by words, or both.

    When `deepsearch serve` is running on the same index, it answers (in milliseconds: its model
    is already loaded); otherwise this command loads the model itself."""
    out, err = _consoles()
    settings = _settings(err)
    if mode is not None:
        chosen = settings.search.model_copy(update={"mode": mode.value})
        settings = settings.model_copy(update={"search": chosen})
    _require_database(err, settings)  # before loading the model, which takes seconds
    if not no_service and top <= MAX_TOP:
        answer = _search_through_service(settings, query, top, mode, filters=not no_filters)
        if answer is not None:
            if answer.understood is not None:
                labels = answer.understood.type_label, answer.understood.date_label
                _print(out, output.understood(*labels))
            if answer.no_answer and answer.results:
                _print(out, output.no_answer())
            _print(out, output.service_hits(answer.results))
            if answer.outside:
                _print(out, [output.OUTSIDE, *output.service_hits(answer.outside)])
            return
    parsed = parse(query, date.today())
    filtered = settings.search.understand and not no_filters
    filtered = filtered and not parsed.file_filter().is_empty
    embedder = _load_model(err, settings) if factory.needs_model(settings.search) else None
    conn = _open_database(err, settings)
    try:
        search = factory.open_search(
            conn,
            settings,
            embedder,
            image_model=load_image_model(settings),
            translate=load_translator(settings, background=False),
        )
        if filtered:
            sure = None if embedder is None else trust.sure_for(embedder.spec.name, embedder.dims)
            wanted = not set(parsed.ext).isdisjoint(CATEGORY_EXTENSIONS["image"])
            answered = search_filtered(conn, search, parsed, top, sure=sure, photos_wanted=wanted)
            found, judged, outside = answered.found, answered.everything, answered.outside
        else:
            found = judged = factory.ranked(search, query, top)
            outside = []
    except (SearchError, StoreError, sqlite3.Error) as exc:
        _fail(err, str(exc))
    finally:
        conn.close()
    rule = factory.no_answer_rule(settings, embedder)
    words = parsed.text if filtered else query
    if filtered:
        dates = date_label(parsed.date_from, parsed.date_to)
        _print(out, output.understood(type_label(parsed.ext), dates))
    no_answer = (
        rule is not None
        and judged is not None
        and rule.hides(trust.signals(judged.lists, judged.coverage))
    )
    if found.hits and no_answer:
        _print(out, output.no_answer())
    _print(out, output.hits(found.hits, words))
    if outside and not no_answer:
        _print(out, [output.OUTSIDE, *output.hits(outside, words)])


@app.command()
def stats() -> None:
    """Show what is indexed: files, chunks, sizes on disk and the model. Doesn't load the model."""
    out, err = _consoles()
    settings = _settings(err)
    db_path = settings.storage.db_path.resolve()
    if not db_path.exists():
        _print(out, [Text(f"Nothing is indexed yet (no database at {db_path}).")])
        return
    conn = _open_database(err, settings)
    try:
        summary = catalog.summary(conn)
        model = catalog.index_model(conn)
    except (StoreError, sqlite3.Error) as exc:
        _fail(err, str(exc))
    finally:
        conn.close()
    vectors_path = settings.storage.vectors_path.resolve()
    lines = output.stats(
        summary,
        model,
        db_path=db_path,
        db_bytes=_size(db_path) + _size(db_path.with_name(db_path.name + "-wal")),
        vectors_path=vectors_path,
        vectors_bytes=_size(vectors_path) if vectors_path.exists() else None,
    )
    _print(out, lines)


@app.command()
def serve(
    port: Annotated[
        int | None,
        typer.Option("--port", help="Port on 127.0.0.1. Default: service.port in config.yaml."),
    ] = None,
) -> None:
    """Run the local service that the search window uses: loads the model once and keeps it in
    memory, so searches take milliseconds. Answers only on this computer (127.0.0.1), with a new
    secret token at every start. Stop it with Ctrl+C."""
    # Imported here, not at the top: the other commands (and --help) don't need the web stack.
    import uvicorn

    from deepsearch.api import service_file
    from deepsearch.api.app import create_app
    from deepsearch.api.security import new_token
    from deepsearch.api.service import SearchService

    crash_log.install(paths.app_dir())  # it runs for long: keep a record of what breaks
    full_speed()  # its console window is usually behind others
    out, err = _consoles()
    settings = _settings(err)
    chosen = port or settings.service.port
    # No index yet is fine: the page's Settings panel adds folders and builds it.
    embedder = _load_model(err, settings) if factory.needs_model(settings.search) else None
    token = new_token()
    service = SearchService(
        settings,
        embedder,
        image_model=load_image_model(settings),
        translate=load_translator(settings, background=True),
    )
    service.warm_up()
    library = _library(service)
    api = create_app(service, token=token, port=chosen, library=library)
    service_file.write(chosen, token)
    library.keep_up_to_date()  # a check at the start and daily, and the watcher (ADR-023)
    _print(
        out,
        [
            Text(f"DeepSearch is running at http://127.0.0.1:{chosen} (Ctrl+C to stop)."),
            Text(f"Search page: http://127.0.0.1:{chosen}/?token={token}"),
            Text("(The link works until the service stops; don't share it.)", style="dim"),
        ],
    )
    try:
        # access_log=False: request lines can hold query text, which is never logged.
        uvicorn.run(api, host="127.0.0.1", port=chosen, access_log=False, log_level="warning")
    finally:
        service_file.remove()
        library.quit(STOP_TIMEOUT)  # a run in progress saves what it has done
        service.close()


@app.command(name="app")
def desktop_app(
    hidden: Annotated[
        bool,
        typer.Option("--hidden", help="Start in the tray only; the shortcut opens the window."),
    ] = False,
) -> None:
    """Run DeepSearch as a desktop app (Windows): a search window that a global shortcut
    (Ctrl+Shift+Space; desktop.hotkey in config.yaml) or the tray icon opens. It keeps running in
    the tray; quit it from the tray icon's menu. `deepsearch search` uses it like `serve`."""
    from deepsearch.desktop import problem

    crash_log.install(paths.app_dir())  # from the desktop icon there is no console to show errors
    running = False

    def on_running() -> None:
        nonlocal running
        running = True

    try:
        _run_desktop_app(hidden, on_running)
    except _Failure as exc:
        problem.show(f"DeepSearch couldn't start.\n\n{exc.message}")
        raise
    except Exception:
        text = problem.STOPPED if running else problem.CANT_START
        problem.show(text.format(log=paths.app_dir() / crash_log.CRASH_LOG_NAME))
        raise


def _run_desktop_app(hidden: bool, on_running: Callable[[], None]) -> None:
    """``deepsearch app`` itself; ``on_running`` is called once the app is up."""
    from deepsearch.desktop import app as desktop
    from deepsearch.desktop.hotkey import HotkeyError, parse_hotkey

    out, err = _consoles()
    settings = _settings(err)
    try:
        hotkey = parse_hotkey(settings.desktop.hotkey)
    except HotkeyError as exc:
        _fail(err, f"desktop.hotkey in config.yaml: {exc}")
    if desktop.open_running():  # before the model loads: a second click opens the window at once
        _print(out, [Text("DeepSearch is already running: its window is opening.")])
        return
    from deepsearch.desktop import shortcut

    shortcut.first_start(paths.app_dir())  # the portable build's Desktop and Start menu icons
    # No index yet is fine: the window opens on Settings to add folders. No model yet is fine
    # too (a first run, ADR-025): the app downloads it, searching by words and names meanwhile.
    from deepsearch.api.model_setup import needs_download

    model_coming = factory.needs_model(settings.search) and needs_download(settings)
    needed = factory.needs_model(settings.search) and not model_coming
    embedder = _load_model(err, settings) if needed else None

    def started(state: desktop.Started) -> None:
        on_running()
        lines = [Text(f"DeepSearch is running. Press {hotkey.label} to search.")]
        if not state.hotkey_registered:
            lines = [
                Text(
                    f"DeepSearch is running, but {hotkey.label} is taken by another app: open "
                    "the window from the tray icon, or set desktop.hotkey in config.yaml.",
                    style="yellow",
                )
            ]
        lines.append(Text("Quit from the tray icon's menu.", style="dim"))
        _print(out, lines)

    try:
        desktop.run(
            settings,
            embedder,
            hotkey=hotkey,
            start_hidden=hidden,
            on_started=started,
            make_library=_library,
            model_coming=model_coming,
        )
    except desktop.AppError as exc:
        _fail(err, str(exc))


@app.command(name="mcp")
def mcp() -> None:
    """For AI assistants such as Claude, which start it themselves (MCP): passes their searches to
    the running app. Turn it on in the app: Settings, AI assistants."""
    from deepsearch.mcp.tools import main

    main()


@app.command(name="desktop-icon")
def desktop_icon(
    start_menu: Annotated[
        bool,
        typer.Option("--start-menu/--no-start-menu", help="Also add it to the Start menu."),
    ] = True,
) -> None:
    """Put a DeepSearch icon on the Desktop (and in the Start menu) that starts the desktop app
    with a double-click (Windows). Run it again after moving the project or its environment."""
    from deepsearch.desktop import shortcut

    out, err = _consoles()
    if sys.platform != "win32":
        _fail(err, "Desktop icons are made on Windows only, like the desktop app.")
    app_folder = paths.app_dir()
    folders = shortcut.FOLDERS if start_menu else ("Desktop",)
    try:
        made = shortcut.make_links(app_folder, shortcut.launch(app_folder), folders)
    except (shortcut.ShortcutError, OSError) as exc:
        _fail(err, str(exc))
    lines = [Text(f"Made {link}") for link in made]
    lines.append(Text("Double-click it to start DeepSearch; click again to open its window."))
    _print(out, lines)


@app.command(name="move-index")
def move_index() -> None:
    """Move an index from before v0.4.0 (data/ under this folder) to where DeepSearch now keeps
    it: the per-user folder, or `storage:` in config.yaml. Refuses if an index is already there."""
    out, err = _consoles()
    settings = _settings(err, old_index_hint=False)
    old = paths.old_index(Path.cwd(), settings.storage.db_path)
    if old is None:
        _fail(err, f"No index from before v0.4.0 here (looked for {Path.cwd() / 'data'}).")
    new_db = settings.storage.db_path.resolve()
    try:
        maintenance.move_index(
            old, old.with_name(paths.VECTORS_NAME), new_db, settings.storage.vectors_path.resolve()
        )
    except (OSError, sqlite3.Error) as exc:
        _fail(err, f"Can't move the index: {exc}")
    _print(out, output.moved_index(old.parent, new_db.parent))


@app.command()
def compact() -> None:
    """Give the database's free space back to the disk: merge the keyword index and rewrite the
    file without its free pages. Needs free disk space of up to the database's size while it
    runs, and waits for a running `index` to finish."""
    out, err = _consoles()
    settings = _settings(err)
    _require_database(err, settings)
    db_path = settings.storage.db_path.resolve()
    conn = _open_database(err, settings)
    try:
        with err.status("Compacting the database..."):
            result = maintenance.compact(conn, db_path)
    except (StoreError, sqlite3.Error, OSError) as exc:
        _fail(err, f"Can't compact the database at {db_path}: {exc}")
    finally:
        conn.close()
    _print(out, output.compacted(result))


@app.command()
def doctor() -> None:
    """Check that DeepSearch can work here: the settings, the model, SQLite, the index (its
    health, and that its parts agree), free disk space and the crash log. Changes nothing.
    Fails if a check finds a problem."""
    from deepsearch.cli.doctor import Status, run_checks

    out, err = _consoles()
    with err.status("Checking (a large index takes a little while)..."):
        checks = run_checks()
    styles = {
        Status.OK: "green",
        Status.WARNING: "yellow",
        Status.PROBLEM: "red",
        Status.SKIPPED: "dim",
    }
    lines: list[Text] = []
    for check in checks:
        line = Text()
        line.append(f"{check.status.value:<8} ", style=styles[check.status])
        line.append(check.name, style="bold")
        line.append(f": {check.detail}")
        lines.append(line)
        if check.fix and check.status is not Status.OK:
            lines.append(Text(f"         {check.fix}", style="dim"))
    problems = sum(check.status is Status.PROBLEM for check in checks)
    warnings = sum(check.status is Status.WARNING for check in checks)
    if problems:
        lines.append(Text(f"{problems} problem(s) to fix.", style="red"))
    elif warnings:
        lines.append(Text(f"Everything works; {warnings} warning(s) to look at.", style="yellow"))
    else:
        lines.append(Text("Everything works.", style="green"))
    _print(out, lines)
    if problems:
        raise typer.Exit(1)


@app.command()
def purge(
    models: Annotated[
        bool, typer.Option("--models", help="Also delete DeepSearch's downloaded models.")
    ] = False,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Don't ask; delete.")] = False,
) -> None:
    """Delete what DeepSearch made: the index and the crash log (and with --models, its models),
    to start again from zero. Never your own files; config.yaml and the desktop icon stay. Lists
    what it will delete and asks first."""
    from deepsearch.cli import purge as purging
    from deepsearch.store.run_lock import RunLockedError, run_lock

    out, err = _consoles()
    settings = _settings(err, old_index_hint=False)
    db_path = settings.storage.db_path
    running = (
        "DeepSearch is running: quit it from its tray icon (or stop `deepsearch serve`) first."
    )
    if find_service(db_path) is not None:
        _fail(err, running)
    if db_path.is_file():
        try:
            with run_lock(db_path):
                pass  # free: no indexing run is using the index
        except RunLockedError:
            _fail(err, f"An indexing run is using the index. {running}")
    items = purging.index_items(settings, paths.app_dir())
    if models:
        items += purging.model_items()
    if not items:
        _print(out, [Text("Nothing to delete: DeepSearch has no index or models here.")])
        return
    lines = [Text("This deletes:")]
    for item in items:
        what = f"the model {item.model} ({item.path})" if item.model else str(item.path)
        lines.append(Text(f"  {what}  {_megabytes(item.size)}"))
    lines.append(
        Text("Your own files are never touched; config.yaml and the desktop icon stay.", "dim")
    )
    _print(out, lines)
    if not yes and not typer.confirm("Delete these?", default=False):
        _print(out, [Text("Nothing was deleted.")])
        return
    try:
        freed = purging.delete(items)
    except OSError as exc:
        _fail(err, f"Couldn't delete everything ({exc}). Is DeepSearch still running?")
    _print(out, [Text(f"Deleted. {_megabytes(freed)} freed.", style="green")])


def _megabytes(size: int) -> str:
    return f"{size / 1e6:,.1f} MB"


@contextlib.contextmanager
def _download_bar() -> Iterator[Callable[[Bytes], None]]:
    """A progress bar for a model download, on stderr; gone once it ends."""
    _, err = _consoles()
    columns = (
        TextColumn("Downloading"),
        BarColumn(),
        DownloadColumn(),
        TransferSpeedColumn(),
    )
    with Progress(*columns, console=err, transient=True) as bar:
        task = bar.add_task("download", total=None)

        def report(now: Bytes) -> None:
            if now.total:  # 0: everything is in the cache already
                bar.update(task, total=now.total, completed=now.shown)

        yield report


def _consoles() -> tuple[Console, Console]:
    """stdout for results, stderr for progress and errors. Made per command, so they write to the
    streams of the moment (tests swap them)."""
    return Console(highlight=False), Console(stderr=True, highlight=False)


def _print(console: Console, lines: list[Text]) -> None:
    for line in lines:
        console.print(line, soft_wrap=True)  # soft wrap: never break a path in two


class _Failure(typer.Exit):
    """The command ended with an error, already printed; the desktop app shows it too."""

    def __init__(self, message: str) -> None:
        super().__init__(1)
        self.message = message


def _fail(err: Console, message: str) -> NoReturn:
    _print(err, [Text(f"Error: {message}", style="red")])
    raise _Failure(message)


def _search_through_service(
    settings: Settings, query: str, top: int, mode: SearchMode | None, *, filters: bool = True
) -> SearchResponse | None:
    """The results from a running service on this index, or ``None`` to search here: no service,
    another index, or any failure (a crashed service never breaks the command)."""
    client = find_service(settings.storage.db_path)
    if client is None:
        return None
    try:
        return client.answer(query, top=top, mode=mode.value if mode else None, filters=filters)
    except ServiceUnavailableError:
        return None


def _settings(err: Console, *, old_index_hint: bool = True) -> Settings:
    try:
        settings = load_settings()
    except ConfigError as exc:
        _fail(err, str(exc))
    old = paths.old_index(Path.cwd(), settings.storage.db_path)
    if old_index_hint and old is not None:
        _print(err, output.old_index_hint(old.parent, settings.storage.db_path.resolve().parent))
    return settings


def _load_embedder(settings: Settings) -> Embedder:
    """The configured model, from the local cache (``deepsearch models download`` puts it there).
    Tests replace this function with one that returns a fake model."""
    return load_embedder(settings)


STOP_TIMEOUT = 60.0
"""Seconds a stopping service waits for a run to save its last file."""


def _library(service: SearchService) -> Library:
    """Folder settings and background indexing for ``serve`` and ``app``. Indexing runs in a
    worker process (ADR-023) that loads the model itself and reads the settings the app saves."""
    from deepsearch.api.indexer import Indexer
    from deepsearch.api.library import Library
    from deepsearch.api.model_setup import ModelSetup
    from deepsearch.ingest.worker import WorkerProcess, worker_env

    config_file = config_file_for_writing()
    model = None
    if service.waiting_for_model:  # a first run: the model downloads in the background
        model = ModelSetup(lambda: service.settings, attach=service.attach_embedder)
    indexer = Indexer(
        settings=lambda: service.settings,
        start_worker=lambda: WorkerProcess(worker_env(config_file)),
        wait_for_model=model.wait if model is not None else None,
    )
    return Library(service, indexer, config_file, model)


def _load_model(err: Console, settings: Settings) -> Embedder:
    try:
        with err.status("Loading the model..."):
            return _load_embedder(settings)
    except ModelError as exc:
        _fail(err, str(exc))


def _require_database(err: Console, settings: Settings) -> None:
    path = settings.storage.db_path.resolve()
    if not path.exists():
        _fail(
            err,
            f"Nothing is indexed yet (no database at {path}). "
            "Run `deepsearch index <folder>` first.",
        )


def _open_database(err: Console, settings: Settings) -> sqlite3.Connection:
    try:
        return connect(settings.storage.db_path, hebrew_prefixes=settings.search.hebrew_prefixes)
    except (StoreError, sqlite3.Error, OSError) as exc:
        _fail(err, f"Can't open the database at {settings.storage.db_path.resolve()}: {exc}")


def _index_with_progress(
    roots: list[Path],
    conn: sqlite3.Connection,
    embedder: Embedder,
    settings: Settings,
    err: Console,
) -> IndexReport:
    columns = (SpinnerColumn(), TextColumn("{task.description}"), TimeElapsedColumn())
    # Live only in a terminal: in a pipe or a log file it would leave blank lines behind.
    live = err.is_terminal
    with Progress(*columns, console=err, transient=True, disable=not live) as progress:
        task = progress.add_task("Looking for files...", total=None)

        def show(path: Path, report: IndexReport) -> None:
            progress.update(task, description=output.progress(path, report))

        def show_photos(photos: PhotoReport) -> None:
            progress.update(task, description=f"Photos: {photos.embedded} looked at")

        return index_folders(
            roots,
            conn=conn,
            embedder=embedder,
            settings=settings,
            on_file=lambda found, report: show(found.path, report),
            on_embedded=show,
            image_model=load_image_model(settings),
            on_photo=show_photos,
            page_reader=load_page_reader(settings),
        )


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except FileNotFoundError:
        return 0


eval_app = typer.Typer(
    help="Score search on queries with known answers (ROADMAP Phase 2).",
    no_args_is_help=False,
)
app.add_typer(eval_app, name="eval")


@eval_app.callback(invoke_without_command=True)
def evaluate(
    ctx: typer.Context,
    queries: Annotated[
        Path | None,
        typer.Option(
            "--queries", help="The queries file (.jsonl), e.g. eval/queries/fixture-en.jsonl."
        ),
    ] = None,
    corpus: Annotated[
        Path | None,
        typer.Option("--corpus", help="The folder the queries' relevant files are under."),
    ] = None,
    config: Annotated[
        Path | None,
        typer.Option("--config", help="A config.yaml to evaluate. Default: the usual one."),
    ] = None,
    name: Annotated[
        str | None,
        typer.Option(
            "--name", help="Name of the run in the report. Default: the --config file's name."
        ),
    ] = None,
    out: Annotated[
        Path | None,
        typer.Option(
            "--out",
            help="Folder for the reports. Default: reports/ next to the queries' folder.",
        ),
    ] = None,
    index: Annotated[
        str | None,
        typer.Option(
            "--index",
            help="The cached index to use, by name. Default: the run's name. Runs that differ "
            "only in their search settings can share one, e.g. in an ablation.",
        ),
    ] = None,
    today: Annotated[
        datetime | None,
        typer.Option(
            "--today",
            formats=["%Y-%m-%d"],
            help='The day "last week" in a query is counted from. Default: the real date.',
        ),
    ] = None,
) -> None:
    """Index the corpus, run every query and write a report (Markdown + JSON).

    The index is kept in cache/<name>/ (or cache/<index>/) next to the queries' folder
    (eval/cache/ for eval/queries/), so a second run only checks the files. The reports hold
    the queries and file paths: a private queries file (eval/private/queries/) gets its reports
    in eval/private/.
    """
    if ctx.invoked_subcommand is not None:
        return
    out_console, err = _consoles()
    if queries is None or corpus is None:
        _fail(
            err,
            "Give the queries and the corpus, e.g. `deepsearch eval --queries "
            "eval/queries/fixture-en.jsonl --corpus tests/fixtures/corpus/en`.",
        )
    try:
        settings = load_settings(config)
        loaded = load_queries(queries, corpus=corpus)
    except (ConfigError, QueryFileError, OSError) as exc:
        _fail(err, str(exc))
    run_name = name or (config.stem if config is not None else "default")
    base = queries.resolve().parent.parent  # eval/ for eval/queries/x.jsonl
    settings = _in_eval_cache(settings, base, index or run_name)
    embedder = _load_model(err, settings)
    try:
        reranker = factory.load_configured_reranker(settings)
    except ModelError as exc:
        _fail(err, str(exc))
    try:
        with err.status("Indexing the corpus and running the queries..."):
            result = run_eval(
                loaded,
                corpus=corpus,
                embedder=embedder,
                settings=settings,
                name=run_name,
                queries_file=queries.name,
                reranker=reranker,
                image_model=load_image_model(settings),
                translate=load_translator(settings, background=False),
                today=None if today is None else today.date(),
            )
        _, report_path = write_report(result, out if out is not None else base / "reports")
    except (ValueError, SearchError, IndexingError, StoreError, sqlite3.Error, OSError) as exc:
        _fail(err, str(exc))
    _print(out_console, output.eval_summary(result, report_path))


def _in_eval_cache(settings: Settings, base: Path, run_name: str) -> Settings:
    """``settings`` with the index in ``base``/cache/<run name>/, never the user's own index."""
    cache = base / "cache" / safe_name(run_name)
    storage = settings.storage.model_copy(
        update={"db_path": cache / "index.db", "vectors_path": cache / "vectors.index"}
    )
    return settings.model_copy(update={"storage": storage})


@eval_app.command("compare")
def eval_compare(
    a: Annotated[Path, typer.Argument(help="The first run's .json report (e.g. the baseline).")],
    b: Annotated[Path, typer.Argument(help="The second run's .json report.")],
    max_drop: Annotated[
        float | None,
        typer.Option(
            "--max-drop",
            min=0,
            help="Fail (exit code 1) if nDCG@10 or Recall@10 falls by more than this, "
            "e.g. 0.02 for 2 points. The CI quality gate uses it.",
        ),
    ] = None,
) -> None:
    """Show how each metric changed from run A to run B, overall and per query type."""
    out, err = _consoles()
    try:
        run_a, run_b = read_json(a), read_json(b)
        changes = compare(run_a, run_b)
    except (CompareError, OSError, ValueError, KeyError, TypeError) as exc:
        _fail(err, f"Can't compare {a.name} and {b.name}: {exc}")
    _print(
        out,
        output.comparison(
            changes, (str(run_a["name"]), str(run_b["name"])), (latency(run_a), latency(run_b))
        ),
    )
    if max_drop is None:
        return
    fallen = drops(changes, max_drop)
    if fallen:
        listed = ", ".join(f"{LABELS[c.metric]} {c.delta:+.3f}" for c in fallen if c.delta)
        _fail(err, f"Quality dropped by more than {max_drop}: {listed}")
    gated = " and ".join(LABELS[metric] for metric in GATED)
    _print(out, [Text(f"Quality gate passed: {gated} within {max_drop} of A.", style="green")])


@eval_app.command("pool")
def eval_pool(
    queries: Annotated[
        Path, typer.Option("--queries", help="The queries file (.jsonl); grades may be missing.")
    ],
    corpus: Annotated[Path, typer.Option("--corpus", help="The folder to search.")],
    configs: Annotated[
        list[Path],
        typer.Option(
            "--config",
            help="A config.yaml per method to pool, e.g. eval/configs/arctic.yaml. Repeat it.",
        ),
    ],
    top: Annotated[int, typer.Option("--top", min=1, help="Files kept per method.")] = 10,
    sheet: Annotated[
        Path | None,
        typer.Option("--sheet", help="The grading sheet. Default: <queries>-grading.md beside it."),
    ] = None,
) -> None:
    """Search every query with each method and write one grading sheet (Markdown) for all.

    Each method's index is kept in cache/<config name>/ next to the queries' folder, as for
    `deepsearch eval`. Grades already in the queries file, or in an earlier sheet, are kept.
    """
    out, err = _consoles()
    sheet = sheet or queries.with_name(f"{queries.stem}-grading.md")
    try:
        loaded = load_queries(queries, corpus=corpus, draft=True)
        marks = marks_from_queries(loaded)
        if sheet.is_file():  # grades written there but not applied yet win
            marks |= read_sheet(sheet.read_text(encoding="utf-8"))
        settings = [(config.stem, load_settings(config)) for config in configs]
    except (ConfigError, QueryFileError, SheetError, OSError) as exc:
        _fail(err, str(exc))
    if not loaded:
        _fail(err, f"{queries.name} has no queries")
    base = queries.resolve().parent.parent
    runs: dict[str, dict[str, list[Hit]]] = {}
    keyword_settings: Settings | None = None  # keyword results don't depend on the model: once
    for method, method_settings in settings:
        method_settings = _in_eval_cache(method_settings, base, method)
        keyword_settings = keyword_settings or method_settings
        embedder = _load_model(err, method_settings)
        try:
            with err.status(f"{method}: indexing the corpus and searching..."):
                runs[method] = search_corpus(
                    loaded, corpus=corpus, embedder=embedder, settings=method_settings, top=top
                )
        except (SearchError, IndexingError, StoreError, sqlite3.Error, OSError) as exc:
            _fail(err, f"{method}: {exc}")
        del embedder  # one model in memory at a time
    if keyword_settings is not None:
        try:
            runs[KEYWORDS] = keyword_hits(loaded, corpus=corpus, settings=keyword_settings, top=top)
            runs[NAMES] = name_hits(loaded, corpus=corpus, settings=keyword_settings, top=top)
        except (StoreError, sqlite3.Error, OSError) as exc:
            _fail(err, f"keyword or name search: {exc}")
    pools = merge(loaded, runs)
    try:
        text = write_sheet(
            loaded, pools, methods=list(runs), top=top, queries_file=queries.name, marks=marks
        )
        sheet.write_text(text, encoding="utf-8")
    except (SheetError, OSError) as exc:
        _fail(err, str(exc))
    files = sum(len(pool) for pool in pools.values())
    _print(
        out,
        [
            Text(f"Pooled {len(loaded)} queries from {len(runs)} methods: {files} files to grade."),
            Text(f"Grading sheet: {sheet}"),
        ],
    )


@eval_app.command("grade")
def eval_grade(
    sheet: Annotated[Path, typer.Argument(help="The grading sheet, after grading.")],
    queries: Annotated[Path, typer.Option("--queries", help="The queries file to update.")],
    corpus: Annotated[Path, typer.Option("--corpus", help="The folder the files are under.")],
) -> None:
    """Write the grades from a grading sheet into the queries file.

    Every query must end up with an answer (2) or be marked as having none; otherwise nothing is
    saved and the ungraded queries are listed.
    """
    out, err = _consoles()
    try:
        loaded = load_queries(queries, corpus=corpus, draft=True)
        graded = apply_marks(loaded, read_sheet(sheet.read_text(encoding="utf-8")), corpus=corpus)
        queries.write_text(dump_queries(graded), encoding="utf-8")
        load_queries(queries, corpus=corpus)  # the saved file must pass the strict check
    except (QueryFileError, SheetError, OSError) as exc:
        _fail(err, str(exc))
    answered = sum(1 for query in graded if query.relevant)
    _print(
        out,
        [
            Text(
                f"Saved {len(graded)} queries to {queries.name}: {answered} with answers, "
                f"{len(graded) - answered} with none.",
                style="green",
            )
        ],
    )


models_app = typer.Typer(
    help="Embedding models: download once, then indexing and search work offline.",
    no_args_is_help=True,
)
app.add_typer(models_app, name="models")


@models_app.command("download")
def models_download(
    name: Annotated[
        str | None,
        typer.Argument(help="Model to download. Default: the one in the configuration."),
    ] = None,
) -> None:
    """Download an embedding model, at the version pinned in the model registry."""
    try:
        models = load_settings().models
        spec = get_model(name or models.embedder)
        license_note = "" if spec.commercial_use else ", non-commercial use only"
        typer.echo(
            f"Downloading {spec.name} (version {spec.revision[:7]}, "
            f"license {spec.license}{license_note})..."
        )
        if models.backend == "onnx":
            onnx_file = models.model_copy(update={"embedder": spec.name}).onnx_path
            with _download_bar() as report:
                download_onnx_model(spec, onnx_file, report)
        else:
            download_model(spec)
    except (ConfigError, ModelError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(1) from exc
    typer.echo(f"Ready: {spec.name}. Indexing and search will load it from the local cache.")
