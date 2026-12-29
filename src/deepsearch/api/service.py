"""What the local service does, apart from HTTP: search, file facts, previews and opening files.

It keeps the model loaded and the search open between requests, which is the point of the
service: a warm search takes milliseconds instead of the seconds a fresh ``deepsearch search``
spends loading the model. When ``deepsearch index`` (another process) changes the vector index,
the next search opens the new one.

After the model changes, search keeps working: until the new model's vectors are saved, results
come from words and names, and meaning search then covers the files embedded so far
(:meth:`rebuild` says how many; ADR-023 step 9).

All calls come from one thread (the service's event loop), which SQLite connections require.
"""

import logging
import os
import sqlite3
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path

from deepsearch import __version__
from deepsearch.api import programs, schemas
from deepsearch.api.reachable import Reachability, root_of
from deepsearch.api.security import inside_roots
from deepsearch.core.config import AppearanceSettings, AssistantSettings, IndexSettings, Settings
from deepsearch.ingest.extract.image import IMAGE_EXTENSIONS
from deepsearch.ingest.fs import file_attributes, fs_path, is_cloud_only
from deepsearch.ingest.scanner import outermost_roots
from deepsearch.models.embedder import Embedder
from deepsearch.models.idle import FreedWhenIdle
from deepsearch.models.image_model import ImageEmbedder
from deepsearch.search import factory, trust
from deepsearch.search.by_name import NameSearch
from deepsearch.search.filtered import (
    EXTRA_SHOWN,
    date_label,
    holds_phrase,
    is_phrase,
    listed_files,
    search_filtered,
    type_label,
)
from deepsearch.search.hybrid import MEANING, NAME, PHOTO, Ranked, Searcher
from deepsearch.search.lexical import LexicalSearch
from deepsearch.search.photos import Translate
from deepsearch.search.query_parser import FilterKind, ParsedQuery, parse
from deepsearch.search.results import FileHit, place
from deepsearch.search.semantic import model_of
from deepsearch.search.sorting import SORT_POOL, good_matches, in_order
from deepsearch.store import catalog, maintenance, scans, thumbnails
from deepsearch.store.catalog import FileStatus
from deepsearch.store.db import connect
from deepsearch.store.filters import FileFilter, Scope, scope_of
from deepsearch.store.vectors import image_index_path
from deepsearch.text.snippets import make_snippet, mark_words

log = logging.getLogger(__name__)

TYPE_FILTER_DEPTH = 5
"""With a type filter, search ``top * 5`` files (at least 50) and keep the matching ones."""

PHRASE_CANDIDATES = 50
"""How many files with every word of a phrase are checked for the phrase itself."""

FOLDERS_LISTED = 60
"""How many folders of each indexed folder the folder menu lists."""


@dataclass(frozen=True)
class PageToDraw:
    """A page of a PDF for the preview, and the words to mark on it."""

    path: Path
    number: int
    words: tuple[str, ...]


@dataclass(frozen=True)
class FolderChoice:
    """An indexed folder in the folder menu, and the names of the folders right inside it."""

    root: Path
    inside: tuple[str, ...]


@dataclass(frozen=True)
class FoundWithin:
    """The answer to :meth:`SearchService.search_within`."""

    hits: list[FileHit]
    asked: ParsedQuery
    """The query with the filters read in it."""
    meaning_pending: bool
    outside: list[FileHit] = field(default_factory=list[FileHit])
    """Files with the query word for word that those filters leave out, inside the same folders: a
    filter may be a misreading ("photo of ..." for words that are in a document)."""

    @property
    def words(self) -> str:
        return self.asked.text


NOTHING_INDEXED = "Nothing is indexed yet: add a folder in Settings."


class ServiceError(Exception):
    """A request the service can't do: the message says why, in plain words."""


def open_with_default_app(path: Path) -> None:
    """Open ``path`` the way a double-click would."""
    if sys.platform == "win32":
        os.startfile(path)  # the caller checked the path; Windows-only function
    else:
        command = "open" if sys.platform == "darwin" else "xdg-open"
        subprocess.Popen([command, str(path)])  # no shell; the caller checked the path


