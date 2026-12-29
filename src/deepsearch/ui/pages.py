"""The search page (Phase 4): server-rendered HTML (Jinja2) that HTMX updates in place.

As the user types, two requests go out: ``/ui/names`` (name search, no model, so it is back at
once) and ``/ui/results`` (the full search). Name matches get their own section at the top, so
they never push content matches out of the list; a file shown there is left out of the content
list below. Selecting a result shows its passage (``/ui/preview``), built from the stored text:
the file is never opened. Enter opens the file (``/ui/open``, a POST); Ctrl+Enter or the folder
button shows it in its folder (``/ui/reveal``, a POST).

With a ``Library`` (``deepsearch app`` and ``serve``), a Settings panel changes the folders
searched and skipped, updates or deletes the index, and shows the background run's progress
(``/ui/settings*``, ``/ui/index/*``, ``/ui/progress``; polled every second or two while a run
goes on). Forms are read from the URL-encoded body by hand, so no form library is needed.

Inside the desktop app (``deepsearch app``) the page also asks the app to hide its window
(``/ui/window/hide``: a click on another window, a file opened, or its minimize button), to close
it (``/ui/window/close``: Esc or its close button; the app keeps running in the tray) and to
switch it to full screen and back (``/ui/window/full-screen``: its button or F11). Those routes
exist only when the app passes its window: a page in a browser has nothing to hide.

The routes answer with HTML pieces, errors included (as a message), because HTMX only swaps in
successful answers. All user text (names, folders, snippets) is escaped by Jinja2 and marked
``dir="auto"``, so Hebrew shows right to left.
"""

import datetime as dt
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Protocol, get_args
from urllib.parse import parse_qs, urlencode

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, Response
from jinja2 import Environment, PackageLoader, StrictUndefined
from markupsafe import Markup, escape
from starlette.concurrency import run_in_threadpool

from deepsearch import __version__
from deepsearch.api import schemas
from deepsearch.api.indexer import Progress
from deepsearch.api.library import FolderError, Library
from deepsearch.api.service import NOTHING_INDEXED, SearchService, ServiceError
from deepsearch.core import store_package
from deepsearch.core.config import ConfigError
from deepsearch.core.settings_file import save_taskbar
from deepsearch.ingest.extract.base import ExtractionError
from deepsearch.ingest.page_picture import MEDIA_TYPE as PAGE_MEDIA_TYPE
from deepsearch.ingest.page_picture import draw_page
from deepsearch.mcp import connect, extension
from deepsearch.search.query_parser import FilterKind
from deepsearch.search.semantic import SearchError
from deepsearch.search.sorting import SortOrder
from deepsearch.store import thumbnails
from deepsearch.store.db import StoreError
from deepsearch.text.lang import direction
from deepsearch.ui import credits

STATIC_DIR = Path(__file__).parent / "static"

NAMES_SHOWN = 5
"""Name matches in the top section."""
RESULTS_SHOWN = 10
"""Content matches below it."""
PHOTOS_SHOWN = 12
"""Photos in the grid of a search in all types (v0.11.1)."""
GRID_SHOWN = 96
"""Photos in the Images tab: it fills the window, about ten in a row."""
NAMES_READ = 50
"""Name matches looked at: the photos among them go to the grid, the others to the top section."""

TYPE_GROUPS: dict[str, tuple[str, tuple[str, ...]]] = {
    "documents": ("Word & text", ("txt", "md", "docx", "doc", "odt", "rtf")),
    "pdf": ("PDFs", ("pdf",)),
    "sheets": ("Spreadsheets", ("xlsx", "xls", "xlsm", "csv", "ods")),
    "slides": ("Presentations", ("pptx", "ppt", "odp", "key")),
    "images": (
        "Images",
        ("jpg", "jpeg", "png", "gif", "webp", "heic", "heif", "bmp", "tif", "tiff", "svg"),
    ),
    "code": (
        "Code",
        (
            *("py", "js", "ts", "java", "c", "cpp", "cs", "go", "rs", "sql", "ipynb"),
            *("sh", "ps1", "html", "css", "json", "yaml", "yml", "toml"),
        ),
    ),
}
"""The type filter's choices: a label and the extensions it keeps (the service takes up to 20)."""

