"""The Settings page's actions (api/library.py): folder lists, update and delete the index.

The indexer is a small fake that records calls: Library only starts, stops and asks it whether it
runs. The service and the config file are real.
"""

import threading
import time
from pathlib import Path
from typing import cast

import pytest
import yaml

from deepsearch.api.indexer import Indexer
from deepsearch.api.library import FolderError, Library, parse_folder
from deepsearch.api.service import SearchService
from deepsearch.api.watcher import Change
from deepsearch.core.config import IndexSettings, Settings, StorageSettings
from deepsearch.ingest.pipeline import index_folders
from deepsearch.models.fake import FakeEmbedder
from deepsearch.store.db import connect


class FakeIndexer:
    def __init__(self) -> None:
        self.starts = 0
        self.stops: list[float | None] = []
        self.agains: list[bool] = []
        self.running = False

    def start(self, *, again: bool = True, only_queued: bool = False) -> bool:
        self.starts += 1
        self.agains.append(again)
        return not self.running

    def stop(self, timeout: float | None = None) -> bool:
        self.stops.append(timeout)
        return True


class Setup:
    def __init__(self, tmp_path: Path) -> None:
        self.home = (tmp_path / "בית").resolve()
        self.data = self.home / "data"
        self.config = self.home / "config" / "config.yaml"
        self.settings = Settings(
            storage=StorageSettings(
                db_path=self.data / "index.db", vectors_path=self.data / "vectors.usearch"
            )
        )
        self.service = SearchService(self.settings, embedder=None)
        self.indexer = FakeIndexer()
        self.library = Library(self.service, cast(Indexer, self.indexer), self.config)

    def folder(self, *parts: str) -> Path:
        path = self.home.joinpath("docs", *parts)
        path.mkdir(parents=True, exist_ok=True)
        return path.resolve()

    def saved(self) -> dict[str, list[str]]:
        return yaml.safe_load(self.config.read_text(encoding="utf-8"))["index"]


@pytest.fixture
def setup(tmp_path: Path) -> Setup:
    return Setup(tmp_path)


def with_roots(setup: Setup, *roots: Path, excluded: tuple[Path, ...] = ()) -> None:
    """Start from a list of searched folders, without going through the library."""
    index = IndexSettings(roots=list(roots), exclude_folders=list(excluded))
    setup.service.update_index_settings(index)


# --- parse_folder ------------------------------------------------------------------------------


def test_parse_folder_gives_the_resolved_folder(tmp_path: Path) -> None:
    folder = tmp_path / "מסמכים"
    folder.mkdir()

    assert parse_folder(str(folder)) == folder.resolve()


@pytest.mark.parametrize("quote", ['"', "'"])
def test_quotes_and_spaces_around_a_pasted_path_are_dropped(tmp_path: Path, quote: str) -> None:
    assert parse_folder(f"  {quote}{tmp_path}{quote} \n") == tmp_path.resolve()


def test_an_empty_path_is_refused() -> None:
    with pytest.raises(FolderError, match="paste a folder"):
        parse_folder('  ""  ')


def test_a_relative_path_is_refused() -> None:
    with pytest.raises(FolderError, match="full path"):
        parse_folder("some/relative/folder")


def test_a_missing_folder_is_refused(tmp_path: Path) -> None:
    with pytest.raises(FolderError, match="doesn't exist"):
        parse_folder(str(tmp_path / "nowhere"))


def test_a_file_is_refused_as_a_folder(tmp_path: Path) -> None:
    file = tmp_path / "notes.txt"
    file.write_text("hello", encoding="utf-8")

    with pytest.raises(FolderError, match="isn't a folder"):
        parse_folder(str(file))


def test_a_very_long_path_is_refused(tmp_path: Path) -> None:
    with pytest.raises(FolderError, match="too long"):
        parse_folder(str(tmp_path / ("x" * 1500)))


# --- searched folders --------------------------------------------------------------------------


