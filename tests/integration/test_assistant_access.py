"""What AI assistants may see (ADR-031), through the API: only the shared folders, only while the
switch is on, whatever way is tried: other folders' words, copies, passage numbers, links."""

import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from deepsearch.api.app import create_app
from deepsearch.api.assistant import MAX_READ_CHARS, NO_FOLDERS, NOT_IN_USE, NOT_SHARED, OFF
from deepsearch.api.reachable import Reachability
from deepsearch.api.security import TOKEN_HEADER
from deepsearch.api.service import SearchService
from deepsearch.core.config import AssistantSettings, IndexSettings, Settings, StorageSettings
from deepsearch.ingest.pipeline import index_folders
from deepsearch.models.fake import FakeEmbedder
from deepsearch.store.db import connect

TOKEN = "assistant-test-token"
PORT = 8766
SECRET = "The passphrase is heliotrope, and the orchard lease is hidden here."
LEASE = "The orchard lease ends on 28 February. Rent is due monthly."
LONG = "\n\n".join(f"Paragraph {n}: the orchard needs care, step {n * 7919}." for n in range(400))


@pytest.fixture(scope="module")
def root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("מסמכים").resolve()
    files = {
        "shared/lease.md": LEASE,
        "shared/חוזה.md": "חוזה השכירות של המטע מסתיים בפברואר.",
        "shared/long.txt": LONG,
        "shared/skipped/old lease.md": "An old orchard lease, skipped since.",
        "private/heliotrope lease.md": SECRET,
        "private/copy of lease.md": LEASE,  # the same content as the shared one
        "shared-not/lease two.md": "The orchard lease of the neighbour.",
    }
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


@pytest.fixture(scope="module", params=["hybrid", "lexical", "semantic"])
def settings(
    request: pytest.FixtureRequest, root: Path, tmp_path_factory: pytest.TempPathFactory
) -> Settings:
    data = tmp_path_factory.mktemp("index")
    settings = Settings.model_validate(
        {
            "index": IndexSettings(roots=[root]),
            "storage": StorageSettings(db_path=data / "index.db", vectors_path=data / "v.index"),
            "search": {"mode": request.param},
        }
    )
    conn = connect(settings.storage.db_path)
    try:
        index_folders([root], conn=conn, embedder=FakeEmbedder(64), settings=settings)
    finally:
        conn.close()
    return settings


class Assistant:
    def __init__(self, client: TestClient, service: SearchService) -> None:
        self.client = client
        self.service = service

    def share(self, *folders: Path, enabled: bool = True) -> None:
        self.service.update_assistant_settings(
            AssistantSettings(enabled=enabled, folders=list(folders))
        )

    def search(self, query: str, top: int = 10) -> dict[str, Any]:
        answer = self.client.post("/api/assistant/search", json={"query": query, "top": top})
        assert answer.status_code == 200, answer.text
        return answer.json()

    def read(self, passage: int) -> Any:
        return self.client.post("/api/assistant/read", json={"passage": passage})


@pytest.fixture
def assistant(settings: Settings, root: Path) -> Iterator[Assistant]:
    service = SearchService(settings, FakeEmbedder(64), reachability=Reachability(ttl=0))
    app = create_app(service, token=TOKEN, port=PORT)
    with TestClient(
        app, base_url=f"http://127.0.0.1:{PORT}", headers={TOKEN_HEADER: TOKEN}
    ) as client:
        assistant = Assistant(client, service)
        assistant.share(root / "shared")
        yield assistant


def all_passages(settings: Settings) -> dict[int, set[str]]:
    conn = connect(settings.storage.db_path)
    try:
        rows = conn.execute(
            "SELECT chunks.id, files.path FROM chunks JOIN files USING (content_id)"
        ).fetchall()
    finally:
        conn.close()
    found: dict[int, set[str]] = {}
    for chunk_id, path in rows:
        found.setdefault(int(chunk_id), set()).add(str(path))
    return found


# --- off, or nothing shared ----------------------------------------------------------------------


@pytest.mark.parametrize("folders", [[], ["shared"]])
def test_everything_is_refused_while_the_switch_is_off(
    assistant: Assistant, root: Path, folders: list[str]
) -> None:
    assistant.share(*[root / name for name in folders], enabled=False)
    refused(assistant, OFF)


def test_everything_is_refused_until_a_folder_is_shared(assistant: Assistant) -> None:
    assistant.share()
    refused(assistant, NO_FOLDERS)


