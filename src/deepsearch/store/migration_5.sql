-- Schema version 5: files can be kept by name only (Phase 3). A file whose text can't be read
-- (unsupported type, too large, or online-only in OneDrive) is stored with status 'name_only' and
-- no content, so it can be found by its name. The name index itself (two FTS5 tables) is made by
-- deepsearch.store.name_index in the same step.
--
-- Applied by deepsearch.store.db.migrate(), in one transaction. Never edit it once released.
-- SQLite can't change a CHECK constraint in place, so the table is copied (nothing refers to it).

CREATE TABLE files_v5 (
    id           INTEGER PRIMARY KEY,
    path         TEXT    NOT NULL UNIQUE,
    ext          TEXT    NOT NULL,
    category     TEXT    NOT NULL,
    size         INTEGER NOT NULL,
    mtime_ns     INTEGER NOT NULL,
    content_hash TEXT,
    lang         TEXT,
    -- pending: chunks stored, vectors not yet in a saved vector index file (redone after a crash)
    -- indexed: searchable · empty: no text found (e.g. a scanned PDF) · failed: see `error`
    -- name_only: its text isn't read (unsupported type, too large, online-only): found by name
    status       TEXT    NOT NULL
                 CHECK (status IN ('pending', 'indexed', 'empty', 'failed', 'name_only')),
    error        TEXT,
    indexed_at   TEXT,
    embed_model  TEXT,
    content_id   INTEGER REFERENCES contents (id)
) STRICT;

INSERT INTO files_v5 (id, path, ext, category, size, mtime_ns, content_hash, lang, status, error,
                      indexed_at, embed_model, content_id)
    SELECT id, path, ext, category, size, mtime_ns, content_hash, lang, status, error,
           indexed_at, embed_model, content_id
    FROM files;

DROP TABLE files;
ALTER TABLE files_v5 RENAME TO files;

CREATE INDEX files_by_status ON files (status);
CREATE INDEX files_by_content ON files (content_id);
