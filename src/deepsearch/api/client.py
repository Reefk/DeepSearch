"""Talking to a running local service from the CLI, so `deepsearch search` gets a warm answer
(~60 ms) instead of loading the model (~6 s).

Only the standard library (``urllib``): the CLI needs no HTTP package for this. A service is
used only when it is up, answers with this start's token, and searches the same index the
command would; anything else means "no service", and the command searches by itself.
"""

import json
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from deepsearch.api import schemas, service_file
from deepsearch.api.security import TOKEN_HEADER

HEALTH_TIMEOUT = 0.5
"""Seconds to wait for /healthz: a running service answers in milliseconds."""
SEARCH_TIMEOUT = 30.0


class ServiceUnavailableError(Exception):
    """The service didn't answer, or answered with an error: search without it."""


class ServiceClient:
    def __init__(self, port: int, token: str) -> None:
        self._base = f"http://127.0.0.1:{port}"
        self._token = token

    def status(self) -> schemas.Status:
        return schemas.Status.model_validate(self._call("GET", "/api/status"))

    def search(self, query: str, *, top: int = 10, mode: str | None = None) -> list[schemas.Result]:
        return self.answer(query, top=top, mode=mode).results

    def answer(
        self, query: str, *, top: int = 10, mode: str | None = None, filters: bool = True
    ) -> schemas.SearchResponse:
        """The whole answer: the results, and whether nothing seems to answer the query.
        ``filters=False``: types and dates in the query are only words."""
        body = schemas.SearchRequest.model_validate(
            {
                "query": query,
                "top": top,
                "mode": mode,
                "ignore": [] if filters else ["date", "type"],
            }
        )
        answer = self._call("POST", "/api/search", body.model_dump(), timeout=SEARCH_TIMEOUT)
        return schemas.SearchResponse.model_validate(answer)

    def healthy(self) -> bool:
        try:
            return self._call("GET", "/healthz", timeout=HEALTH_TIMEOUT) == {"status": "ok"}
        except ServiceUnavailableError:
            return False

    def _call(
        self, method: str, path: str, body: dict[str, Any] | None = None, *, timeout: float = 5.0
    ) -> Any:
        data = None if body is None else json.dumps(body).encode("utf-8")
        request = urllib.request.Request(self._base + path, data=data, method=method)
        request.add_header(TOKEN_HEADER, self._token)
        if data is not None:
            request.add_header("Content-Type", "application/json")
        try:
            # Always our own 127.0.0.1 address, never a URL from outside.
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
            raise ServiceUnavailableError(str(exc)) from exc


def find_service(db_path: Path) -> ServiceClient | None:
    """The running service that searches the index at ``db_path``, or ``None``."""
    info = service_file.read()
    if info is None:
        return None
    client = ServiceClient(info.port, info.token)
    if not client.healthy():
        return None  # a record left by a service that stopped without removing it
    try:
        status = client.status()
    except ServiceUnavailableError:
        return None  # e.g. a newer service with another token
    if Path(status.db_path) != db_path.resolve():
        return None  # it searches another index (another config.yaml)
    return client