def show_in_folder(path: Path) -> None:
    """Open the folder that holds ``path`` in the file manager, with the file selected where the
    system can (Windows Explorer, macOS Finder; on Linux the folder only)."""
    if sys.platform == "win32":
        # "/select," then the path as its own argument: Explorer reads them as one, and Python
        # quotes a path with spaces. Explorer's exit code means nothing, so it isn't checked.
        subprocess.Popen(["explorer", "/select,", str(path)])  # no shell; the caller checked it
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path.parent)])


def rebuild_of(
    conn: sqlite3.Connection, settings: Settings, embedder: Embedder | None
) -> schemas.Rebuild | None:
    """How far embedding every file again has come: after the configured model changed (until
    the worker starts, no file has the new vectors) or after the indexer recorded the change
    (``catalog.REBUILD_KEY``). ``None`` when no rebuild goes on."""
    counts = catalog.status_counts(conn)
    total = counts[FileStatus.INDEXED] + counts[FileStatus.PENDING]
    stored = catalog.index_model(conn)
    if embedder is not None and stored is not None and stored != model_of(embedder, settings):
        return schemas.Rebuild(reason="model", covered=0, total=total)
    reason = catalog.rebuild_reason(conn)
    if reason is None:
        return None
    return schemas.Rebuild(
        reason="chunks" if reason == "chunks" else "model",
        covered=counts[FileStatus.INDEXED],
        total=total,
    )