def test_adding_a_folder_saves_it_updates_the_service_and_starts_indexing(setup: Setup) -> None:
    folder = setup.folder("עבודה")

    message = setup.library.add_folder(str(folder))

    assert "Added" in message
    assert setup.saved()["roots"] == [str(folder)]
    assert setup.service.settings.index.roots == [folder]
    assert setup.library.roots == [folder]
    assert setup.indexer.starts == 1


def test_adding_a_folder_keeps_the_other_roots(setup: Setup) -> None:
    first, second = setup.folder("a"), setup.folder("b")
    setup.library.add_folder(str(first))

    setup.library.add_folder(str(second))

    assert setup.library.roots == [first, second]
    assert setup.saved()["roots"] == [str(first), str(second)]


def test_adding_the_same_folder_again_is_refused(setup: Setup) -> None:
    folder = setup.folder("a")
    setup.library.add_folder(str(folder))

    with pytest.raises(FolderError, match="already in the list"):
        setup.library.add_folder(str(folder))

    assert setup.library.roots == [folder]


def test_a_folder_inside_a_root_is_refused(setup: Setup) -> None:
    root = setup.folder("a")
    inner = setup.folder("a", "inner")
    setup.library.add_folder(str(root))
    starts = setup.indexer.starts

    with pytest.raises(FolderError, match="already searched"):
        setup.library.add_folder(str(inner))

    assert setup.library.roots == [root]
    assert setup.indexer.starts == starts


def test_adding_a_parent_folder_replaces_the_roots_inside_it(setup: Setup) -> None:
    parent = setup.folder("a")
    inner1, inner2, other = setup.folder("a", "x"), setup.folder("a", "y"), setup.folder("b")
    with_roots(setup, inner1, inner2, other)

    message = setup.library.add_folder(str(parent))

    assert setup.library.roots == [other, parent]
    assert setup.saved()["roots"] == [str(other), str(parent)]
    assert "now part of it" in message


def test_adding_a_folder_makes_it_searched_again_if_it_was_skipped(setup: Setup) -> None:
    skipped = setup.folder("a", "private")
    with_roots(setup, setup.folder("b"), excluded=(skipped,))

    setup.library.add_folder(str(skipped))

    assert setup.library.excluded == []


def test_a_refused_folder_changes_nothing(setup: Setup, tmp_path: Path) -> None:
    with pytest.raises(FolderError):
        setup.library.add_folder(str(tmp_path / "nowhere"))

    assert not setup.config.exists()
    assert setup.library.roots == []
    assert setup.indexer.starts == 0


def test_removing_a_folder_saves_the_list_and_starts_a_run(setup: Setup) -> None:
    first, second = setup.folder("a"), setup.folder("b")
    with_roots(setup, first, second)

    message = setup.library.remove_folder(str(first))

    assert "Removed" in message
    assert setup.library.roots == [second]
    assert setup.saved()["roots"] == [str(second)]
    assert setup.indexer.starts == 1


def test_removing_a_folder_also_forgets_the_skipped_folders_inside_it(setup: Setup) -> None:
    root, skipped = setup.folder("a"), setup.folder("a", "private")
    other_root, other_skipped = setup.folder("b"), setup.folder("b", "tmp")
    with_roots(setup, root, other_root, excluded=(skipped, other_skipped))

    setup.library.remove_folder(str(root))

    assert setup.library.excluded == [other_skipped]


def test_removing_a_folder_that_is_not_in_the_list_is_refused(setup: Setup) -> None:
    with_roots(setup, setup.folder("a"))

    with pytest.raises(FolderError, match="isn't in the list of searched folders"):
        setup.library.remove_folder(str(setup.folder("b")))


def test_a_folder_gone_from_disk_can_still_be_removed(setup: Setup) -> None:
    gone = setup.home / "unplugged"
    with_roots(setup, gone)

    setup.library.remove_folder(f'"{gone}"')

    assert setup.library.roots == []


# --- skipped folders ---------------------------------------------------------------------------


