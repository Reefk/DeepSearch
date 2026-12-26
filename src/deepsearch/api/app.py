"""The local service's HTTP side (FastAPI): endpoints, the search page, error answers and the
security checks of ADR-019 (``api/security.py``), applied to every request before any endpoint
runs.

Everything needs the token except ``/healthz`` and ``/static`` (the page's own CSS and scripts,
which hold no data). The desktop window opens ``/?token=...`` once: the answer stores the token in
a cookie and sends the window on to ``/``, so the token doesn't stay in the address.

Endpoints are ``async``, so they all run on the service's one event-loop thread: the SQLite
connection in :class:`SearchService` must stay on the thread that opened it, and one local user
doesn't need more. A search takes milliseconds.
"""

from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from deepsearch import __version__
from deepsearch.api import schemas
from deepsearch.api.assistant import AssistantAccess
from deepsearch.api.library import Library
from deepsearch.api.security import TOKEN_COOKIE, TOKEN_HEADER, host_ok, origin_ok, token_ok
from deepsearch.api.service import SearchService, ServiceError
from deepsearch.search.semantic import SearchError
from deepsearch.store.db import StoreError
from deepsearch.ui.pages import STATIC_DIR, WindowControl, ui_router

PUBLIC_PATHS = frozenset({"/healthz"})
STOP_TIMEOUT = 60.0
"""Seconds to wait for indexing to stop before deleting the index (it stops after a file)."""
STATIC_PREFIX = "/static/"

CONTENT_SECURITY_POLICY = "; ".join(
    [
        "default-src 'none'",
        "script-src 'self'",  # our two files; no inline scripts, no eval
        "style-src 'self'",  # no inline styles
        "img-src 'self' data:",
        "connect-src 'self'",
        "base-uri 'none'",
        "form-action 'self'",
        "frame-ancestors 'none'",  # no other page can frame this one
    ]
)
"""What the page may load and run: only its own files from this service. Even if a file name
or a passage got past the escaping, the browser would refuse to run a script from it."""


