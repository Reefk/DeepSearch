"""The three tools of ``deepsearch mcp`` (deepsearch/mcp/tools.py), with a made-up app."""

from typing import Any, cast

import pytest

from deepsearch.api import schemas
from deepsearch.api.client import ServiceClient, ServiceRefusedError, ServiceUnavailableError
from deepsearch.mcp.protocol import ToolError
from deepsearch.mcp.tools import CONTENT_NOTE, INSTRUCTIONS, NO_ANSWER, NOT_RUNNING, tools

NOON = 1_790_000_000 * 10**9  # in September 2026
LEASE = schemas.AssistantResult(
    path="lease.md", passage=17, place="lines 1-3", text="Ends on 28 February.", modified=NOON
)
PHOTO = schemas.AssistantResult(path="dog.jpg", passage=None, place="photo", text="", modified=NOON)


class App:
    """Answers with ``answer``, or fails with it."""

    def __init__(self, answer: object) -> None:
        self.answer = answer
        self.asked: list[tuple[object, ...]] = []

    def _reply(self, *asked: object) -> Any:
        self.asked.append(asked)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer

    def assistant_search(self, query: str, top: int) -> Any:
        return self._reply(query, top)

    def assistant_read(self, passage: int) -> Any:
        return self._reply(passage)

    def assistant_status(self) -> Any:
        return self._reply()


def run(app: App | None, tool_name: str, **arguments: object) -> str:
    offered = {tool.name: tool for tool in tools(lambda: cast(ServiceClient | None, app))}
    return offered[tool_name].run(arguments)


def found(*results: schemas.AssistantResult, **extra: Any) -> App:
    values: dict[str, Any] = {"filters": [], "meaning_pending": False, **extra}
    return App(schemas.AssistantFound(results=list(results), **values))


def test_matches_outside_the_type_are_shown_apart() -> None:
    """ "photo of ..." may be about words in a document (missed in the test of 2026-12-27)."""
    text = run(found(filters=["Image"], outside=[LEASE]), "search_files", query="photo of a lease")
    assert "No file of that type or time fits." in text
    assert text.index("have the words exactly") < text.index(LEASE.path)


def test_only_reading_tools_are_offered() -> None:
    offered = tools(lambda: None)
    assert [tool.name for tool in offered] == ["search_files", "read_passage", "index_status"]
    assert all(tool.schema["additionalProperties"] is False for tool in offered)


def test_the_assistant_is_told_what_it_can_find_and_what_it_cannot_see() -> None:
    """Claude answers "what can you do?" from these texts alone."""
    for text in (INSTRUCTIONS, tools(lambda: None)[0].description):
        for word in ("meaning", "Hebrew", "by what they show", "name", "last month"):
            assert word in text
    assert "Code and other files, by their name and folder only" in INSTRUCTIONS
    assert "code by name only" in tools(lambda: None)[0].description


def test_a_search_lists_the_files_with_the_text_and_where_to_read_on() -> None:
    app = found(LEASE, PHOTO)
    text = run(app, "search_files", query="lease", top=3)
    assert app.asked == [("lease", 3)]
    assert text.startswith(CONTENT_NOTE)
    assert "1. lease.md (lines 1-3, changed 2026-09-" in text
    assert "passage 17)\nEnds on 28 February." in text
    assert "2. dog.jpg (photo, changed 2026-09-" in text


def test_a_search_says_what_limited_it() -> None:
    text = run(found(LEASE, filters=["PDF"], meaning_pending=True), "search_files", query="pdf")
    assert "Only files that match: PDF. If none fits, search again without" in text
    assert "by words only" in text


def test_a_search_that_finds_nothing_says_so() -> None:
    text = run(found(), "search_files", query="lease")
    assert text == "No files found in the folders the user shared."


@pytest.mark.parametrize(
    ("earlier", "later", "end"),
    [
        (3, 9, "[Before it: passage 3; After it: passage 9]"),
        (None, 9, "[After it: passage 9]"),
        (None, None, "[This is the whole text.]"),
    ],
)
def test_reading_says_how_to_read_on(earlier: int | None, later: int | None, end: str) -> None:
    answer = schemas.AssistantText(
        path="lease.md", place="page 2", text="Rent is due.", earlier=earlier, later=later
    )
    text = run(App(answer), "read_passage", passage=5)
    assert text == f"lease.md (page 2)\n{CONTENT_NOTE}\n\nRent is due.\n\n{end}"


def test_status() -> None:
    answer = schemas.AssistantStatus(
        folders=["docs"], files=1200, last_indexed_at="2026-12-26", indexing=True
    )
    text = run(App(answer), "index_status")
    assert "1,200 files" in text
    assert "- docs" in text
    assert "being added right now" in text


@pytest.mark.parametrize(
    ("name", "arguments"),
    [
        ("search_files", {}),
        ("search_files", {"query": ""}),
        ("search_files", {"query": "a", "top": 50}),
        ("search_files", {"query": "a", "folder": "C:/"}),
        ("read_passage", {"passage": "seven"}),
        ("read_passage", {"passage": 0}),
    ],
)
def test_wrong_arguments_are_explained_and_never_reach_the_app(
    name: str, arguments: dict[str, Any]
) -> None:
    app = found()
    with pytest.raises(ToolError, match="These arguments don't work"):
        run(app, name, **arguments)
    assert app.asked == []


@pytest.mark.parametrize(
    ("app", "message"),
    [
        (None, NOT_RUNNING),
        (App(ServiceUnavailableError("timed out")), NO_ANSWER),
        (App(ServiceRefusedError("Turned off.")), "Turned off."),
    ],
)
def test_the_assistant_is_told_what_the_user_can_do(app: App | None, message: str) -> None:
    with pytest.raises(ToolError) as error:
        run(app, "index_status")
    assert str(error.value) == message