class SearchService:
    def __init__(
        self,
        settings: Settings,
        embedder: Embedder | None,
        *,
        opener: Callable[[Path], None] = open_with_default_app,
        revealer: Callable[[Path], None] = show_in_folder,
        reachability: Reachability | None = None,
        model_coming: bool = False,
        image_model: ImageEmbedder | None = None,
        translate: Translate | None = None,
    ) -> None:
        """``model_coming``: started without the model, which is being downloaded (ADR-025):
        until :meth:`attach_embedder` gives it, searches use words and file names only.

        ``image_model``: photos are also found by what they show (Phase 10), Hebrew searches
        translated by ``translate`` for that part. Without it, by name and folder only."""
        quiet = settings.images.unload_minutes * 60
        self._image_model = (
            FreedWhenIdle(image_model, quiet) if image_model is not None and quiet else image_model
        )
        self._translate = translate
        self._settings = settings
        self._embedder = embedder
        self._model_coming = model_coming
        self._arriving: Embedder | None = None
        self._arriving_lock = threading.Lock()
        self._opener = opener
        self._revealer = revealer
        self._conn: sqlite3.Connection | None = None
        self._searchers: dict[str, tuple[Searcher, float]] = {}
        self._reach = reachability or Reachability()

    @property
    def settings(self) -> Settings:
        return self._settings

    def warm_up(self) -> threading.Thread | None:
        """Load the image model's text half in the background when there are photo vectors, so
        the first photo search doesn't wait for it (~5 s, 568 MB). None when there is nothing to
        load. A search meanwhile waits for the same load; it never loads twice."""
        model = self._image_model
        if model is None or not self._settings.images.search:
            return None
        if not image_index_path(self._settings.storage.vectors_path).exists():
            return None

        def load() -> None:
            try:
                model.embed_texts(["photo"])
            except Exception:  # the first search reports the problem; this is only a head start
                log.debug("Couldn't load the image model ahead of time", exc_info=True)

        thread = threading.Thread(target=load, name="image-model-warm-up", daemon=True)
        thread.start()
        return thread

    @property
    def waiting_for_model(self) -> bool:
        """Started without the model, and it hasn't arrived yet."""
        with self._arriving_lock:
            return self._model_coming and self._embedder is None and self._arriving is None

    def attach_embedder(self, embedder: Embedder) -> None:
        """The downloaded model (:class:`~deepsearch.api.model_setup.ModelSetup`, another thread):
        taken up by the service's own thread at its next search."""
        with self._arriving_lock:
            self._arriving = embedder

    def _take_arriving(self) -> None:
        with self._arriving_lock:
            arriving, self._arriving = self._arriving, None
        if arriving is not None:
            self._embedder = arriving
            self._model_coming = False
            self._searchers.clear()  # opened without meaning search

    def update_index_settings(self, index: IndexSettings) -> None:
        """Use a new folder list (the Settings page changed it): opening files and showing them
        in their folder follow it at once."""
        self._settings = self._settings.model_copy(update={"index": index})

    def update_appearance(self, appearance: AppearanceSettings) -> None:
        """How the window looks (changed in Settings): the next page follows it."""
        self._settings = self._settings.model_copy(update={"appearance": appearance})

    def update_assistant_settings(self, assistants: AssistantSettings) -> None:
        """What AI assistants may see (changed in Settings): their next request follows it."""
        self._settings = self._settings.model_copy(update={"assistants": assistants})

    def delete_index(self) -> None:
        """Close the index and delete its files (``store/maintenance.py``); the next request
        finds nothing indexed. Indexing must not be running."""
        self.close()
        storage = self._settings.storage
        try:
            maintenance.delete_index_files(storage.db_path, storage.vectors_path)
        except OSError as exc:
            raise ServiceError(
                f"Couldn't delete the index: {exc.strerror or exc}. If files are still "
                "being indexed, wait for it to finish and try again."
            ) from exc

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None
        self._searchers.clear()

    # --- search ---------------------------------------------------------------------------------

    def search(self, request: schemas.SearchRequest) -> schemas.SearchResponse:
        started = time.perf_counter()
        searcher, pending = self._ready(request.mode or self._settings.search.mode)
        read = self._understand(request.query, request.types, _ignored(request))
        parsed = self._with_menus(request, read)
        if parsed is not None:
            return self._answer_filtered(request, parsed, read, searcher, pending, started)
        photos_wanted = _wants_photos(request.types)
        depth = _depth(request.top, request.types)
        if request.sort != "best":
            depth = max(depth, SORT_POOL)
        found = factory.ranked(searcher, request.query, depth, photos_wanted=photos_wanted)
        # Judged on the whole search, before the type filter: "nothing answers this" is about
        # the files, not about one type of them.
        rule = factory.no_answer_rule(self._settings, self._embedder)
        no_answer = rule is not None and rule.hides(trust.signals(found.lists, found.coverage))
        hits = self._sorted(found, request.query, request)
        results = self._shown(hits, request.query, request.top, request.types)
        photos_shown = photos_wanted or any(PHOTO in r.matched_by for r in results)
        took = (time.perf_counter() - started) * 1000
        return schemas.SearchResponse(
            results=results,
            took_ms=round(took, 2),
            no_answer=no_answer,
            meaning_pending=pending,
            photos_searched_as=found.photo_query if photos_shown else None,
            removed=self._removed(request),
        )

    def _ready(self, mode: str) -> tuple[Searcher, bool]:
        """The search for ``mode``, and whether it does without meaning for now: while the model is
        still downloading, words and file names answer."""
        self._take_arriving()
        pending = mode != "lexical" and self._embedder is None and self._model_coming
        return self._searcher("lexical" if pending else mode), pending

    def search_within(self, query: str, top: int, folders: Sequence[str]) -> FoundWithin:
        """A search that sees only the files inside ``folders`` (as the index writes them): nothing
        else is ranked, counted or named. Filters in the query apply; related types count too."""
        searcher, pending = self._ready(self._settings.search.mode)
        asked = self._understand(query, (), ()) or ParsedQuery(text=query.strip())
        ext = (*asked.ext, *asked.related_ext())
        scope = scope_of(self._db(), replace(asked.file_filter(), ext=ext, within=tuple(folders)))
        assert scope is not None  # ``within`` is a filter, also when it is empty
        if not scope.files:
            hits: list[FileHit] = []
        elif not asked.text:  # only filters ("PDFs from last week"): the newest files
            hits = listed_files(self._db(), scope, top)
        else:
            photos = _wants_photos(asked.ext)
            hits = factory.ranked(
                searcher, asked.text, top, photos_wanted=photos, scope=scope
            ).hits[:top]
        return FoundWithin(hits, asked, pending, self._left_out(asked, scope, folders))

    def _left_out(self, asked: ParsedQuery, scope: Scope, folders: Sequence[str]) -> list[FileHit]:
        """The files inside ``folders`` but outside ``scope`` that hold the query word for word."""
        if asked.file_filter() == FileFilter() or not is_phrase(asked.text):
            return []
        every = scope_of(self._db(), FileFilter(within=tuple(folders)))
        assert every is not None
        rest = Scope(every.files - scope.files, every.contents - scope.contents)
        if not rest.files:
            return []
        with_every_word = LexicalSearch(self._db()).search(
            asked.text, PHRASE_CANDIDATES, scope=rest, every_word=True
        )
        return [hit for hit in with_every_word if holds_phrase(hit.text, asked.text)][:EXTRA_SHOWN]

    def count_within(self, folders: Sequence[str]) -> tuple[int, str | None]:
        """How many files are indexed inside ``folders``, and when the last of them was."""
        scope = scope_of(self._db(), FileFilter(within=tuple(folders)))
        assert scope is not None
        return len(scope.files), catalog.last_indexed(self._db(), scope.files)

    def passages_around(self, chunk_id: int, each_way: int) -> list[catalog.ChunkRow]:
        """The passage and those next to it in the file, in reading order; empty if it isn't in the
        index. The caller checks who may read it."""
        ids = catalog.neighbours(self._db(), chunk_id, each_way)
        rows = catalog.searchable_chunk_rows(self._db(), ids)
        return [rows[i] for i in ids if i in rows]

    def place_in(self, path: str, kind: str, start: int, end: int) -> str:
        """Where a passage of the file at ``path`` is, for people."""
        return self._place(catalog.file_ids(self._db(), [path]).get(path, 0), kind, start, end)

    def modified(self, path: str) -> int:
        """When the file last changed (nanoseconds since 1970), as the index has it."""
        facts = catalog.sizes_and_dates(self._db(), [path]).get(path)
        return 0 if facts is None else facts.modified_ns

    def reachable(self, root: Path) -> bool:
        """Whether an indexed folder can be reached right now."""
        return self._reach.reachable(root)

    def asks_for_photos(self, query: str, ignore: Sequence[FilterKind] = ()) -> bool:
        """Whether the query itself asks for photos only ("photo dog", "תמונות יוון")."""
        parsed = self._understand(query, (), ignore)
        return parsed is not None and parsed.category == "image"

    def _understand(
        self, query: str, types: Sequence[str], ignore: Sequence[FilterKind]
    ) -> ParsedQuery | None:
        """The query's filters; None when it has none (or ``search.understand`` is off). The type
        menu wins: with ``types``, a type word in the query is searched for like any other."""
        if not self._settings.search.understand:
            return None
        parsed = parse(query, date.today(), ignore={*ignore, "type"} if types else ignore)
        return None if parsed.file_filter().is_empty else parsed

    def _with_menus(
        self, request: schemas.SearchRequest, read: ParsedQuery | None
    ) -> ParsedQuery | None:
        """The filters read in the query (``read``) with those of the page's folder and date menus;
        None when there are none at all."""
        folder = self._folder(request.folder)
        dated = _has_dates(request)
        if folder is None and not dated:
            return read
        parsed = replace(read or ParsedQuery(text=request.query.strip()), folder=folder)
        if dated:
            parsed = replace(parsed, date_from=request.date_from, date_to=request.date_to)
        return parsed

    def _folder(self, folder: str | None) -> str | None:
        """``folder`` as the index writes it; an error unless it is inside an indexed folder."""
        if not folder:
            return None
        path = Path(folder)
        if not path.is_absolute() or not inside_roots(path, self._settings.index.roots):
            raise ServiceError("This folder isn't one of the indexed folders, or inside one.")
        return str(path)

    def folders(self) -> list[FolderChoice]:
        """The folders to choose from in the folder menu: each indexed folder and the folders right
        inside it that hold files."""
        roots = outermost_roots(self._settings.index.roots)
        try:
            conn = self._db()
        except ServiceError:  # nothing is indexed yet
            return []
        return [
            FolderChoice(root, tuple(catalog.folders_inside(conn, str(root), FOLDERS_LISTED)))
            for root in roots
        ]

    def _sorted(
        self,
        found: Ranked,
        query: str,
        request: schemas.SearchRequest,
        *,
        scope: Scope | None = None,
        first: Sequence[str] = (),
    ) -> list[FileHit]:
        """The hits of ``found`` in the order asked for (:mod:`deepsearch.search.sorting`)."""
        if request.sort == "best":
            return found.hits
        conn, embedder = self._db(), self._embedder
        sure = None if embedder is None else trust.sure_for(embedder.spec.name, embedder.dims)
        hits = good_matches(conn, found, query, sure, scope)
        # Files with every word in their name, also where the search itself doesn't look at names.
        listed = {path for hit in hits for path in hit.paths}
        hits += [
            replace(hit, matched_by=(NAME,))
            for hit in NameSearch(conn).search(query, SORT_POOL, scope=scope)
            if hit.score >= trust.ALL_WORDS and listed.isdisjoint(hit.paths)
        ]
        return in_order(conn, hits or found.hits[: request.top], request.sort, first=first)

    def _answer_filtered(
        self,
        request: schemas.SearchRequest,
        parsed: ParsedQuery,
        read: ParsedQuery | None,
        searcher: Searcher,
        pending: bool,
        started: float,
    ) -> schemas.SearchResponse:
        """The answer to a query with filters (:mod:`deepsearch.search.filtered`): ``parsed`` has
        all of them, ``read`` those that come from the query's own words."""
        photos_wanted = _wants_photos(request.types or parsed.ext)
        embedder = self._embedder
        answer = search_filtered(
            self._db(),
            searcher,
            parsed,
            request.top if request.sort == "best" else max(request.top, SORT_POOL),
            ext=sorted(_wanted(request.types)),
            sure=None if embedder is None else trust.sure_for(embedder.spec.name, embedder.dims),
            photos_wanted=photos_wanted,
            order=request.sort,
        )
        rule = factory.no_answer_rule(self._settings, embedder)
        every = answer.everything  # judged on all the files, like a search without filters
        no_answer = (
            rule is not None
            and every is not None
            and rule.hides(trust.signals(every.lists, every.coverage))
        )
        hits = answer.found.hits
        if parsed.text:  # without words, the files are already listed in that order
            ext = tuple(sorted(_wanted(request.types))) or (*parsed.ext, *parsed.related_ext())
            scope = scope_of(self._db(), replace(parsed.file_filter(), ext=ext))
            hits = self._sorted(answer.found, parsed.text, request, scope=scope, first=parsed.ext)
        results = self._shown(hits, parsed.text, request.top, ())
        photos_shown = photos_wanted or any(PHOTO in r.matched_by for r in results)
        # Filters chosen in a menu are meant; only those read in the query may be a misreading.
        chosen = parsed.folder is not None or _has_dates(request)
        left_out = [] if no_answer or chosen else answer.outside
        outside = self._shown(left_out, parsed.text, request.top, ())
        return schemas.SearchResponse(
            results=results,
            took_ms=round((time.perf_counter() - started) * 1000, 2),
            no_answer=no_answer,
            meaning_pending=pending,
            photos_searched_as=answer.found.photo_query if photos_shown else None,
            understood=None if read is None else _understood(read),
            removed=self._removed(request),
            outside=outside,
        )

    def _removed(self, request: schemas.SearchRequest) -> list[schemas.RemovedFilter]:
        """The filters the user removed from this query, with their labels."""
        full = self._understand(request.query, request.types, ()) if request.ignore else None
        if full is None:
            return []
        labels: dict[FilterKind, str] = {
            "type": type_label(full.ext),
            "date": date_label(full.date_from, full.date_to),
        }
        return [
            schemas.RemovedFilter(kind=kind, label=label)
            for kind, label in labels.items()
            if kind in request.ignore and label
        ]

    def names(
        self,
        query: str,
        *,
        top: int,
        types: Sequence[str] = (),
        ignore: Sequence[FilterKind] = (),
        folder: str | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
    ) -> list[schemas.Result]:
        """The files whose *name* matches ``query``: no model, so it answers at once. The search
        page shows these first, while the full search is still running. The query's filters
        apply here too; a query that is only filters has no name to look for."""
        asked = schemas.SearchRequest(
            query=query, ignore=list(ignore), folder=folder, date_from=date_from, date_to=date_to
        )
        parsed = self._with_menus(asked, self._understand(query, types, _ignored(asked)))
        if parsed is not None:
            ext = tuple(sorted(_wanted(types))) or parsed.ext
            wanted = replace(parsed.file_filter(), ext=ext)
            if not parsed.text:
                return []
            scope = scope_of(self._db(), wanted)
            hits = NameSearch(self._db()).search(parsed.text, top, scope=scope)
            return self._shown(hits, parsed.text, top, ())
        return self._filtered(NameSearch(self._db()), query, top, types)

    def _filtered(
        self, searcher: Searcher, query: str, top: int, types: Sequence[str]
    ) -> list[schemas.Result]:
        """The ``top`` results of ``searcher``, only files with an extension in ``types`` (all
        when empty)."""
        return self._shown(searcher.search(query, _depth(top, types)), query, top, types)

    def _shown(
        self, hits: Sequence[FileHit], query: str, top: int, types: Sequence[str]
    ) -> list[schemas.Result]:
        """The first ``top`` of ``hits`` with an extension in ``types`` (all when empty)."""
        wanted = _wanted(types)
        if wanted:
            hits = [hit for hit in hits if Path(hit.path).suffix.lower().lstrip(".") in wanted]
        hits = hits[:top]
        ids = catalog.file_ids(self._db(), [hit.path for hit in hits])
        facts = catalog.sizes_and_dates(self._db(), [hit.path for hit in hits])
        # Photos found by name too (their hit has no chunk), not only by what they show.
        pictured = thumbnails.files_with(
            self._db(), [ids[h.path] for h in hits if _is_photo(h.path) and h.path in ids]
        )
        # A file the worker removed between the search and this lookup (renamed or deleted a
        # moment ago) is left out: it isn't there any more.
        return [
            self._result(
                hit,
                ids[hit.path],
                query,
                facts[hit.path],
                thumbnail=ids[hit.path] in pictured,
            )
            for hit in hits
            if hit.path in ids and hit.path in facts
        ]

    def _searcher(self, mode: str) -> Searcher:
        """The open search for ``mode``, opened again if the vector index changed on disk."""
        stamp = self._vectors_stamp()
        cached = self._searchers.get(mode)
        if cached is not None and cached[1] == stamp:
            return cached[0]
        settings = self._settings.model_copy(
            update={"search": self._settings.search.model_copy(update={"mode": mode})}
        )
        if factory.needs_model(settings.search) and self._embedder is None:
            raise ServiceError(f"{mode} search needs the model, and this service runs without it.")
        # Not strict: an index of another model leaves meaning search out until the worker has
        # saved the new model's vectors, instead of failing every search.
        searcher = factory.open_search(
            self._db(),
            settings,
            self._embedder,
            strict=False,
            image_model=self._image_model,
            translate=self._translate,
        )
        self._searchers[mode] = (searcher, stamp)
        return searcher

    def _vectors_stamp(self) -> float:
        path = self._settings.storage.vectors_path
        return path.stat().st_mtime if path.exists() else 0.0

    def _result(
        self,
        hit: FileHit,
        file_id: int,
        query: str,
        facts: catalog.SizeAndDate,
        *,
        thumbnail: bool = False,
    ) -> schemas.Result:
        path = Path(hit.path)
        if hit.has_text:
            found = make_snippet(hit.text, query)
            snippet = found.text
            marks = [schemas.Mark(start=a, end=b) for a, b in found.marks]
        else:
            snippet, marks = "", []
        return schemas.Result(
            file_id=file_id,
            path=hit.path,
            name=path.name,
            folder=str(path.parent),
            extension=path.suffix.lower().lstrip("."),
            place=self._place(file_id, hit.locator_kind, hit.locator_start, hit.locator_end),
            chunk_id=hit.chunk_id if hit.has_text else None,
            snippet=snippet,
            marks=marks,
            matched_by=_reasons(hit),
            also_at=list(hit.also_at),
            score=round(hit.score, 4),
            offline=self._offline(path),
            thumbnail=thumbnail,
            size=facts.size,
            modified_ns=facts.modified_ns,
        )

    def _place(self, file_id: int, kind: str, start: int, end: int) -> str:
        """Where the passage is; a page read from a scan says so, as its text may have mistakes."""
        where = place(kind, start, end)
        sure = self._settings.ocr.min_confidence
        scanned = kind == "page" and scans.is_scanned(self._db(), file_id, start, end, sure)
        return f"{where} (scan)" if scanned else where

    def offline_roots(self) -> list[Path]:
        """The indexed folders that can't be reached right now (an unplugged drive)."""
        return [root for root in self._settings.index.roots if not self._reach.reachable(root)]

    def _offline(self, path: Path) -> bool:
        root = root_of(path, self._settings.index.roots)
        return root is not None and not self._reach.reachable(root)

    # --- files ----------------------------------------------------------------------------------

    def thumbnail(self, file_id: int) -> bytes | None:
        """The thumbnail of the photo in file ``file_id`` (WebP); None when it has none."""
        return thumbnails.of_file(self._db(), file_id)

    def file_info(self, file_id: int) -> schemas.FileInfo:
        record = self._record(file_id)
        path = Path(record.path)
        return schemas.FileInfo(
            file_id=record.id,
            path=record.path,
            name=path.name,
            extension=path.suffix.lower().lstrip("."),
            size=record.size,
            modified_ns=record.mtime_ns,
            status=record.status.value,
            thumbnail=bool(thumbnails.files_with(self._db(), [record.id])),
        )

    def preview(self, file_id: int, chunk_id: int, query: str) -> schemas.Preview:
        """A whole passage of the file, from the stored text, with ``query``'s words marked. The
        file itself is never opened, so an online-only OneDrive file is never downloaded."""
        record = self._record(file_id)
        row = catalog.searchable_chunk_rows(self._db(), [chunk_id]).get(chunk_id)
        if row is None or record.path not in row.paths:
            raise LookupError(f"No passage {chunk_id} in file {file_id}.")
        marked = mark_words(row.text, query)
        return schemas.Preview(
            file_id=file_id,
            chunk_id=chunk_id,
            place=self._place(file_id, row.locator_kind, row.locator_start, row.locator_end),
            text=marked.text,
            marks=[schemas.Mark(start=a, end=b) for a, b in marked.marks],
        )

    def page_to_draw(self, file_id: int, chunk_id: int, query: str) -> PageToDraw | None:
        """The PDF page a passage is on, for the preview; None when the preview should show only the
        text: another kind of file, one that isn't there, that changed since it was indexed (the
        page may be another one now), or whose content is only in the cloud: reading it would
        download it. Only the file's facts are looked at here, not its content."""
        record = self._record(file_id)
        if Path(record.path).suffix.lower() != ".pdf":
            return None
        row = catalog.searchable_chunk_rows(self._db(), [chunk_id]).get(chunk_id)
        if row is None or record.path not in row.paths or row.locator_kind != "page":
            return None
        try:
            path = self._openable(file_id)
            facts = Path(fs_path(path)).stat()
        except ServiceError, OSError:
            return None
        if is_cloud_only(file_attributes(facts)):
            return None
        if (facts.st_size, facts.st_mtime_ns) != (record.size, record.mtime_ns):
            return None
        marked = mark_words(row.text, query)
        words = tuple(dict.fromkeys(row.text[start:end] for start, end in marked.marks))
        return PageToDraw(path, row.locator_start, words)

    def open_file(self, file_id: int) -> bool:
        """Open the file with its default app, only if it is inside an indexed folder and still
        there. A program or script isn't started (``api/programs.py``): it is shown in its folder,
        and the answer is ``False``."""
        path = self._openable(file_id)
        if programs.runs(path) or programs.runs(path.resolve()):  # also behind a link
            self._revealer(path)
            return False
        self._opener(path)
        return True

    def show_in_folder(self, file_id: int) -> None:
        """Show the file in its folder (the file manager, file selected), with the same checks
        as :meth:`open_file`."""
        self._revealer(self._openable(file_id))

    def _openable(self, file_id: int) -> Path:
        path = Path(self._record(file_id).path)
        if not inside_roots(path, self._settings.index.roots):
            raise ServiceError("This file isn't inside an indexed folder (index.roots).")
        if self._offline(path):
            raise ServiceError(
                "This file's drive or network folder isn't connected. Connect it and try again."
            )
        if not path.is_file():
            raise ServiceError("This file isn't there anymore: it was moved or deleted.")
        return path

    def _record(self, file_id: int) -> catalog.FileRecord:
        record = catalog.file_record(self._db(), file_id)
        if record is None:
            raise LookupError(f"No file with id {file_id}.")
        return record

    # --- status ---------------------------------------------------------------------------------

    def status(self) -> schemas.Status:
        if self._conn is None and not self._settings.storage.db_path.exists():
            return schemas.Status(
                version=__version__,
                files={},
                chunks=0,
                last_indexed_at=None,
                model=None,
                search_mode=self._settings.search.mode,
                db_path=str(self._settings.storage.db_path.resolve()),
            )
        conn = self._db()
        summary = catalog.summary(conn, failed_limit=0)
        model = catalog.index_model(conn)
        return schemas.Status(
            version=__version__,
            files={status.value: count for status, count in summary.files.items()},
            chunks=summary.chunks,
            last_indexed_at=summary.last_indexed_at,
            model=model.name if model is not None else None,
            search_mode=self._settings.search.mode,
            db_path=str(self._settings.storage.db_path.resolve()),
            rebuild=self.rebuild(),
        )

    def rebuild(self) -> schemas.Rebuild | None:
        """How far embedding every file again has come, while it goes on (:func:`rebuild_of`);
        ``None`` otherwise, or with no index."""
        if self._conn is None and not self._settings.storage.db_path.exists():
            return None
        self._take_arriving()
        return rebuild_of(self._db(), self._settings, self._embedder)

    def needs_rebuild(self) -> bool:
        """Whether every file must be embedded again (or such a run was cut short). For another
        thread than the service's: it opens a connection of its own."""
        path = self._settings.storage.db_path
        if not path.exists():
            return False
        conn = connect(path, hebrew_prefixes=self._settings.search.hebrew_prefixes)
        try:
            return rebuild_of(conn, self._settings, self._embedder) is not None
        finally:
            conn.close()

    def _db(self) -> sqlite3.Connection:
        """The database, opened on first use (in the thread that serves requests)."""
        if self._conn is None:
            path = self._settings.storage.db_path
            if not path.exists():
                raise ServiceError(NOTHING_INDEXED)
            self._conn = connect(path, hebrew_prefixes=self._settings.search.hebrew_prefixes)
        return self._conn