FILES_TYPE = "files"
"""The Documents tab: every file that isn't an image (owner, 2026-12-24)."""
GRID_TYPE = "images"
"""The type filter that shows results as a grid of thumbnails (owner, 2026-12-20)."""
WHY = {"meaning": "meaning", "words": "words", "name": "name", "photo": "picture"}
WHY_TITLE = {"photo": "Found by what the photo shows"}
"""Hover text for a match reason that needs it."""
"""How each search that found a result is named on the page."""

_GROUP_OF = {ext: group for group, (_, exts) in TYPE_GROUPS.items() for ext in exts}


def segments(text: str, marks: Sequence[schemas.Mark]) -> list[tuple[str, bool]]:
    """``text`` cut into pieces, each marked or not, for the template to wrap in ``<mark>``.
    Marks out of order, overlapping or out of range are clipped, never an error."""
    pieces: list[tuple[str, bool]] = []
    at = 0
    for mark in sorted(marks, key=lambda m: m.start):
        start, end = max(mark.start, at), min(mark.end, len(text))
        if start >= end:
            continue
        if start > at:
            pieces.append((text[at:start], False))
        pieces.append((text[start:end], True))
        at = end
    if at < len(text):
        pieces.append((text[at:], False))
    return pieces


def _without_photos(results: Sequence[schemas.Result]) -> list[schemas.Result]:
    """The results that aren't photos with a picture to show: those go to the photo grid."""
    return [r for r in results if not r.thumbnail]


def _without_images(results: Sequence[schemas.Result]) -> list[schemas.Result]:
    """The results of the Documents tab: no image of any kind, also one without a picture."""
    return [r for r in results if type_group(r.extension) != GRID_TYPE]


def _photo_grid(
    answer: schemas.SearchResponse, named: Sequence[schemas.Result], shown: int
) -> list[schemas.Result]:
    """The photos of a search in all types, for its grid: those the search ranked, best first,
    then the ones whose name or folder matches. When nothing seems to answer the query
    (ADR-024), only the latter: the others stay with the folded closest matches."""
    ranked = [] if answer.no_answer else answer.results
    photos = {r.file_id: r for r in (*named, *ranked) if r.thumbnail}  # the search's own wins
    order = dict.fromkeys(r.file_id for r in (*ranked, *named) if r.thumbnail)
    return [photos[file_id] for file_id in order][:shown]


def folder_html(folder: str) -> Markup:
    """A folder path for the page: left to right, each folder name isolated in ``<bdi>``.

    Without it, two Hebrew folder names in a row (``מסמכים\\עבודה``) form one right-to-left
    run, and the browser shows them in swapped order. Each name is escaped.
    """
    sep = "\\" if "\\" in folder else "/"
    parts = [
        Markup("<bdi>{}</bdi>").format(part) if part else Markup() for part in folder.split(sep)
    ]
    return Markup('<span class="path" dir="ltr">{}</span>').format(Markup(escape(sep)).join(parts))


def folder_name(folder: str) -> str:
    """The last folder of a path, for the result list (the whole path is its hover text). A
    drive's root is shown as its letter (``D:``)."""
    return folder.rstrip("\\/").replace("\\", "/").rpartition("/")[2] or folder


def name_html(name: str) -> Markup:
    """A file name for the page, read like File Explorer shows it: the extension last.

    The name goes left to right (``dir="ltr"`` in the templates), with the part before the
    extension isolated in ``<bdi>``, so a Hebrew name still reads right to left inside it. With
    ``dir="auto"`` a Hebrew name became a right-to-left line, which put ``.docx`` on its left.
    """
    stem, dot, extension = name.rpartition(".")
    if not stem:  # no extension, or a name like ".gitignore"
        return Markup("<bdi>{}</bdi>").format(name)
    return Markup("<bdi>{}</bdi>{}{}").format(stem, dot, extension)


def type_group(extension: str) -> str:
    """The type group of ``extension`` (``pdf``, ``images``...), or ``other``; picks a colour."""
    return _GROUP_OF.get(extension.lower(), "other")