def test_skipping_a_folder_inside_a_root_saves_it(setup: Setup) -> None:
    root, inner = setup.folder("a"), setup.folder("a", "private")
    with_roots(setup, root)

    message = setup.library.exclude_folder(str(inner))

    assert "will be skipped" in message
    assert setup.library.excluded == [inner]
    assert setup.saved()["exclude_folders"] == [str(inner)]
    assert setup.indexer.starts == 1


def test_a_skipped_folder_must_be_inside_a_root(setup: Setup) -> None:
    with_roots(setup, setup.folder("a"))

    with pytest.raises(FolderError, match="isn't inside a searched folder"):
        setup.library.exclude_folder(str(setup.folder("b")))


def test_a_root_cannot_be_skipped(setup: Setup) -> None:
    root = setup.folder("a")
    with_roots(setup, root)

    with pytest.raises(FolderError, match="remove it from that list"):
        setup.library.exclude_folder(str(root))


def test_skipping_a_folder_twice_or_inside_a_skipped_one_is_refused(setup: Setup) -> None:
    root, skipped = setup.folder("a"), setup.folder("a", "private")
    deeper = setup.folder("a", "private", "deeper")
    with_roots(setup, root, excluded=(skipped,))

    with pytest.raises(FolderError, match="already skipped"):
        setup.library.exclude_folder(str(skipped))
    with pytest.raises(FolderError, match="already skipped"):
        setup.library.exclude_folder(str(deeper))


def test_skipping_a_parent_replaces_the_skipped_folders_inside_it(setup: Setup) -> None:
    root, parent = setup.folder("a"), setup.folder("a", "p")
    child = setup.folder("a", "p", "c")
    with_roots(setup, root, excluded=(child,))

    setup.library.exclude_folder(str(parent))

    assert setup.library.excluded == [parent]


def test_including_a_skipped_folder_searches_it_again(setup: Setup) -> None:
    root, skipped = setup.folder("a"), setup.folder("a", "private")
    with_roots(setup, root, excluded=(skipped,))

    message = setup.library.include_folder(str(skipped))

    assert "searched again" in message
    assert setup.library.excluded == []
    assert "exclude_folders" not in setup.saved()
    assert setup.indexer.starts == 1


def test_including_a_folder_that_is_not_skipped_is_refused(setup: Setup) -> None:
    with_roots(setup, setup.folder("a"))

    with pytest.raises(FolderError, match="isn't in the list of skipped folders"):
        setup.library.include_folder(str(setup.folder("a", "x")))


def test_always_skipped_names_come_from_the_settings(setup: Setup) -> None:
    assert ".git" in setup.library.always_skipped


# --- the index ---------------------------------------------------------------------------------


def test_update_with_no_folders_is_refused(setup: Setup) -> None:
    with pytest.raises(FolderError, match="Add a folder first"):
        setup.library.update()

    assert setup.indexer.starts == 0


def test_update_starts_a_run(setup: Setup) -> None:
    with_roots(setup, setup.folder("a"))

    message = setup.library.update()

    assert message.startswith("Indexing:")
    assert setup.indexer.starts == 1


def test_update_while_running_says_it_will_run_again(setup: Setup) -> None:
    with_roots(setup, setup.folder("a"))
    setup.indexer.running = True

    message = setup.library.update()

    assert "already running" in message


def test_stop_passes_the_timeout_to_the_indexer(setup: Setup) -> None:
    assert setup.library.stop(2.5) is True

    assert setup.indexer.stops == [2.5]


def test_delete_index_removes_the_index_files_and_keeps_the_folder_lists(setup: Setup) -> None:
    root = setup.folder("a")
    with_roots(setup, root)
    setup.data.mkdir(parents=True)
    files = [setup.data / "index.db", setup.data / "vectors.usearch"]
    for file in files:
        file.write_bytes(b"data")

    message = setup.library.delete_index()

    assert "deleted" in message
    assert not any(file.exists() for file in files)
    assert setup.library.roots == [root]


def test_delete_index_is_refused_while_indexing_runs(setup: Setup) -> None:
    setup.data.mkdir(parents=True)
    db = setup.data / "index.db"
    db.write_bytes(b"data")
    setup.indexer.running = True

    with pytest.raises(FolderError, match="still stopping"):
        setup.library.delete_index()

    assert db.exists()


