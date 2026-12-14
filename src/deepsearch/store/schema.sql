-- DeepSearch index database: schema version 1.
--
-- Applied by deepsearch.store.db.migrate(). Never edit a released version: add a new migration.
-- STRICT tables make SQLite enforce the column types (by default it stores anything anywhere).

-- Settings of the index itself, as key/value pairs: the schema version, and the embedding model's
-- name, revision and vector size (when they differ from the config, the index is rebuilt).
CREATE TABLE meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
) STRICT;

-- One row per file found by the scanner.
CREATE TABLE files (
    id           INTEGER PRIMARY KEY,
    path         TEXT    NOT NULL UNIQUE,  -- absolute path
    ext          TEXT    NOT NULL,         -- lower case, without the dot: "pdf"
    category     TEXT    NOT NULL,         -- "document" (Phase 10 adds "image")
    size         INTEGER NOT NULL,         -- bytes
    mtime_ns     INTEGER NOT NULL,         -- last modified, in nanoseconds (exact, unlike seconds)
    content_hash TEXT,                     -- sha256, computed only when size or mtime changed
    lang         TEXT,                     -- the file's main language, once known
    -- pending: chunks stored, vectors not yet in a saved vector index file (redone after a crash)
    -- indexed: searchable · empty: no text found (e.g. a scanned PDF) · failed: see `error`
    status       TEXT    NOT NULL CHECK (status IN ('pending', 'indexed', 'empty', 'failed')),
    error        TEXT,
    indexed_at   TEXT,                     -- ISO 8601, UTC
    embed_model  TEXT                      -- the model that made this file's vectors
) STRICT;

CREATE INDEX files_by_status ON files (status);

-- One row per chunk (a piece of text of ~400 tokens). Its id is its key in the vector index.
CREATE TABLE chunks (
    -- AUTOINCREMENT: an id is never reused, even after deletes, so a stale vector in the index
    -- can never point at a different chunk.
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    file_id       INTEGER NOT NULL REFERENCES files (id) ON DELETE CASCADE,
    ordinal       INTEGER NOT NULL,        -- position in the file: 0, 1, 2, ...
    locator_kind  TEXT    NOT NULL,        -- what the locator counts: "page", "paragraph", "line"
    locator_start INTEGER NOT NULL,        -- first page/paragraph/line of the chunk
    locator_end   INTEGER NOT NULL,        -- last one (a chunk can span two pages)
    text          TEXT    NOT NULL,
    lang          TEXT    NOT NULL,        -- detected language: he, en or mixed (text/lang.py, Phase 5)
    UNIQUE (file_id, ordinal)              -- also serves as the index for "chunks of this file"
) STRICT;
