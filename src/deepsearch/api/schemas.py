"""What the local service's endpoints take and return. FastAPI checks every request against these
models and builds the OpenAPI description (``/docs``) from them."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from deepsearch.search.sorting import SortOrder

MAX_QUERY_CHARS = 500
MAX_TOP = 96
MAX_PATH_CHARS = 1000


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SearchRequest(_Model):
    query: str = Field(min_length=1, max_length=MAX_QUERY_CHARS)
    top: int = Field(default=10, ge=1, le=MAX_TOP)
    mode: Literal["semantic", "lexical", "hybrid"] | None = None
    """Default: ``search.mode`` in config.yaml."""
    types: list[str] = Field(default_factory=list[str], max_length=20)
    """Only files with these extensions, e.g. ``["pdf", "docx"]``; empty means all."""
    ignore: list[Literal["date", "type"]] = Field(default_factory=list[Literal["date", "type"]])
    """Filters the user removed: their words are searched for instead."""
    folder: str | None = Field(default=None, max_length=MAX_PATH_CHARS)
    """Only files inside this folder, which must be an indexed folder or inside one."""
    date_from: date | None = None
    date_to: date | None = None
    """Only files last changed between these days, both included. They replace a date in the
    query, whose words are then searched for."""
    sort: SortOrder = "best"
    """The order of the results. Not ``best``: only good matches are listed
    (:mod:`deepsearch.search.sorting`)."""


class Understood(_Model):
    """The filters read in the query (Phase 11)."""

    text: str
    """The words searched for; empty when the query is only filters."""
    types: list[str]
    related: list[str]
    """Types close to those asked for: their files come after them."""
    date_from: date | None
    date_to: date | None
    type_label: str
    """For people: "PDF", "Image"; empty without a type filter."""
    date_label: str
    """For people: "November 2026"; empty without a date filter."""


class Mark(_Model):
    start: int
    end: int


class Result(_Model):
    file_id: int
    path: str
    name: str
    folder: str
    extension: str
    place: str
    """Where the best passage is: "page 3", "lines 10-24", or "name only"."""
    chunk_id: int | None
    """The best passage, for ``/preview``; ``None`` for a file found only by its name."""
    snippet: str
    marks: list[Mark]
    """Where the query's words are in ``snippet``."""
    matched_by: list[str]
    also_at: list[str]
    score: float
    offline: bool = False
    """Its folder can't be reached right now (an unplugged drive): kept in the index, not
    openable until it is back."""
    thumbnail: bool = False
    """A photo with a thumbnail to show (``GET /ui/thumb/<file id>``, Phase 10)."""
    size: int = 0
    modified_ns: int = 0


class RemovedFilter(_Model):
    """A filter the user removed, to offer it back."""

    kind: Literal["date", "type"]
    label: str


class SearchResponse(_Model):
    results: list[Result]
    took_ms: float
    no_answer: bool = False
    """Nothing in the files seems to answer the query (ADR-024): show "No results found". The
    results are still the closest matches, for a "show closest matches" link."""
    meaning_pending: bool = False
    """The model is still downloading (first run, ADR-025): these results come from words and
    file names only."""
    photos_searched_as: str | None = None
    """The English words photo search looked for, when the query was translated (a Hebrew
    search); only when a photo is among the results or the search is for photos."""
    understood: Understood | None = None
    """The filters read in the query, already applied to ``results``; None when there are none."""
    removed: list[RemovedFilter] = Field(default_factory=list[RemovedFilter])
    """The filters in ``ignore`` that the query would have had."""
    outside: list[Result] = Field(default_factory=list[Result])
    """A few good matches those filters leave out, so nothing is hidden silently."""


class AssistantSearch(_Model):
    """A search by an AI assistant (ADR-031), only in the folders shared with it."""

    query: str = Field(min_length=1, max_length=MAX_QUERY_CHARS)
    top: int = Field(default=5, ge=1, le=10)


