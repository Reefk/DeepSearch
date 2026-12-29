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


_direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))
"""Never through a proxy, whatever the computer's settings say: it would see the searches and the
token, and couldn't reach this computer's own 127.0.0.1 anyway."""


class ServiceUnavailableError(Exception):
    """The service didn't answer, or answered with an error: search without it."""


class ServiceRefusedError(ServiceUnavailableError):
    """The service is there but said no; the message is its reason, in plain words."""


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

    # For an AI assistant (ADR-031): the service itself checks what it may see.

    def assistant_search(self, query: str, top: int) -> schemas.AssistantFound:
        body = {"query": query, "top": top}
        answer = self._call("POST", "/api/assistant/search", body, timeout=SEARCH_TIMEOUT)
        return schemas.AssistantFound.model_validate(answer)

    def assistant_read(self, passage: int) -> schemas.AssistantText:
        answer = self._call("POST", "/api/assistant/read", {"passage": passage})
        return schemas.AssistantText.model_validate(answer)

    def assistant_status(self) -> schemas.AssistantStatus:
        return schemas.AssistantStatus.model_validate(self._call("GET", "/api/assistant/status"))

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
            with _direct.open(request, timeout=timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise ServiceRefusedError(_reason(exc)) from exc
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
            raise ServiceUnavailableError(str(exc)) from exc


def _reason(exc: urllib.error.HTTPError) -> str:
    try:
        return str(json.loads(exc.read().decode("utf-8"))["detail"])
    except OSError, ValueError, KeyError, TypeError:
        return str(exc)


def running_service() -> ServiceClient | None:
    """The service that runs now, whatever it searches, or ``None``."""
    info = service_file.read()
    if info is None:
        return None
    client = ServiceClient(info.port, info.token)
    # Not healthy: a record left by a service that stopped without removing it.
    return client if client.healthy() else None


def find_service(db_path: Path) -> ServiceClient | None:
    """The running service that searches the index at ``db_path``, or ``None``."""
    client = running_service()
    if client is None:
        return None
    try:
        status = client.status()
    except ServiceUnavailableError:
        return None  # e.g. a newer service with another token
    if Path(status.db_path) != db_path.resolve():
        return None  # it searches another index (another config.yaml)
    return client
