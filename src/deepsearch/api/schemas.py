"""What the local service's endpoints take and return. FastAPI checks every request against these
models and builds the OpenAPI description (``/docs``) from them."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

MAX_QUERY_CHARS = 500
MAX_TOP = 50


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SearchRequest(_Model):
    query: str = Field(min_length=1, max_length=MAX_QUERY_CHARS)
    top: int = Field(default=10, ge=1, le=MAX_TOP)
    mode: Literal["semantic", "lexical", "hybrid"] | None = None
    """Default: ``search.mode`` in config.yaml."""
    types: list[str] = Field(default_factory=list[str], max_length=20)
    """Only files with these extensions, e.g. ``["pdf", "docx"]``; empty means all."""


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


class SearchResponse(_Model):
    results: list[Result]
    took_ms: float


class FileInfo(_Model):
    file_id: int
    path: str
    name: str
    extension: str
    size: int
    modified_ns: int
    status: str


class Preview(_Model):
    file_id: int
    chunk_id: int
    place: str
    text: str
    """The whole passage, from the stored text: the file itself is never opened."""
    marks: list[Mark]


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


class Health(_Model):
    status: Literal["ok"] = "ok"