def create_app(
    service: SearchService,
    *,
    token: str,
    port: int,
    window: WindowControl | None = None,
    library: Library | None = None,
) -> FastAPI:
    """The service for ``port``: every request except ``/healthz`` and ``/static`` must carry
    ``token``. ``window``: the desktop app's window, which the page may hide. ``library``: the
    folder settings and the background indexing; without it, the index is read-only."""
    app = FastAPI(
        title="DeepSearch",
        version=__version__,
        docs_url=None,  # the docs page loads its scripts from the internet; the app is offline
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )

    @app.middleware("http")
    async def local_only(  # pyright: ignore[reportUnusedFunction] - registered by the decorator
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        if not host_ok(request.headers.get("host"), port):
            return _refuse("This service answers only on this computer (Host header).")
        if not origin_ok(request.headers.get("origin"), port):
            return _refuse("Requests from other websites are refused (Origin header).")
        path = request.url.path
        if path == "/" and "token" in request.query_params:
            return _secured(_log_in(request.query_params["token"], token), path)
        if path not in PUBLIC_PATHS and not path.startswith(STATIC_PREFIX):
            given = request.headers.get(TOKEN_HEADER) or request.cookies.get(TOKEN_COOKIE)
            if not token_ok(given, token):
                if path.startswith("/api/"):
                    return _secured(_refuse("Missing or wrong token.", status=401), path)
                return _secured(_not_logged_in(), path)
        return _secured(await call_next(request), path)

    @app.exception_handler(LookupError)
    async def not_found(request: Request, exc: LookupError) -> JSONResponse:  # pyright: ignore[reportUnusedFunction]
        return JSONResponse({"detail": str(exc.args[0] if exc.args else exc)}, status_code=404)

    @app.exception_handler(OverflowError)
    async def no_such_id(request: Request, exc: OverflowError) -> JSONResponse:  # pyright: ignore[reportUnusedFunction]
        """An id too big for SQLite's 64 bits: no file has it."""
        return JSONResponse({"detail": "No file with this id."}, status_code=404)

    @app.exception_handler(ServiceError)
    async def cannot(request: Request, exc: ServiceError) -> JSONResponse:  # pyright: ignore[reportUnusedFunction]
        return JSONResponse({"detail": str(exc)}, status_code=409)

    @app.exception_handler(SearchError)
    @app.exception_handler(StoreError)
    async def unavailable(request: Request, exc: Exception) -> JSONResponse:  # pyright: ignore[reportUnusedFunction]
        return JSONResponse({"detail": str(exc)}, status_code=503)

    @app.get("/healthz")
    async def healthz() -> schemas.Health:  # pyright: ignore[reportUnusedFunction]
        """Whether the service is up. No token needed, and it tells nothing about the index."""
        return schemas.Health()

    @app.get("/api/status")
    async def status() -> schemas.Status:  # pyright: ignore[reportUnusedFunction]
        answer = service.status()
        if library is None:
            return answer
        return answer.model_copy(update={"indexing": indexing_status(library)})

    @app.post("/api/search")
    async def search(request: schemas.SearchRequest) -> schemas.SearchResponse:  # pyright: ignore[reportUnusedFunction]
        return service.search(request)

    @app.get("/api/files/{file_id}")
    async def file_info(file_id: int) -> schemas.FileInfo:  # pyright: ignore[reportUnusedFunction]
        return service.file_info(file_id)

    @app.get("/api/files/{file_id}/preview")
    async def preview(file_id: int, chunk: int, q: str = "") -> schemas.Preview:  # pyright: ignore[reportUnusedFunction]
        """The passage ``chunk`` (a result's ``chunk_id``) with the words of ``q`` marked."""
        return service.preview(file_id, chunk, q[: schemas.MAX_QUERY_CHARS])

    @app.post("/api/files/{file_id}/open", status_code=204)
    async def open_file(file_id: int) -> None:  # pyright: ignore[reportUnusedFunction]
        """Open the file in its default app. A POST, not a GET: it does something, so the Origin
        check applies to it."""
        service.open_file(file_id)

    @app.post("/api/files/{file_id}/reveal", status_code=204)
    async def reveal_file(file_id: int) -> None:  # pyright: ignore[reportUnusedFunction]
        """Show the file in its folder (the file manager opens with the file selected)."""
        service.show_in_folder(file_id)

    _assistant_api(app, AssistantAccess(service), library)
    if library is not None:
        _settings_api(app, library)
    app.include_router(ui_router(service, window, library))
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    return app


def _assistant_api(app: FastAPI, access: AssistantAccess, library: Library | None) -> None:
    """What ``deepsearch mcp`` asks for an AI assistant (ADR-031). ``access`` checks the
    switch and the shared folders on every request."""

    @app.post("/api/assistant/search")
    async def search(request: schemas.AssistantSearch) -> schemas.AssistantFound:  # pyright: ignore[reportUnusedFunction]
        return access.search(request)

    @app.post("/api/assistant/read")
    async def read(request: schemas.AssistantRead) -> schemas.AssistantText:  # pyright: ignore[reportUnusedFunction]
        return access.read(request)

    @app.get("/api/assistant/status")
    async def status() -> schemas.AssistantStatus:  # pyright: ignore[reportUnusedFunction]
        answer = access.status()
        running = library is not None and library.progress().active
        return answer.model_copy(update={"indexing": running})


def _settings_api(app: FastAPI, library: Library) -> None:
    """Folders and indexing (Phase 4 task 6). Changes are POSTs, so the Origin check applies."""

    @app.get("/api/folders")
    async def folders() -> schemas.Folders:  # pyright: ignore[reportUnusedFunction]
        return schemas.Folders(
            roots=[str(root) for root in library.roots],
            exclude_folders=[str(folder) for folder in library.excluded],
        )

    @app.post("/api/folders")
    async def add_folder(request: schemas.FolderRequest) -> schemas.Message:  # pyright: ignore[reportUnusedFunction]
        """Search a folder too; indexing it starts at once."""
        return schemas.Message(message=library.add_folder(request.path))

    @app.post("/api/folders/remove")
    async def remove_folder(request: schemas.FolderRequest) -> schemas.Message:  # pyright: ignore[reportUnusedFunction]
        """Stop searching a folder; its files leave the index (the files themselves stay)."""
        return schemas.Message(message=library.remove_folder(request.path))

    @app.post("/api/folders/exclude")
    async def exclude_folder(request: schemas.FolderRequest) -> schemas.Message:  # pyright: ignore[reportUnusedFunction]
        """Skip a folder inside a searched one."""
        return schemas.Message(message=library.exclude_folder(request.path))

    @app.post("/api/folders/include")
    async def include_folder(request: schemas.FolderRequest) -> schemas.Message:  # pyright: ignore[reportUnusedFunction]
        """Search a skipped folder again."""
        return schemas.Message(message=library.include_folder(request.path))

    @app.post("/api/index")
    async def update_index() -> schemas.Message:  # pyright: ignore[reportUnusedFunction]
        """Index new and changed files in the background."""
        return schemas.Message(message=library.update())

    @app.post("/api/index/stop")
    async def stop_index() -> schemas.Message:  # pyright: ignore[reportUnusedFunction]
        library.stop()
        return schemas.Message(message="Stopping after the current file.")

    @app.delete("/api/index")
    async def delete_index() -> schemas.Message:  # pyright: ignore[reportUnusedFunction]
        """Delete the index (never the user's files). Waits for indexing to stop first."""
        await run_in_threadpool(library.stop, STOP_TIMEOUT)
        return schemas.Message(message=library.delete_index())


def indexing_status(library: Library) -> schemas.Indexing:
    progress = library.progress()
    return schemas.Indexing(
        state=progress.state,
        checked=progress.checked,
        read=progress.read,
        embedded=progress.embedded,
        failed=progress.failed,
        left=progress.left,
        message=progress.message,
        model_done=progress.model_done,
        model_total=progress.model_total,
        paused=progress.paused,
    )


def _log_in(given: str, token: str) -> Response:
    """``/?token=...``: keep the token in a cookie and go on to ``/``, or refuse a wrong one."""
    if not token_ok(given, token):
        return _not_logged_in()
    response = RedirectResponse("/", status_code=303)
    response.set_cookie(
        TOKEN_COOKIE, token, httponly=True, samesite="strict", path="/"
    )  # httponly: scripts can't read it; strict: never sent with requests from other sites
    return response


def _not_logged_in() -> HTMLResponse:
    return HTMLResponse(
        "<!DOCTYPE html><html lang='en'><meta charset='utf-8'><title>DeepSearch</title>"
        "<p>Open DeepSearch from its window, or with the link <code>deepsearch serve</code> "
        "prints. The link changes every time the service starts.</p></html>",
        status_code=401,
    )


def _secured(response: Response, path: str) -> Response:
    """Security headers on every answer. Answers with the user's data are never cached."""
    response.headers["Content-Security-Policy"] = CONTENT_SECURITY_POLICY
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    if not path.startswith(STATIC_PREFIX):
        response.headers["Cache-Control"] = "no-store"
    return response


def _refuse(detail: str, *, status: int = 403) -> JSONResponse:
    return JSONResponse({"detail": detail}, status_code=status)