def test_a_folder_that_is_not_searched_shares_nothing(assistant: Assistant, root: Path) -> None:
    assistant.share(root.parent, root.parent / "elsewhere", Path("relative"))
    refused(assistant, NOT_IN_USE)


def test_a_drive_that_is_away_shares_nothing(settings: Settings, root: Path) -> None:
    chosen = AssistantSettings(enabled=True, folders=[root / "shared"])
    away = Reachability(lambda _: False)
    service = SearchService(
        settings.model_copy(update={"assistants": chosen}), FakeEmbedder(64), reachability=away
    )
    app = create_app(service, token=TOKEN, port=PORT)
    base = f"http://127.0.0.1:{PORT}"
    with TestClient(app, base_url=base, headers={TOKEN_HEADER: TOKEN}) as client:
        refused(Assistant(client, service), NOT_IN_USE)


def refused(assistant: Assistant, why: str) -> None:
    client = assistant.client
    for answer in (
        client.post("/api/assistant/search", json={"query": "lease"}),
        client.post("/api/assistant/read", json={"passage": 1}),
        client.get("/api/assistant/status"),
    ):
        assert (answer.status_code, answer.json()) == (409, {"detail": why})


def test_the_token_is_needed(assistant: Assistant) -> None:
    answer = assistant.client.get("/api/assistant/status", headers={TOKEN_HEADER: "wrong"})
    assert answer.status_code == 401


def test_it_is_off_by_default() -> None:
    assert Settings().assistants == AssistantSettings(enabled=False, folders=[])


# --- search --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "query",
    [
        "orchard lease",
        "heliotrope",
        "passphrase",
        "copy of lease",
        "lease two",
        "חוזה",
        "md",
        "txt",
    ],
)
def test_search_never_names_a_file_outside_the_shared_folder(
    assistant: Assistant, root: Path, query: str
) -> None:
    answer = assistant.client.post("/api/assistant/search", json={"query": query, "top": 10})
    assert answer.status_code == 200
    for result in answer.json()["results"]:
        assert Path(result["path"]).is_relative_to(root / "shared")
    for word in ("heliotrope", "private", "copy of", "neighbour"):
        assert word not in answer.text


def test_a_shared_file_is_found_under_its_shared_path_only(
    assistant: Assistant, root: Path
) -> None:
    """Its copy in the private folder comes first by name, and isn't told of."""
    found = {r["path"]: r for r in assistant.search("orchard lease")["results"]}
    lease = found[str(root / "shared" / "lease.md")]
    assert "28 February" in lease["text"]
    assert lease["passage"] is not None


def test_a_query_with_only_filters_lists_only_shared_files(
    assistant: Assistant, root: Path
) -> None:
    results = assistant.search("text files from this year")["results"]
    assert all(Path(r["path"]).is_relative_to(root / "shared") for r in results)


def test_a_phrase_outside_the_type_asked_for_is_shown_apart(
    assistant: Assistant, root: Path
) -> None:
    answer = assistant.search("photo of rent is due monthly")
    assert answer["filters"] == ["Image"]
    assert str(root / "shared" / "lease.md") in [r["path"] for r in answer["outside"]]


@pytest.mark.parametrize(
    "query", ["photo of the passphrase is heliotrope", "photo of the orchard lease"]
)
def test_matches_outside_the_type_are_only_from_shared_folders(
    assistant: Assistant, root: Path, query: str
) -> None:
    answer = assistant.search(query)
    assert answer["filters"]
    for result in answer["outside"]:
        assert Path(result["path"]).is_relative_to(root / "shared")
        assert "heliotrope" not in result["text"]


def test_the_same_words_in_another_order_are_not_shown(assistant: Assistant) -> None:
    assert assistant.search("photo of monthly due is rent")["outside"] == []


def test_a_query_without_a_type_has_nothing_outside(assistant: Assistant) -> None:
    assert assistant.search("orchard lease")["outside"] == []


def test_sharing_a_folder_takes_effect_at_once(assistant: Assistant, root: Path) -> None:
    assistant.share(root / "private")
    paths = {Path(r["path"]) for r in assistant.search("orchard lease")["results"]}
    assert paths
    assert all(path.is_relative_to(root / "private") for path in paths)