def test_a_config_file_that_cannot_be_changed_is_reported_in_plain_words(setup: Setup) -> None:
    setup.config.parent.mkdir(parents=True)
    setup.config.write_text("index: [broken\n", encoding="utf-8")

    with pytest.raises(FolderError, match="Couldn't save the settings"):
        setup.library.add_folder(str(setup.folder("a")))

    assert setup.library.roots == []
    assert setup.indexer.starts == 0


# --- scheduled checks (ADR-023, step 4) -----------------------------------------------------------


def test_a_check_without_folders_starts_nothing(setup: Setup) -> None:
    assert setup.library.check() is False
    assert setup.indexer.starts == 0


def test_a_check_starts_a_run_that_queues_nothing_behind_another(setup: Setup) -> None:
    with_roots(setup, setup.folder("a"))

    assert setup.library.check() is True
    assert setup.indexer.agains == [False]


def indexed_with(setup: Setup, root: Path, embedder: FakeEmbedder) -> None:
    (root / "notes.txt").write_text("Soup with basil and garlic.", encoding="utf-8")
    conn = connect(setup.settings.storage.db_path)
    try:
        index_folders([root], conn=conn, embedder=embedder, settings=setup.settings)
    finally:
        conn.close()


def with_model(setup: Setup, embedder: FakeEmbedder) -> None:
    """The app started with ``embedder`` as its model."""
    setup.service = SearchService(setup.service.settings, embedder)
    setup.library = Library(setup.service, cast(Indexer, setup.indexer), setup.config)


def test_a_new_model_starts_embedding_again_at_once(setup: Setup) -> None:
    root = setup.folder("a")
    with_roots(setup, root)
    indexed_with(setup, root, FakeEmbedder())
    with_model(setup, FakeEmbedder(name="another-model"))

    setup.library.keep_up_to_date(first_check_after=3600)  # long before the first check

    assert setup.indexer.agains == [False]
    setup.library.quit()


def test_the_start_up_look_leaves_the_service_usable_from_its_own_thread(setup: Setup) -> None:
    # SQLite connections belong to the thread that opened them; the service answers requests on
    # the server's thread, the start-up look runs on another.
    root = setup.folder("a")
    with_roots(setup, root)
    indexed_with(setup, root, FakeEmbedder())
    with_model(setup, FakeEmbedder(name="another-model"))
    setup.library.keep_up_to_date(first_check_after=3600)
    answers: list[object] = []

    server = threading.Thread(target=lambda: answers.append(setup.service.status().rebuild))
    server.start()
    server.join(10)

    assert answers and answers[0] is not None
    setup.library.quit()


def test_the_same_model_waits_for_the_first_check(setup: Setup) -> None:
    root = setup.folder("a")
    with_roots(setup, root)
    indexed_with(setup, root, FakeEmbedder())
    with_model(setup, FakeEmbedder())

    setup.library.keep_up_to_date(first_check_after=3600)

    assert setup.indexer.starts == 0
    setup.library.quit()


def test_the_checks_start_and_stop_with_the_library(setup: Setup) -> None:
    with_roots(setup, setup.folder("a"))

    setup.library.keep_up_to_date(first_check_after=0.01)
    deadline = time.monotonic() + 10
    while setup.indexer.starts == 0:
        assert time.monotonic() < deadline, "no check ran"
        time.sleep(0.01)
    setup.library.quit()

    assert setup.indexer.agains[0] is False
    assert setup.indexer.stops == [None]


# --- Stop and Delete keep the automatic updates (watcher, scheduled checks) ---------------------


def test_stop_leaves_the_watcher_and_the_checks_running(setup: Setup) -> None:
    with_roots(setup, setup.folder("a"))
    setup.library.keep_up_to_date(first_check_after=3600)
    watcher, checks = setup.library._watcher, setup.library._checks
    assert watcher is not None and checks is not None

    setup.library.stop()

    assert setup.library._watcher is watcher
    assert watcher._thread.is_alive() and checks._thread.is_alive()
    setup.library.quit()
    assert setup.library._watcher is None


