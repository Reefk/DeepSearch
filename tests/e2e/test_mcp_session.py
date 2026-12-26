"""A whole session of an AI assistant with DeepSearch (ADR-031): ``deepsearch mcp`` as a real
process, talking to a running service over a real socket, and nothing from a private folder in
anything it says. The messages are those the official MCP client sends."""

import json
import os
import socket
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from deepsearch.api import service_file
from deepsearch.api.app import create_app
from deepsearch.api.service import SearchService
from deepsearch.core.config import AssistantSettings, IndexSettings, Settings, StorageSettings
from deepsearch.desktop.app import BackgroundServer
from deepsearch.ingest.pipeline import index_folders
from deepsearch.models.fake import FakeEmbedder
from deepsearch.store.db import connect

TOKEN = "mcp-session-token"


class Assistant:
    """The assistant's end: writes a request, reads one line back."""

    def __init__(self, home: Path) -> None:
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("DEEPSEARCH_")}
        self.process = subprocess.Popen(
            [sys.executable, "-m", "deepsearch", "mcp"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env={**env, "DEEPSEARCH_HOME": str(home)},
        )
        self._last = 0

    def send(self, message: dict[str, Any]) -> None:
        assert self.process.stdin is not None
        line = json.dumps({"jsonrpc": "2.0", **message}, ensure_ascii=False)
        self.process.stdin.write(line.encode("utf-8") + b"\n")
        self.process.stdin.flush()

    def ask(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        self._last += 1
        self.send({"id": self._last, "method": method, "params": params or {}})
        assert self.process.stdout is not None
        answer = json.loads(self.process.stdout.readline())
        assert answer["id"] == self._last
        return answer["result"]

    def call(self, name: str, **arguments: Any) -> tuple[str, bool]:
        result = self.ask("tools/call", {"name": name, "arguments": arguments})
        return result["content"][0]["text"], result["isError"]


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "home"
    monkeypatch.setenv("DEEPSEARCH_HOME", str(home))
    return home


@pytest.fixture
def assistant(home: Path) -> Iterator[Assistant]:
    assistant = Assistant(home)
    yield assistant
    out, err = assistant.process.communicate(timeout=20)  # closes its input: it ends by itself
    assert (assistant.process.returncode, out, err) == (0, b"", b"")


@pytest.fixture
def service(tmp_path: Path, home: Path) -> Iterator[SearchService]:
    docs = (tmp_path / "מסמכים").resolve()
    for name, text in {
        "home/lease.md": "The apartment lease ends on 28 February.",
        "home/חוזה.md": "חוזה השכירות מסתיים בפברואר.",
        "private/diary.md": "The apartment lease worries me: heliotrope.",
    }.items():
        (docs / name).parent.mkdir(parents=True, exist_ok=True)
        (docs / name).write_text(text, encoding="utf-8")
    settings = Settings(
        index=IndexSettings(roots=[docs]),
        storage=StorageSettings(db_path=tmp_path / "i.db", vectors_path=tmp_path / "v.index"),
        assistants=AssistantSettings(enabled=True, folders=[docs / "home"]),
    )
    conn = connect(settings.storage.db_path)
    try:
        index_folders([docs], conn=conn, embedder=FakeEmbedder(64), settings=settings)
    finally:
        conn.close()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = int(sock.getsockname()[1])
    service = SearchService(settings, FakeEmbedder(64))
    server = BackgroundServer(create_app(service, token=TOKEN, port=port), port, service.close)
    server.start()
    service_file.write(port, TOKEN)
    try:
        yield service
    finally:
        service_file.remove()
        server.stop()


def test_an_assistant_searches_reads_and_never_sees_the_private_folder(
    service: SearchService, assistant: Assistant
) -> None:
    client = {"name": "test", "version": "1"}
    hello = assistant.ask(
        "initialize", {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": client}
    )
    assert hello["protocolVersion"] == "2025-11-25"
    assistant.send({"method": "notifications/initialized"})
    names = [tool["name"] for tool in assistant.ask("tools/list")["tools"]]
    assert names == ["search_files", "read_passage", "index_status"]

    found, failed = assistant.call("search_files", query="when does the apartment lease end")
    assert not failed
    assert "28 February" in found
    passage = int(found.split("28 February")[0].rsplit("passage ", 1)[1].split(")")[0])
    text, failed = assistant.call("read_passage", passage=passage)
    assert not failed
    assert "The apartment lease ends on 28 February." in text
    hebrew, _ = assistant.call("search_files", query="חוזה השכירות")
    assert "מסתיים בפברואר" in hebrew
    status, _ = assistant.call("index_status")
    assert "2 files" in status

    said = [found, text, hebrew, status]
    said += [assistant.call("search_files", query=q)[0] for q in ("heliotrope", "diary")]
    said += [assistant.call("read_passage", passage=n)[0] for n in range(1, 8)]
    assert not any("heliotrope" in answer or "diary" in answer for answer in said)

    service.update_assistant_settings(AssistantSettings())  # turned off in Settings
    text, failed = assistant.call("search_files", query="lease")
    assert failed
    assert "turned off" in text


def test_with_the_app_closed_the_assistant_is_told_to_ask_for_it(assistant: Assistant) -> None:
    text, failed = assistant.call("search_files", query="lease")
    assert failed
    assert text == "DeepSearch isn't running. Ask the user to open DeepSearch, then try again."
