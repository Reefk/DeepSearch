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

from deepsearch import __version__
from deepsearch.api import schemas
from deepsearch.api.security import TOKEN_COOKIE, TOKEN_HEADER, host_ok, origin_ok, token_ok
from deepsearch.api.service import SearchService, ServiceError
from deepsearch.search.semantic import SearchError
from deepsearch.store.db import StoreError
from deepsearch.ui.pages import STATIC_DIR, WindowControl, ui_router

PUBLIC_PATHS = frozenset({"/healthz"})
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
    service: SearchService, *, token: str, port: int, window: WindowControl | None = None
) -> FastAPI:
    """The service for ``port``: every request except ``/healthz`` and ``/static`` must carry
    ``token``. ``window``: the desktop app's window, which the page may hide."""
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
        return service.status()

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

    app.include_router(ui_router(service, window))
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    return app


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