DATE_CHOICES = {
    "today": "Today",
    "week": "Last 7 days",
    "month": "Last 30 days",
    "year": "This year",
    "last-year": "Last year",
}
"""The date menu: when a file was last changed."""

SORT_CHOICES: dict[SortOrder, str] = {
    "best": "Best match",
    "newest": "Newest",
    "largest": "Largest",
    "name": "Name",
}


def date_range(choice: str, today: dt.date) -> tuple[dt.date | None, dt.date | None]:
    """The first and last day of a date menu choice; no limits for an unknown or empty one."""
    if choice == "last-year":
        return dt.date(today.year - 1, 1, 1), dt.date(today.year - 1, 12, 31)
    starts = {
        "today": today,
        "week": today - dt.timedelta(days=6),
        "month": today - dt.timedelta(days=29),
        "year": dt.date(today.year, 1, 1),
    }
    return starts.get(choice), None


def _order(sort: str) -> SortOrder:
    """The sort menu's choice; best match for an unknown or empty one."""
    for order in SORT_CHOICES:
        if order == sort:
            return order
    return "best"


def short_date(modified_ns: int) -> str:
    """The day of a file's last change: "24 Dec 2026"."""
    day = dt.datetime.fromtimestamp(modified_ns / 1e9)
    return f"{day.day} {day:%b} {day.year}"


def human_size(size: int) -> str:
    value = float(size)
    for unit in ("bytes", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:,.0f} {unit}" if unit == "bytes" else f"{value:,.1f} {unit}"
        value /= 1024
    raise AssertionError("unreachable")


