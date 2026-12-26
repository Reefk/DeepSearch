"""The part of MCP we speak (deepsearch/mcp/protocol.py), message by message."""

import io
import json
from typing import Any

import pytest

from deepsearch.mcp.protocol import VERSIONS, Server, Tool, ToolError


def echo(arguments: dict[str, Any]) -> str:
    if arguments.get("text") == "refuse":
        raise ToolError("Not this one.")
    if arguments.get("text") == "break":
        raise RuntimeError("a secret detail")
    return str(arguments.get("text"))


@pytest.fixture
def server() -> Server:
    return Server(
        "test", "1.2.3", "Use it well.", [Tool("echo", "Echo", "Says it back.", {}, echo)]
    )


def ask(server: Server, method: str, params: object = None) -> dict[str, Any]:
    message = {"jsonrpc": "2.0", "id": 7, "method": method, "params": params}
    answer = server.answer(json.dumps(message).encode())
    assert answer is not None
    assert (answer["jsonrpc"], answer["id"]) == ("2.0", 7)
    return answer


@pytest.mark.parametrize("version", VERSIONS)
def test_a_version_we_know_is_agreed(server: Server, version: str) -> None:
    result = ask(server, "initialize", {"protocolVersion": version})["result"]
    assert result["protocolVersion"] == version
    assert result["capabilities"] == {"tools": {}}
    assert result["serverInfo"] == {"name": "test", "version": "1.2.3"}
    assert result["instructions"] == "Use it well."


@pytest.mark.parametrize("params", [{"protocolVersion": "2099-01-01"}, {}, None])
def test_an_unknown_version_gets_our_newest(server: Server, params: object) -> None:
    assert ask(server, "initialize", params)["result"]["protocolVersion"] == VERSIONS[-1]


def test_the_tools_are_listed_as_read_only(server: Server) -> None:
    [tool] = ask(server, "tools/list")["result"]["tools"]
    assert (tool["name"], tool["inputSchema"]) == ("echo", {})
    assert tool["annotations"]["readOnlyHint"] is True


def test_ping(server: Server) -> None:
    assert ask(server, "ping")["result"] == {}


def test_a_tool_answers_with_text(server: Server) -> None:
    result = ask(server, "tools/call", {"name": "echo", "arguments": {"text": "שלום"}})["result"]
    assert result == {"content": [{"type": "text", "text": "שלום"}], "isError": False}


def test_a_tool_that_cannot_answer_says_why(server: Server) -> None:
    result = ask(server, "tools/call", {"name": "echo", "arguments": {"text": "refuse"}})["result"]
    assert result == {"content": [{"type": "text", "text": "Not this one."}], "isError": True}


def test_a_broken_tool_keeps_its_details_to_itself(
    server: Server, caplog: pytest.LogCaptureFixture
) -> None:
    result = ask(server, "tools/call", {"name": "echo", "arguments": {"text": "break"}})["result"]
    assert result["isError"] is True
    assert "secret" not in json.dumps(result) + caplog.text


@pytest.mark.parametrize(
    ("method", "params", "code"),
    [
        ("resources/list", {}, -32601),
        ("server/discover", {}, -32601),
        ("tools/call", {"name": "delete"}, -32602),
        ("tools/call", {"name": "echo", "arguments": ["a"]}, -32602),
        ("tools/list", [1], -32602),
    ],
)
def test_what_we_do_not_offer_is_an_error(
    server: Server, method: str, params: object, code: int
) -> None:
    assert ask(server, method, params)["error"]["code"] == code


@pytest.mark.parametrize(
    "message",
    [
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 1}},
        {"jsonrpc": "2.0", "id": 3, "result": {}},
    ],
)
def test_a_notification_gets_no_answer(server: Server, message: dict[str, Any]) -> None:
    assert server.answer(json.dumps(message).encode()) is None


@pytest.mark.parametrize(
    ("line", "code"),
    [
        (b"{", -32700),
        (b"\xff\xfe", -32700),
        (b"[" * 200_000, -32700),
        (b"[]", -32600),
        (b"3", -32600),
    ],
    ids=["cut", "not text", "too deep", "list", "number"],
)
def test_a_line_that_is_no_request_is_an_error(server: Server, line: bytes, code: int) -> None:
    answer = server.answer(line)
    assert answer is not None
    assert (answer["id"], answer["error"]["code"]) == (None, code)


def test_each_request_gets_one_line_until_the_input_ends(server: Server) -> None:
    call = {"name": "echo", "arguments": {"text": "one\ntwo\u2028three"}}
    messages = [
        b'{"id": 1, "method": "ping"}\r\n',
        b"\n",
        b'{"method": "notifications/initialized"}\n',
        b"nonsense\n",
        json.dumps({"id": "b", "method": "tools/call", "params": call}).encode() + b"\n",
    ]
    out = io.BytesIO()

    server.serve(io.BytesIO(b"".join(messages)), out)

    lines = [json.loads(line) for line in out.getvalue().decode("utf-8").splitlines()]
    assert [line["id"] for line in lines] == [1, None, "b"]
    assert lines[2]["result"]["content"][0]["text"] == "one\ntwo\u2028three"