class AssistantResult(_Model):
    path: str
    passage: int | None
    """The best passage, to read more around it; ``None`` when there is only a name to give."""
    place: str
    text: str
    modified: int
    """Nanoseconds since 1970."""


class AssistantFound(_Model):
    results: list[AssistantResult]
    filters: list[str]
    """What the query was understood to ask for besides words: "PDF", "November 2026"."""
    meaning_pending: bool
    outside: list[AssistantResult] = Field(default_factory=list[AssistantResult])
    """Files with the query word for word that ``filters`` leave out, in the shared folders too."""


class AssistantRead(_Model):
    passage: int = Field(ge=1, le=2**63 - 1)


class AssistantText(_Model):
    path: str
    place: str
    text: str
    earlier: int | None
    later: int | None
    """The passages just before and after this text; ``None`` at the file's start and end."""


class AssistantStatus(_Model):
    folders: list[str]
    files: int
    last_indexed_at: str | None
    indexing: bool = False


class FileInfo(_Model):
    file_id: int
    path: str
    name: str
    extension: str
    size: int
    modified_ns: int
    status: str
    thumbnail: bool = False
    """A photo with a thumbnail to show (``GET /ui/thumb/<file id>``, Phase 10)."""


class Preview(_Model):
    file_id: int
    chunk_id: int
    place: str
    text: str
    """The whole passage, from the stored text: the file itself is never opened."""
    marks: list[Mark]


class Indexing(_Model):
    """The background indexing run (Settings page, ``POST /api/index``)."""

    state: Literal[
        "idle",
        "running",
        "background",
        "stopping",
        "done",
        "stopped",
        "failed",
        "model",
        "model_failed",
    ]
    """``background``: a run of another process (a worker left to finish, or ``deepsearch
    index``); only ``left`` is known of it. ``model``: a first run's model download (or load);
    ``model_failed``: it failed, ``message`` says why (ADR-025)."""
    checked: int
    """Files looked at so far."""
    read: int
    """New or changed files read so far: keyword search finds them already."""
    embedded: int
    """Files embedded so far: meaning search finds them too."""
    failed: int
    left: int | None
    """A run of another process: files still to do, if known."""
    message: str
    """After a run: what it did, or why it failed."""
    model_done: int = 0
    """State ``model``: bytes of the model downloaded so far."""
    model_total: int = 0
    """State ``model``: bytes to download in all (0: not known yet, or loading)."""
    paused: bool = False
    """State ``running``: paused while the computer runs on battery (``index.pause_on_battery``);
    it goes on when plugged in."""


class Rebuild(_Model):
    """Every file is embedded again because the model (``model``) or the chunk sizes
    (``chunks``) changed. Meaning search covers ``covered`` of ``total`` files so far; keyword and
    name search cover them all (ADR-023 step 9)."""

    reason: Literal["model", "chunks"]
    covered: int
    total: int


class Status(_Model):
    version: str
    files: dict[str, int]
    """Files by status: indexed, pending, empty, failed, name_only."""
    chunks: int
    last_indexed_at: str | None
    model: str | None
    search_mode: str
    db_path: str
    """The index this service searches, so a client can check it's the one it means."""
    indexing: Indexing | None = None
    """The background run, when the service can index (``deepsearch app`` and ``serve``)."""
    rebuild: Rebuild | None = None
    """Set while every file is embedded again after a model or chunk size change."""


class Folders(_Model):
    roots: list[str]
    """The folders searched (``index.roots``)."""
    exclude_folders: list[str]
    """Folders inside them that are skipped (``index.exclude_folders``)."""


class FolderRequest(_Model):
    path: str = Field(min_length=1, max_length=MAX_PATH_CHARS)
    """A folder's full path."""


class Message(_Model):
    message: str
    """What was done, in plain words."""


class Health(_Model):
    status: Literal["ok"] = "ok"