def test_a_skipped_folder_is_not_shared(assistant: Assistant, root: Path) -> None:
    """From the moment it is skipped, though its files leave the index a little later."""
    index = IndexSettings(roots=[root], exclude_folders=[root / "shared" / "skipped"])
    assistant.service.update_index_settings(index)
    answer = assistant.search("old orchard lease skipped")
    assert not any("skipped" in result["path"] for result in answer["results"])
    outside = assistant.search("photo of an old orchard lease, skipped")["outside"]
    assert not any("skipped" in result["path"] for result in outside)


@pytest.mark.parametrize("body", [{"query": ""}, {"query": "a", "top": 11}, {"query": "a" * 501}])
def test_too_much_is_refused(assistant: Assistant, body: dict[str, Any]) -> None:
    assert assistant.client.post("/api/assistant/search", json=body).status_code == 422


# --- reading -------------------------------------------------------------------------------------


def test_only_passages_of_shared_files_can_be_read(
    assistant: Assistant, settings: Settings, root: Path
) -> None:
    """Every number there is, tried one by one."""
    for passage, paths in all_passages(settings).items():
        answer = assistant.read(passage)
        shared = [path for path in paths if Path(path).is_relative_to(root / "shared")]
        if shared:
            assert answer.json()["path"] in shared
        else:
            assert (answer.status_code, answer.json()) == (404, {"detail": NOT_SHARED})


def test_a_number_that_does_not_exist_gets_the_same_answer(assistant: Assistant) -> None:
    for number in (999_999, 2**63 - 1):
        answer = assistant.read(number)
        assert (answer.status_code, answer.json()) == (404, {"detail": NOT_SHARED})
    assert assistant.read(2**63).status_code == 422


def test_a_long_file_is_read_in_steps_that_miss_nothing(
    assistant: Assistant, settings: Settings, root: Path
) -> None:
    path = str(root / "shared" / "long.txt")
    first = min(i for i, paths in all_passages(settings).items() if path in paths)
    text = ""
    step: int | None = first
    while step is not None:
        part = assistant.read(step).json()
        assert len(part["text"]) <= MAX_READ_CHARS
        text += part["text"] + "\n"
        step = part["later"]
    assert all(f"step {n * 7919}." in text for n in range(400))


def test_a_folder_replaced_by_a_link_leads_nowhere(settings: Settings, tmp_path: Path) -> None:
    """Indexed as a real folder, then swapped for a link to a private one: the index still has the
    old path, but it now points outside."""
    docs, private = tmp_path / "docs", tmp_path / "private"
    (docs / "notes").mkdir(parents=True)
    private.mkdir()
    (docs / "notes" / "plan.md").write_text("The orchard plan.", encoding="utf-8")
    (private / "plan.md").write_text("The orchard plan.", encoding="utf-8")
    storage = StorageSettings(db_path=tmp_path / "i.db", vectors_path=tmp_path / "v.index")
    mine = settings.model_copy(
        update={
            "index": IndexSettings(roots=[docs]),
            "storage": storage,
            "assistants": AssistantSettings(enabled=True, folders=[docs]),
        }
    )
    conn = connect(storage.db_path)
    try:
        index_folders([docs], conn=conn, embedder=FakeEmbedder(64), settings=mine)
    finally:
        conn.close()
    service = SearchService(mine, FakeEmbedder(64))
    app = create_app(service, token=TOKEN, port=PORT)
    base = f"http://127.0.0.1:{PORT}"
    with TestClient(app, base_url=base, headers={TOKEN_HEADER: TOKEN}) as client:
        assistant = Assistant(client, service)
        [found] = assistant.search("orchard plan")["results"]
        (docs / "notes" / "plan.md").unlink()
        (docs / "notes").rmdir()
        link(docs / "notes", private)

        assert assistant.search("orchard plan")["results"] == []
        assert assistant.read(found["passage"]).status_code == 404


def link(at: Path, to: Path) -> None:
    if sys.platform == "win32":  # a junction: a symlink needs administrator rights
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(at), str(to)], check=True, stdout=subprocess.DEVNULL
        )
    else:
        at.symlink_to(to)


# --- status --------------------------------------------------------------------------------------


def test_status_counts_only_the_shared_files(assistant: Assistant, root: Path) -> None:
    answer = assistant.client.get("/api/assistant/status").json()
    assert answer["folders"] == [str(root / "shared")]
    assert answer["files"] == 4
    assert answer["last_indexed_at"]
    assert answer["indexing"] is False
