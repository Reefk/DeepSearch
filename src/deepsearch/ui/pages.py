"""The search page (Phase 4): server-rendered HTML (Jinja2) that HTMX updates in place.

As the user types, two requests go out: ``/ui/names`` (name search, no model, so it is back at
once) and ``/ui/results`` (the full search). Name matches get their own section at the top, so
they never push content matches out of the list; a file shown there is left out of the content
list below. Selecting a result shows its passage (``/ui/preview``), built from the stored text:
the file is never opened. Enter opens the file (``/ui/open``, a POST); Ctrl+Enter or the folder
button shows it in its folder (``/ui/reveal``, a POST).

Inside the desktop app (``deepsearch app``) the page also asks the app to hide its window
(``/ui/window/hide``: Esc on an empty search box, a click on another window, a file opened). That
route exists only when the app passes its window: a page in a browser has nothing to hide.

The routes answer with HTML pieces, errors included (as a message), because HTMX only swaps in
successful answers. All user text (names, folders, snippets) is escaped by Jinja2 and marked
``dir="auto"``, so Hebrew shows right to left.
"""

import datetime as dt
from collections.abc import Sequence
from pathlib import Path
from typing import Protocol

from fastapi import APIRouter
from fastapi.responses import HTMLResponse
from jinja2 import Environment, PackageLoader, StrictUndefined
from markupsafe import Markup, escape

from deepsearch.api import schemas
from deepsearch.api.service import SearchService, ServiceError
from deepsearch.search.semantic import SearchError
from deepsearch.store.db import StoreError

STATIC_DIR = Path(__file__).parent / "static"

NAMES_SHOWN = 5
"""Name matches in the top section."""
RESULTS_SHOWN = 10
"""Content matches below it."""

TYPE_GROUPS: dict[str, tuple[str, tuple[str, ...]]] = {
    "documents": ("Documents", ("txt", "md", "docx", "doc", "odt", "rtf")),
    "pdf": ("PDFs", ("pdf",)),
    "sheets": ("Spreadsheets", ("xlsx", "xls", "xlsm", "csv", "ods")),
    "slides": ("Presentations", ("pptx", "ppt", "odp", "key")),
    "images": (
        "Images",
        ("jpg", "jpeg", "png", "gif", "webp", "heic", "bmp", "tif", "tiff", "svg"),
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

WHY = {"meaning": "meaning", "words": "words", "name": "name"}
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


def folder_html(folder: str) -> Markup:
    """A folder path for the page: left to right, each folder name isolated in ``<bdi>``.

    Without it, two Hebrew folder names in a row (``ריף\\פרוייקטים``) form one right-to-left
    run, and the browser shows them in swapped order. Each name is escaped.
    """
    sep = "\\" if "\\" in folder else "/"
    parts = [
        Markup("<bdi>{}</bdi>").format(part) if part else Markup() for part in folder.split(sep)
    ]
    return Markup('<span class="path" dir="ltr">{}</span>').format(Markup(escape(sep)).join(parts))


def type_group(extension: str) -> str:
    """The type group of ``extension`` (``pdf``, ``images``...), or ``other``; picks a colour."""
    return _GROUP_OF.get(extension.lower(), "other")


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
        why=WHY,
        groups=TYPE_GROUPS,
    )
    return env


class WindowControl(Protocol):
    """What the page may ask of the desktop app's window."""

    def hide(self) -> None: ...


def ui_router(service: SearchService, window: WindowControl | None = None) -> APIRouter:
    """The page and its pieces. The token check (``api/app.py``) runs before every route.
    ``window``: the desktop app's window, which the page may hide; ``None`` in a browser."""
    env = _environment()
    router = APIRouter()

    def render(name: str, **values: object) -> HTMLResponse:
        return HTMLResponse(env.get_template(name).render(**values))

    def message(text: str, kind: str = "info") -> HTMLResponse:
        return render("_message.html", text=text, kind=kind)

    shell = {
        "in_window": window is not None,
        "hide_on_blur": window is not None and service.settings.desktop.hide_on_blur,
    }

    @router.get("/")
    async def page() -> HTMLResponse:  # pyright: ignore[reportUnusedFunction]
        try:
            status = service.status()
        except (ServiceError, StoreError) as exc:
            return render("page.html", status=None, problem=str(exc), **shell)
        return render("page.html", status=status, problem=None, **shell)

    @router.get("/ui/names")
    async def names(q: str = "", type: str = "") -> HTMLResponse:  # pyright: ignore[reportUnusedFunction]
        query = q.strip()[: schemas.MAX_QUERY_CHARS]
        if not query:
            return HTMLResponse("")
        try:
            found = service.names(query, top=NAMES_SHOWN, types=_types(type))
        except (ServiceError, StoreError) as exc:
            return message(str(exc), "error")
        return render("_names.html", results=found)

    @router.get("/ui/results")
    async def results(q: str = "", type: str = "") -> HTMLResponse:  # pyright: ignore[reportUnusedFunction]
        query = q.strip()[: schemas.MAX_QUERY_CHARS]
        if not query:
            return render("_results.html", results=None, took=None)
        types = _types(type)
        try:
            by_name = {r.file_id for r in service.names(query, top=NAMES_SHOWN, types=types)}
            request = schemas.SearchRequest(
                query=query, top=RESULTS_SHOWN + len(by_name), types=list(types)
            )
            answer = service.search(request)
        except (ServiceError, SearchError, StoreError) as exc:
            return message(str(exc), "error")
        shown = [r for r in answer.results if r.file_id not in by_name][:RESULTS_SHOWN]
        return render("_results.html", results=shown, took=answer.took_ms, query=query)

    @router.get("/ui/preview/{file_id}")
    async def preview(file_id: int, chunk: int | None = None, q: str = "") -> HTMLResponse:  # pyright: ignore[reportUnusedFunction]
        try:
            info = service.file_info(file_id)
            passage = (
                service.preview(file_id, chunk, q[: schemas.MAX_QUERY_CHARS])
                if chunk is not None
                else None
            )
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
            size=human_size(info.size),
            modified=modified,
        )

    @router.post("/ui/open/{file_id}")
    async def open_file(file_id: int) -> HTMLResponse:  # pyright: ignore[reportUnusedFunction]
        try:
            name = service.file_info(file_id).name
            service.open_file(file_id)
        except LookupError as exc:
            return message(str(exc.args[0] if exc.args else exc), "error")
        except ServiceError as exc:
            return message(str(exc), "error")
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

    return router


def _types(group: str) -> tuple[str, ...]:
    """The extensions of a type group; an unknown or empty group means all types."""
    return TYPE_GROUPS[group][1] if group in TYPE_GROUPS else ()