def test_after_stop_a_saved_file_starts_nothing_until_a_scheduled_check(setup: Setup) -> None:
    root = setup.folder("a")
    with_roots(setup, root)
    setup.library.stop()

    setup.library.changed([Change(root / "notes.txt")])
    setup.library._check_all()
    assert setup.indexer.starts == 0

    assert setup.library.check() is True
    setup.library.changed([Change(root / "notes.txt")])
    assert setup.indexer.starts == 2


@pytest.mark.parametrize("ask", ["update", "add_folder"])
def test_after_the_index_is_deleted_only_the_user_starts_a_run(setup: Setup, ask: str) -> None:
    root = setup.folder("a")
    with_roots(setup, root)
    setup.library.delete_index()

    setup.library.changed([Change(root / "notes.txt")])
    assert setup.library.check() is False
    assert setup.indexer.starts == 0
    assert not setup.settings.storage.db_path.exists()  # nothing made it again

    if ask == "update":
        setup.library.update()
    else:
        setup.library.add_folder(str(setup.folder("b")))
    setup.library.changed([Change(root / "notes.txt")])
    assert setup.indexer.starts == 2


# --- what AI assistants may see (ADR-031) ---------------------------------------------------------


def shared(setup: Setup) -> list[Path]:
    """The shared folders in use now, after checking that the file says the same."""
    now = setup.library.assistants
    saved = yaml.safe_load(setup.config.read_text(encoding="utf-8"))["assistants"]
    assert saved == {"enabled": now.enabled, "folders": [str(folder) for folder in now.folders]}
    return now.folders


def test_assistants_are_switched_on_and_off(setup: Setup) -> None:
    assert "choose the folders" in setup.library.set_assistants(True)
    assert shared(setup) == []
    assert setup.library.assistants.enabled
    setup.library.set_assistants(False)
    assert shared(setup) == []
    assert not setup.library.assistants.enabled


def test_a_searched_folder_or_one_inside_it_can_be_shared(setup: Setup) -> None:
    with_roots(setup, setup.folder("a"))
    inner = setup.folder("a", "inner")
    setup.library.share_folder(f'"{inner}"')
    assert shared(setup) == [inner]
    setup.library.share_folder(str(setup.folder("a")))
    assert shared(setup) == [setup.folder("a")]  # it holds the other
    setup.library.unshare_folder(str(setup.folder("a")))
    assert shared(setup) == []


def test_nothing_else_can_be_shared(setup: Setup) -> None:
    a = setup.folder("a")
    with_roots(setup, a)
    setup.library.exclude_folder(str(setup.folder("a", "skipped")))
    setup.library.share_folder(str(setup.folder("a", "inner")))
    for folder, says in (
        (setup.folder("b"), "isn't inside a searched folder"),
        (a.parent, "isn't inside a searched folder"),
        (a / ".." / "b", "isn't inside a searched folder"),
        (setup.folder("a", "skipped", "deep"), "is skipped"),
        (setup.folder("a", "inner", "deep"), "already shared"),
        (a / "missing", "doesn't exist"),
    ):
        with pytest.raises(FolderError, match=says):
            setup.library.share_folder(str(folder))
    with pytest.raises(FolderError, match="isn't shared"):
        setup.library.unshare_folder(str(a))
    assert shared(setup) == [setup.folder("a", "inner")]


@pytest.mark.parametrize("leaves", ["removed", "skipped"])
def test_a_folder_that_leaves_the_search_stops_being_shared_for_good(
    setup: Setup, leaves: str
) -> None:
    a, inner = setup.folder("a"), setup.folder("a", "inner")
    with_roots(setup, a)
    setup.library.share_folder(str(inner))
    if leaves == "removed":
        setup.library.remove_folder(str(a))
        setup.library.add_folder(str(a))
    else:
        setup.library.exclude_folder(str(inner))
        setup.library.include_folder(str(inner))
    assert shared(setup) == []
