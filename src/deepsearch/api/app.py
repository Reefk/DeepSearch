"""The local service's HTTP side (FastAPI): endpoints, error answers and the security checks of
ADR-019 (``api/security.py``), applied to every request before any endpoint runs.

Endpoints are ``async``, so they all run on the service's one event-loop thread: the SQLite
connection in :class:`SearchService` must stay on the thread that opened it, and one local user
doesn't need more. A search takes milliseconds.
"""

from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from deepsearch import __version__
from deepsearch.api import schemas
from deepsearch.api.security import TOKEN_COOKIE, TOKEN_HEADER, host_ok, origin_ok, token_ok
from deepsearch.api.service import SearchService, ServiceError
from deepsearch.search.semantic import SearchError
from deepsearch.store.db import StoreError


def create_app(service: SearchService, *, token: str, port: int) -> FastAPI:
    """The service for ``port``: every ``/api`` request must carry ``token``."""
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
        if request.url.path.startswith("/api/"):
            given = request.headers.get(TOKEN_HEADER) or request.cookies.get(TOKEN_COOKIE)
            if not token_ok(given, token):
                return _refuse("Missing or wrong token.", status=401)
        return await call_next(request)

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

    return app


def _refuse(detail: str, *, status: int = 403) -> JSONResponse:
    return JSONResponse({"detail": detail}, status_code=status)
