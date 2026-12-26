"""The part of MCP that offering tools needs, with the standard library only (ADR-031).

In simple words: the assistant starts this program and writes requests to its standard input, one
JSON message per line (JSON-RPC 2.0). Each gets one line back on standard output:

- ``initialize``: agree on the protocol's version, and say that we have tools;
- ``tools/list``: the tools, with a JSON schema of what each takes;
- ``tools/call``: run one, and answer with its text;
- ``ping``: still here.

A message without an ``id`` is a notification: it never gets an answer. Standard output carries the
protocol only, so nothing else may be printed there.
"""

import json
import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, BinaryIO, cast

log = logging.getLogger(__name__)

VERSIONS = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")
"""The protocol versions we speak, oldest first. What tools need is the same in all of them."""

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602


class ToolError(Exception):
    """A tool couldn't answer; the message tells the assistant why, and what the user can do."""


@dataclass(frozen=True)
class Tool:
    name: str
    title: str
    description: str
    """For the assistant: what it does and when to use it."""
    schema: dict[str, Any]
    run: Callable[[dict[str, Any]], str]
    """Takes the arguments (not checked yet) and answers with text; :class:`ToolError` if it
    can't."""

    def described(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "title": self.title,
            "description": self.description,
            "inputSchema": self.schema,
            "annotations": {"readOnlyHint": True, "openWorldHint": False},
        }


class _RequestError(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


class Server:
    def __init__(self, name: str, version: str, instructions: str, tools: Sequence[Tool]) -> None:
        self._about = {"name": name, "version": version}
        self._instructions = instructions
        self._tools = {tool.name: tool for tool in tools}

    def serve(self, requests: BinaryIO, answers: BinaryIO) -> None:
        """Answer each line of ``requests`` until it ends: the assistant closed it."""
        for line in requests:
            if not line.strip():
                continue
            answer = self.answer(line)
            if answer is not None:
                # ASCII only: no character in the text can be taken for a line end.
                answers.write(json.dumps(answer).encode("ascii") + b"\n")
                answers.flush()

    def answer(self, line: bytes) -> dict[str, Any] | None:
        """The answer to one message; ``None`` for a notification."""
        try:
            message: object = json.loads(line.decode("utf-8"))
        except ValueError, RecursionError:
            return _error(None, PARSE_ERROR, "Not a JSON message.")
        if not isinstance(message, dict):
            return _error(None, INVALID_REQUEST, "Expected one JSON-RPC request.")
        request = cast(dict[str, Any], message)
        method = request.get("method")
        if "id" not in request or not isinstance(method, str):
            return None  # a notification, or an answer to something we never ask
        try:
            result = self._handle(method, _object(request.get("params")))
        except _RequestError as exc:
            return _error(request["id"], exc.code, str(exc))
        return {"jsonrpc": "2.0", "id": request["id"], "result": result}

    def _handle(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        if method == "initialize":
            asked = params.get("protocolVersion")
            return {
                "protocolVersion": asked if asked in VERSIONS else VERSIONS[-1],
                "capabilities": {"tools": {}},
                "serverInfo": self._about,
                "instructions": self._instructions,
            }
        if method == "ping":
            return {}
        if method == "tools/list":
            return {"tools": [tool.described() for tool in self._tools.values()]}
        if method == "tools/call":
            return self._call(params)
        raise _RequestError(METHOD_NOT_FOUND, f"Unknown method: {method}")

    def _call(self, params: dict[str, Any]) -> dict[str, Any]:
        tool = self._tools.get(str(params.get("name")))
        if tool is None:
            raise _RequestError(INVALID_PARAMS, "There is no tool with this name.")
        arguments = _object(params.get("arguments"))
        try:
            text, failed = tool.run(arguments), False
        except ToolError as exc:
            text, failed = str(exc), True
        except Exception as exc:  # one failed call must not end the program
            log.warning("The tool %s failed: %s", tool.name, type(exc).__name__)
            text, failed = "Something went wrong in DeepSearch. Try again.", True
        return {"content": [{"type": "text", "text": text}], "isError": failed}


def _object(value: object) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise _RequestError(INVALID_PARAMS, "Expected an object with named values.")
    return cast(dict[str, Any], value)


def _error(request_id: object, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}
