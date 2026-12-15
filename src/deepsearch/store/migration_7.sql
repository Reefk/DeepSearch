-- Schema version 7: the indexing queue (ADR-023). A job asks the worker to look at one path and
-- bring the index up to date with it; the worker decides what that means (read it, link a copy,
-- update its time, remove it). Embedding is not a job: the `pending` files are that queue.
--
-- Applied by deepsearch.store.db.migrate(), in one transaction. Never edit it once released.

CREATE TABLE jobs (
    id         INTEGER PRIMARY KEY,
    path       TEXT    NOT NULL UNIQUE,  -- one job per path: a second event merges into it
    -- check: compare the disk with the index · read: read the file again even if it looks
    -- unchanged (a cap on stored text or on chunks changed)
    action     TEXT    NOT NULL CHECK (action IN ('check', 'read')),
    from_path  TEXT,                     -- a move seen by the watcher: the old path
    priority   INTEGER NOT NULL,         -- 0 first: 0 the watcher, 1 changed lately, 2 the rest
    size       INTEGER NOT NULL,         -- bytes when queued: smaller files first
    attempts   INTEGER NOT NULL DEFAULT 0,  -- failed tries so far (a locked file)
    not_before REAL,                     -- Unix seconds: not before this (a retry's wait)
    last_error TEXT,
    revision   INTEGER NOT NULL DEFAULT 0,  -- +1 at each merged event: a job queued again while
                                            -- it ran isn't removed when that run ends
    created_at TEXT    NOT NULL          -- ISO 8601, UTC
) STRICT;

-- The worker's next job: highest priority, then smallest.
CREATE INDEX jobs_by_order ON jobs (priority, size, id);
