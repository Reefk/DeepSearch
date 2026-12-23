-- Schema version 12: the text read from scanned pages (Phase 12, ADR-012).
--
-- `scanned_pages` keeps what the page reader read, one row per page, so a stopped run goes on
-- where it was, and a file read again (new chunk sizes, say) doesn't need its slow pages read
-- again. `text` is zlib-compressed UTF-8; `confidence` is how sure the model was (0..1).
-- `scans` holds the contents whose pages were all looked at. Both go with their content.
--
-- Applied by deepsearch.store.db.migrate(), in one transaction. Never edit it once released.

CREATE TABLE scanned_pages (
    content_id INTEGER NOT NULL REFERENCES contents (id) ON DELETE CASCADE,
    page       INTEGER NOT NULL,         -- 1-based
    reader     TEXT    NOT NULL,         -- the model and its version
    text       BLOB    NOT NULL,
    confidence REAL    NOT NULL,
    PRIMARY KEY (content_id, page)
) STRICT;

CREATE TABLE scans (
    content_id INTEGER PRIMARY KEY REFERENCES contents (id) ON DELETE CASCADE,
    reader     TEXT NOT NULL
) STRICT;