def _is_photo(path: str) -> bool:
    return Path(path).suffix.lower().lstrip(".") in IMAGE_EXTENSIONS


def _reasons(hit: FileHit) -> list[str]:
    """Why ``hit`` matched, as shown. A photo found by what it shows doesn't also say "meaning":
    the text behind that match is only "Photo" and its name, so "picture" is the real reason. A
    photo found only by the meaning of its name or folder keeps it."""
    reasons = list(hit.matched_by)
    if PHOTO in reasons and MEANING in reasons:
        reasons.remove(MEANING)
    return reasons


def _has_dates(request: schemas.SearchRequest) -> bool:
    return request.date_from is not None or request.date_to is not None


def _ignored(request: schemas.SearchRequest) -> list[FilterKind]:
    """The kinds of filter not to read in the query: a date chosen in the menu wins over one in the
    words, as the type menu does."""
    return [*request.ignore, "date"] if _has_dates(request) else list(request.ignore)


def _understood(read: ParsedQuery) -> schemas.Understood:
    return schemas.Understood(
        text=read.text,
        types=list(read.ext),
        related=list(read.related_ext()),
        date_from=read.date_from,
        date_to=read.date_to,
        type_label=type_label(read.ext),
        date_label=date_label(read.date_from, read.date_to),
    )


def _wants_photos(types: Sequence[str]) -> bool:
    """Whether the type filter asks for photos (the Images filter): then every photo found is
    shown, not only those close enough to join the results of all types."""
    return not _wanted(types).isdisjoint(IMAGE_EXTENSIONS)


def _wanted(types: Sequence[str]) -> set[str]:
    return {t.lower().lstrip(".") for t in types}


def _depth(top: int, types: Sequence[str]) -> int:
    """How many results to ask for: more when a type filter will drop some of them."""
    return max(top * TYPE_FILTER_DEPTH, 50) if _wanted(types) else top
