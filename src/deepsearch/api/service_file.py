"""How local clients find the running service: ``service.json`` in the per-user folder
(``core/paths.py``), written by ``deepsearch serve`` at start and removed when it stops.

It holds the port, the start's secret token and the process id. The per-user folder is the
user's own (``%LOCALAPPDATA%`` on Windows), so other users of the computer can't read the token.
"""

import json
import os
from dataclasses import dataclass
from pathlib import Path

from deepsearch.core import paths

SERVICE_FILE = "service.json"


@dataclass(frozen=True, slots=True)
class ServiceInfo:
    port: int
    token: str
    pid: int


def service_file() -> Path:
    return paths.app_dir() / SERVICE_FILE


def write(port: int, token: str) -> Path:
    """Record this process as the running service; returns the file's path."""
    path = service_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"port": port, "token": token, "pid": os.getpid()}
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def read() -> ServiceInfo | None:
    """The running service as recorded, or ``None`` if there's no readable record. The service
    may still have died without removing it: a client checks ``/healthz`` before trusting it."""
    try:
        data = json.loads(service_file().read_text(encoding="utf-8"))
        return ServiceInfo(port=int(data["port"]), token=str(data["token"]), pid=int(data["pid"]))
    except (OSError, ValueError, KeyError, TypeError):
        return None


def remove() -> None:
    """Remove the record, if it is this process's (a newer service may have replaced it)."""
    info = read()
    if info is not None and info.pid == os.getpid():
        service_file().unlink(missing_ok=True)
