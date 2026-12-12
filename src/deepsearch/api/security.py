"""Local security for the service (ADR-019).

The service listens on 127.0.0.1 only, but that alone isn't enough: any website open in the
user's browser can send requests to a server on the same computer. Three checks stop that:

1. **Host header:** only ``127.0.0.1:<port>`` and ``localhost:<port>``. A site that points its own
   domain at 127.0.0.1 ("DNS rebinding") sends its own domain here and is refused.
2. **Origin header:** when a browser sends one, it must be the service's own address, so a page on
   another site can't make the service do things (open a file, add a folder).
3. **A secret token,** new at every start, on every ``/api`` request: in a header (the CLI and the
   desktop window) or a cookie (the search page). Other programs on the computer can't guess it.

File paths never come from a request as-is: a path to add as a folder, or a file to open, must be
inside the indexed folders (:func:`inside_roots`).
"""

import hmac
import secrets
from collections.abc import Iterable
from pathlib import Path

TOKEN_HEADER = "X-DeepSearch-Token"
TOKEN_COOKIE = "deepsearch_token"
LOCAL_HOSTS = ("127.0.0.1", "localhost")


def new_token() -> str:
    """A fresh secret: 32 random bytes, URL-safe."""
    return secrets.token_urlsafe(32)


def host_ok(host: str | None, port: int) -> bool:
    """Whether the ``Host`` header names this service on this computer."""
    return host is not None and host.lower() in {f"{name}:{port}" for name in LOCAL_HOSTS}


def origin_ok(origin: str | None, port: int) -> bool:
    """Whether a request may come from ``origin``. No ``Origin`` header is fine: browsers send
    it on cross-site requests, and the CLI never does."""
    if origin is None:
        return True
    return origin.lower() in {f"http://{name}:{port}" for name in LOCAL_HOSTS}


def token_ok(given: str | None, token: str) -> bool:
    """Whether ``given`` is the token, compared in constant time (no timing hints)."""
    return given is not None and hmac.compare_digest(given.encode(), token.encode())


def inside_roots(path: Path, roots: Iterable[Path]) -> bool:
    """Whether ``path`` is one of the indexed folders or inside one, after resolving ``..`` and
    links, so ``C:/docs/../Windows`` is refused."""
    resolved = path.resolve()
    return any(resolved.is_relative_to(root.resolve()) for root in roots)