def _environment() -> Environment:
    env = Environment(
        loader=PackageLoader("deepsearch.ui", "templates"),
        autoescape=True,  # every value is escaped: file names and text come from the user's files
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.globals.update(
        segments=segments,
        type_group=type_group,
        folder_html=folder_html,
        folder_name=folder_name,
        name_html=name_html,
        text_dir=direction,
        why=WHY,
        why_title=WHY_TITLE,
        groups=TYPE_GROUPS,
        human_size=human_size,
        short_date=short_date,
        date_choices=DATE_CHOICES,
        sort_choices=SORT_CHOICES,
    )
    return env


class WindowControl(Protocol):
    """What the page may ask of the desktop app's window."""

    def hide(self) -> None: ...

    def close(self) -> None:
        """Off the screen and the taskbar; the app keeps running in the tray."""
        ...

    def pick_folder(self) -> str | None:
        """Show the system's folder dialog; the folder chosen, or ``None``."""
        ...

    @property
    def taskbar(self) -> bool:
        """Whether the window has a taskbar button."""
        ...

    def set_taskbar(self, on: bool) -> None: ...

    @property
    def autostart(self) -> bool | None:
        """Whether the app starts with Windows; ``None``: can't tell, so no switch."""
        ...

    def set_autostart(self, on: bool) -> None:
        """Raises an error with a message for the user if Windows refuses."""
        ...

    @property
    def full_screen(self) -> bool:
        """Whether the window covers the whole screen."""
        ...

    def toggle_full_screen(self) -> bool:
        """Switch full screen on or off; whether it is now on."""
        ...


STOP_TIMEOUT = 60.0
"""Seconds to wait for indexing to stop before the index is deleted."""


def ui_router(
    service: SearchService,
    window: WindowControl | None = None,
    library: Library | None = None,
) -> APIRouter:
    """The page and its pieces. The token check (``api/app.py``) runs before every route.
    ``window``: the desktop app's window, which the page may hide; ``None`` in a browser.
    ``library``: folder settings and background indexing; ``None`` hides the Settings panel."""
    env = _environment()
    router = APIRouter()

    def render(name: str, **values: object) -> HTMLResponse:
        return HTMLResponse(env.get_template(name).render(**values))

    def message(text: str, kind: str = "info") -> HTMLResponse:
        return render("_message.html", text=text, kind=kind)

    def shell() -> dict[str, object]:
        return {
            "in_window": window is not None,
            "full_screen": window is not None and window.full_screen,
            "taskbar": window is not None and window.taskbar,
            "hide_on_blur": window is not None and service.settings.desktop.hide_on_blur,
            "appearance": service.settings.appearance,
            "has_settings": library is not None,
            "first_run": library is not None and not library.roots,
            "progress": library.progress() if library is not None else Progress(),
            "oob": False,
        }

    @router.get("/")
    async def page() -> HTMLResponse:  # pyright: ignore[reportUnusedFunction]
        try:
            status = service.status()
        except (ServiceError, StoreError) as exc:
            return render("page.html", status=None, problem=str(exc), **shell())
        if not status.files:  # a first run: not an error, Settings opens to add a folder
            return render(
                "page.html", status=status, problem=NOTHING_INDEXED, problem_kind="info", **shell()
            )
        return render("page.html", status=status, problem=None, **shell())

    @router.get("/ui/names")
    async def names(  # pyright: ignore[reportUnusedFunction]
        q: str = "",
        type: str = "",
        ignore: str = "",
        folder: str = "",
        date: str = "",
        sort: str = "",
    ) -> HTMLResponse:
        query = q.strip()[: schemas.MAX_QUERY_CHARS]
        # The photo grid and a sorted list show name matches among the rest.
        if not query or type == GRID_TYPE or _order(sort) != "best":
            return HTMLResponse("")
        start, end = date_range(date, dt.date.today())
        try:
            types, removed = _types(type), _ignored(ignore)
            named = service.names(
                query,
                top=NAMES_READ,
                types=types,
                ignore=removed,
                folder=folder or None,
                date_from=start,
                date_to=end,
            )
        except (ServiceError, StoreError) as exc:
            return message(str(exc), "error")
        if type == FILES_TYPE:
            named = _without_images(named)
        return render("_names.html", results=_without_photos(named)[:NAMES_SHOWN])

    @router.get("/ui/results")
    async def results(  # pyright: ignore[reportUnusedFunction]
        q: str = "",
        type: str = "",
        ignore: str = "",
        folder: str = "",
        date: str = "",
        sort: str = "",
    ) -> HTMLResponse:
        query = q.strip()[: schemas.MAX_QUERY_CHARS]
        if not query:
            return render("_results.html", results=None, took=None)
        types, removed = _types(type), _ignored(ignore)
        order = _order(sort)
        start, end = date_range(date, dt.date.today())
        grid, files_only = type == GRID_TYPE, type == FILES_TYPE
        only_photos = (
            not types and not files_only and service.asks_for_photos(query, removed)
        )  # "photo dog"
        photos_shown = GRID_SHOWN if only_photos else PHOTOS_SHOWN
        try:
            named = (
                []
                if grid or order != "best"
                else service.names(
                    query,
                    top=NAMES_READ,
                    types=types,
                    ignore=removed,
                    folder=folder or None,
                    date_from=start,
                    date_to=end,
                )
            )
            if files_only:
                named = _without_images(named)
            by_name = {r.file_id for r in _without_photos(named)[:NAMES_SHOWN]}
            request = schemas.SearchRequest(
                query=query,
                top=GRID_SHOWN
                if grid or only_photos
                else RESULTS_SHOWN + len(by_name) + photos_shown,
                types=list(types),
                ignore=removed,
                folder=folder or None,
                date_from=start,
                date_to=end,
                sort=order,
            )
            answer = service.search(request)
            rebuild = service.rebuild()
        except (ServiceError, SearchError, StoreError) as exc:
            return message(str(exc), "error")
        if files_only:  # room for them was asked for above, so the list stays as long
            answer = answer.model_copy(
                update={
                    "results": _without_images(answer.results),
                    "outside": _without_images(answer.outside),
                    "photos_searched_as": None,
                }
            )
        photos = [] if grid else _photo_grid(answer, named, photos_shown)
        # The list is for the other files; with no answer, it holds the photos the grid left out.
        listed = answer.results if grid or answer.no_answer else _without_photos(answer.results)
        left_out = by_name | {r.file_id for r in photos}
        shown = [r for r in listed if r.file_id not in left_out]
        if not grid:
            shown = shown[:RESULTS_SHOWN]
        return render(
            "_results.html",
            results=shown,
            took=answer.took_ms,
            query=query,
            named=bool(by_name),  # files above, under "Names": the list below leaves them out
            photos=photos,
            only_photos=only_photos,
            photos_first=bool(photos) and answer.results[:1] == photos[:1],
            rebuild=rebuild,
            no_answer=answer.no_answer,
            meaning_pending=answer.meaning_pending,
            grid=grid,
            searched_as=answer.photos_searched_as,
            understood=answer.understood,
            removed=answer.removed,
            outside=answer.outside,
            chosen=bool(folder or start or end),
            order=order,
        )

    @router.get("/ui/folders")
    async def folders(folder: str = "") -> HTMLResponse:  # pyright: ignore[reportUnusedFunction]
        """The folder menu's choices; ``folder`` stays chosen if it is still one of them."""
        return render("_folders.html", choices=service.folders(), chosen=folder)

    @router.get("/ui/preview/{file_id}")
    async def preview(file_id: int, chunk: int | None = None, q: str = "") -> HTMLResponse:  # pyright: ignore[reportUnusedFunction]
        query = q[: schemas.MAX_QUERY_CHARS]
        page_url = None
        try:
            info = service.file_info(file_id)
            passage = service.preview(file_id, chunk, query) if chunk is not None else None
            if chunk is not None and service.page_to_draw(file_id, chunk, query):
                page_url = f"/ui/page/{file_id}?{urlencode({'chunk': chunk, 'q': query})}"
        except LookupError as exc:
            return message(str(exc.args[0] if exc.args else exc), "error")
        except (ServiceError, StoreError) as exc:
            return message(str(exc), "error")
        modified = dt.datetime.fromtimestamp(info.modified_ns / 1e9).strftime("%Y-%m-%d %H:%M")
        return render(
            "_preview.html",
            info=info,
            folder=str(Path(info.path).parent),
            passage=passage,
            page_url=page_url,
            size=human_size(info.size),
            modified=modified,
        )

    @router.get("/ui/thumb/{file_id}")
    async def thumb(file_id: int) -> Response:  # pyright: ignore[reportUnusedFunction]
        """A photo's thumbnail, from the index database (never read from the photo itself)."""
        try:
            data = service.thumbnail(file_id)
        except ServiceError, StoreError:
            data = None
        if data is None:
            return Response(status_code=404)
        return Response(data, media_type=thumbnails.MEDIA_TYPE)

    @router.get("/ui/page/{file_id}")
    async def page_picture(file_id: int, chunk: int, q: str = "") -> Response:  # pyright: ignore[reportUnusedFunction]
        """The PDF page a passage is on, drawn now from the file; 404 when it can't be, and the
        preview keeps to the text. Drawn on another thread: a slow page doesn't hold up search."""
        try:
            wanted = service.page_to_draw(file_id, chunk, q[: schemas.MAX_QUERY_CHARS])
            data = (
                await run_in_threadpool(draw_page, wanted.path, wanted.number, wanted.words)
                if wanted is not None
                else None
            )
        except LookupError, ServiceError, StoreError, ExtractionError, OSError:
            data = None
        if data is None:
            return Response(status_code=404)
        return Response(data, media_type=PAGE_MEDIA_TYPE)

    @router.post("/ui/open/{file_id}")
    async def open_file(file_id: int) -> HTMLResponse:  # pyright: ignore[reportUnusedFunction]
        try:
            name = service.file_info(file_id).name
            opened = service.open_file(file_id)
        except LookupError as exc:
            return message(str(exc.args[0] if exc.args else exc), "error")
        except ServiceError as exc:
            return message(str(exc), "error")
        if not opened:
            return message(f"{name} is a program or script, so it is shown in its folder")
        return message(f"Opened {name}")

    @router.post("/ui/reveal/{file_id}")
    async def reveal_file(file_id: int) -> HTMLResponse:  # pyright: ignore[reportUnusedFunction]
        try:
            name = service.file_info(file_id).name
            service.show_in_folder(file_id)
        except LookupError as exc:
            return message(str(exc.args[0] if exc.args else exc), "error")
        except ServiceError as exc:
            return message(str(exc), "error")
        return message(f"Showing {name} in its folder")

    if window is not None:
        hide = window.hide

        @router.post("/ui/window/hide", status_code=204)
        async def hide_window() -> None:  # pyright: ignore[reportUnusedFunction]
            """Hide the desktop app's window; the app keeps running in the tray."""
            hide()

        close = window.close

        @router.post("/ui/window/close", status_code=204)
        async def close_window() -> None:  # pyright: ignore[reportUnusedFunction]
            """Close the desktop app's window; the app keeps running in the tray."""
            close()

        toggle_full_screen = window.toggle_full_screen

        @router.post("/ui/window/full-screen")
        async def full_screen() -> HTMLResponse:  # pyright: ignore[reportUnusedFunction]
            """Switch the window to full screen or back; the button, showing the new state."""
            return render("_full_screen_button.html", full_screen=toggle_full_screen())

    if library is not None:
        _settings_routes(router, render, service, library, window)

    return router


def _settings_routes(
    router: APIRouter,
    render: Callable[..., HTMLResponse],
    service: SearchService,
    library: Library,
    window: WindowControl | None,
) -> None:
    """The Settings panel. Every action answers with the whole panel (and a note), plus the
    footer's progress piece out of band, so a run that starts shows at once."""

    def panel(note: str = "", kind: str = "info", *, confirm_delete: bool = False) -> HTMLResponse:
        return render(
            "_settings.html",
            note=note,
            kind=kind,
            roots=library.roots,
            offline=library.offline_roots(),
            excluded=library.excluded,
            always_skipped=library.always_skipped,
            progress=library.progress(),
            can_pick=window is not None,
            taskbar=window.taskbar if window is not None else None,
            autostart=window.autostart if window is not None else None,
            from_store=store_package.is_store(),
            pause_on_battery=library.pause_on_battery,
            confirm_delete=confirm_delete,
            appearance=library.appearance,
            assistants=library.assistants,
            connect_code=connect.claude_code(),
            connect_desktop=connect.claude_desktop(),
            config_file=str(library.config_file),
            version=__version__,
            oob=True,
        )

    def act(action: Callable[[], str]) -> HTMLResponse:
        try:
            return panel(action())
        except (FolderError, ServiceError) as exc:
            return panel(str(exc), "error")

    async def act_slowly(action: Callable[[], str]) -> HTMLResponse:
        """:func:`act` for work that takes a while: search goes on meanwhile."""
        try:
            note = await run_in_threadpool(action)
        except (FolderError, ServiceError) as exc:
            return panel(str(exc), "error")
        return panel(note)

    @router.get("/ui/settings")
    async def settings() -> HTMLResponse:  # pyright: ignore[reportUnusedFunction]
        return panel()

    @router.post("/ui/settings/folders")
    async def add_folder(request: Request) -> HTMLResponse:  # pyright: ignore[reportUnusedFunction]
        path = await _form_value(request, "path")
        return act(lambda: library.add_folder(path))

    @router.post("/ui/settings/folders/remove")
    async def remove_folder(request: Request) -> HTMLResponse:  # pyright: ignore[reportUnusedFunction]
        path = await _form_value(request, "path")
        return act(lambda: library.remove_folder(path))

    @router.post("/ui/settings/excluded")
    async def exclude_folder(request: Request) -> HTMLResponse:  # pyright: ignore[reportUnusedFunction]
        path = await _form_value(request, "path")
        return act(lambda: library.exclude_folder(path))

    @router.post("/ui/settings/excluded/remove")
    async def include_folder(request: Request) -> HTMLResponse:  # pyright: ignore[reportUnusedFunction]
        path = await _form_value(request, "path")
        return act(lambda: library.include_folder(path))

    @router.post("/ui/settings/battery")
    async def battery(request: Request) -> HTMLResponse:  # pyright: ignore[reportUnusedFunction]
        """Pause indexing on battery, on or off; saved in config.yaml."""
        on = await _form_value(request, "on") == "true"
        return act(lambda: library.set_pause_on_battery(on))

    @router.post("/ui/settings/appearance/{name}")
    async def appearance(name: str, request: Request) -> HTMLResponse:  # pyright: ignore[reportUnusedFunction]
        """Save the theme, the text size or the accent color. The page has already changed its
        look, so there is an answer only when saving failed."""
        value = await _form_value(request, name)
        try:
            library.set_appearance(name, value)
        except FolderError as exc:
            return render("_message.html", text=str(exc), kind="error")
        return HTMLResponse("")

    @router.post("/ui/settings/assistants")
    async def assistants(request: Request) -> HTMLResponse:  # pyright: ignore[reportUnusedFunction]
        """Search from AI assistants, on or off (ADR-031)."""
        on = await _form_value(request, "on") == "true"
        return act(lambda: library.set_assistants(on))

    @router.post("/ui/settings/assistants/folders")
    async def share_folder(request: Request) -> HTMLResponse:  # pyright: ignore[reportUnusedFunction]
        path = await _form_value(request, "path")
        return act(lambda: library.share_folder(path))

    @router.post("/ui/settings/assistants/folders/remove")
    async def unshare_folder(request: Request) -> HTMLResponse:  # pyright: ignore[reportUnusedFunction]
        path = await _form_value(request, "path")
        return act(lambda: library.unshare_folder(path))

    @router.post("/ui/settings/assistants/claude-desktop")
    async def add_to_claude() -> HTMLResponse:  # pyright: ignore[reportUnusedFunction]
        """Hand Claude Desktop the extension that connects it; the user confirms it there."""
        if window is None:
            return panel("Open Unbury's own window to add it to Claude Desktop.", "error")
        try:
            file = await run_in_threadpool(extension.save, library.config_file.parent)
        except OSError as exc:
            return panel(f"Couldn't write the file for Claude Desktop: {exc}", "error")
        if await run_in_threadpool(extension.open_in_claude, file):
            return panel("Claude Desktop is opening. Choose Install there to finish.")
        return panel(
            "Couldn't start Claude Desktop. If you have it, open Settings, Extensions in it and "
            f"install this file: {file}",
            "error",
        )

    @router.post("/ui/settings/taskbar")
    async def taskbar(request: Request) -> HTMLResponse:  # pyright: ignore[reportUnusedFunction]
        """The desktop app's taskbar button, on or off; saved in config.yaml."""
        if window is None:
            return panel("The taskbar button is a setting of the desktop app.", "error")
        on = await _form_value(request, "on") == "true"
        try:
            save_taskbar(library.config_file, on)
        except (ConfigError, OSError) as exc:
            return panel(f"Couldn't save the settings to {library.config_file}: {exc}", "error")
        await run_in_threadpool(window.set_taskbar, on)  # waits for the window's own thread
        if on:
            return panel("Unbury now has a button on the taskbar.")
        return panel("Unbury now lives in the tray only.")

    @router.post("/ui/settings/autostart")
    async def autostart(request: Request) -> HTMLResponse:  # pyright: ignore[reportUnusedFunction]
        """Start with Windows, on or off: a shortcut in Windows' Startup folder."""
        if window is None:
            return panel("Starting with Windows is a setting of the desktop app.", "error")
        on = await _form_value(request, "on") == "true"
        try:
            await run_in_threadpool(window.set_autostart, on)
        except Exception as exc:
            return panel(str(exc), "error")
        if on:
            return panel("Unbury will start when you sign in to Windows.")
        return panel("Unbury no longer starts with Windows.")

    @router.post("/ui/settings/pick")
    async def pick(kind: str = "root") -> HTMLResponse:  # pyright: ignore[reportUnusedFunction]
        """The desktop app's folder dialog; the folder chosen is added (or skipped)."""
        if window is None:
            return panel("Paste the folder's path: a browser can't open a folder dialog.", "error")
        chosen = await run_in_threadpool(window.pick_folder)  # waits for the user
        if not chosen:
            return panel()
        if kind == "exclude":
            return act(lambda: library.exclude_folder(chosen))
        if kind == "share":
            return act(lambda: library.share_folder(chosen))
        return act(lambda: library.add_folder(chosen))

    @router.post("/ui/index/update")
    async def update() -> HTMLResponse:  # pyright: ignore[reportUnusedFunction]
        return act(library.update)

    @router.post("/ui/model/retry")
    async def retry_model() -> HTMLResponse:  # pyright: ignore[reportUnusedFunction]
        return act(library.retry_model)

    @router.post("/ui/index/stop")
    async def stop() -> HTMLResponse:  # pyright: ignore[reportUnusedFunction]
        library.stop()
        return panel(
            "Stopping after the current file. The files done so far are saved. "
            "Changes wait for the next scheduled check, or press Update."
        )

    @router.get("/ui/settings/disk")
    async def disk(confirm: bool = False) -> HTMLResponse:  # pyright: ignore[reportUnusedFunction]
        """What Unbury takes on the disk. The panel asks for it once it is open: adding it
        up takes a moment, and the panel shouldn't wait."""
        size = await run_in_threadpool(library.index_size)
        models = await run_in_threadpool(library.models)
        return render("_disk.html", size=size, models=models, confirm=confirm)

    @router.get("/ui/settings/about")
    async def about() -> HTMLResponse:  # pyright: ignore[reportUnusedFunction]
        """The models and libraries, with their licenses. Asked for once the panel is open, like
        the disk use: reading the packages' records takes a moment."""
        parts = await run_in_threadpool(credits.components)
        return render("_about.html", models=credits.models(service.settings), components=parts)

    @router.post("/ui/index/clean")
    async def clean_up() -> HTMLResponse:  # pyright: ignore[reportUnusedFunction]
        return await act_slowly(library.clean_up)

    @router.post("/ui/models/remove-old")
    async def remove_old_models() -> HTMLResponse:  # pyright: ignore[reportUnusedFunction]
        return await act_slowly(library.remove_old_models)

    @router.get("/ui/settings/delete")
    async def confirm_delete() -> HTMLResponse:  # pyright: ignore[reportUnusedFunction]
        return panel(confirm_delete=True)

    @router.post("/ui/index/delete")
    async def delete() -> HTMLResponse:  # pyright: ignore[reportUnusedFunction]
        await run_in_threadpool(library.stop, STOP_TIMEOUT)
        return act(library.delete_index)

    @router.get("/ui/settings/indexing")
    async def indexing() -> HTMLResponse:  # pyright: ignore[reportUnusedFunction]
        return render("_indexing.html", progress=library.progress())

    @router.get("/ui/progress")
    async def progress() -> HTMLResponse:  # pyright: ignore[reportUnusedFunction]
        now = library.progress()
        count = None if now.active else files_indexed()  # the run ended: a new number of files
        return render("_progress.html", progress=now, oob=False, count=count)

    @router.get("/ui/share")
    async def share() -> HTMLResponse:  # pyright: ignore[reportUnusedFunction]
        now = await run_in_threadpool(library.indexer.share)
        return render("_share.html", share=now, progress=library.progress())

    def files_indexed() -> int | None:
        try:
            files = service.status().files
        except ServiceError, StoreError:
            return None
        return files.get("indexed", 0) + files.get("name_only", 0)


async def _form_value(request: Request, name: str) -> str:
    """One field of a URL-encoded form (HTMX's default for a POST)."""
    body = (await request.body()).decode("utf-8", errors="replace")
    values = parse_qs(body, max_num_fields=20).get(name, [""])
    return values[0][: schemas.MAX_PATH_CHARS + 10]


def _ignored(kinds: str) -> list[FilterKind]:
    """The filters the user removed, from the page's hidden field ("date type"); anything else in
    it is left out."""
    known: tuple[FilterKind, ...] = get_args(FilterKind)
    return [kind for kind in known if kind in kinds.split()]


def _types(group: str) -> tuple[str, ...]:
    """The extensions of a type group; an unknown or empty group means all types."""
    return TYPE_GROUPS[group][1] if group in TYPE_GROUPS else ()
