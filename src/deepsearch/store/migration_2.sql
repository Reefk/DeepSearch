-- Schema version 2: files with the same content share one copy of their chunks and vectors
-- (ADR-016). Upgrades a version 1 database in place: no file is read or embedded again.
--
-- Applied by deepsearch.store.db.migrate(), in one transaction. Never edit it once released.

-- One row per distinct content whose text was read: the sha256 of a file's bytes. It owns the
-- chunks; each file points to its content, so copies of a file share one set of chunks.
CREATE TABLE contents (
    -- AUTOINCREMENT: an id is never reused, like a chunk id.
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    hash TEXT    NOT NULL UNIQUE           -- sha256, as in files.content_hash
) STRICT;

INSERT INTO contents (hash)
    SELECT content_hash FROM files
    WHERE status != 'failed' AND content_hash IS NOT NULL
    GROUP BY content_hash
    ORDER BY MIN(id);

-- The content a file holds. NULL for a failed file: its text was never read.
ALTER TABLE files ADD COLUMN content_id INTEGER REFERENCES contents (id);

UPDATE files SET content_id = (SELECT id FROM contents WHERE hash = files.content_hash)
    WHERE status != 'failed' AND content_hash IS NOT NULL;

CREATE INDEX files_by_content ON files (content_id);

-- Each group of copies keeps the chunks of one file: an indexed one if there is one (its vectors
-- are saved), else the first. The other copies' chunks are dropped; their vectors become
-- leftovers, which the next `deepsearch index` removes (and search already skips).
CREATE TEMP TABLE kept AS
    SELECT content_id,
           (SELECT copy.id FROM files AS copy
            WHERE copy.content_id = groups.content_id
            ORDER BY copy.status = 'indexed' DESC, copy.id
            LIMIT 1) AS file_id
    FROM (SELECT DISTINCT content_id FROM files WHERE content_id IS NOT NULL) AS groups;

CREATE TABLE chunks_v2 (
    -- AUTOINCREMENT: an id is never reused, even after deletes, so a stale vector in the index
    -- can never point at a different chunk.
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    content_id    INTEGER NOT NULL REFERENCES contents (id) ON DELETE CASCADE,
    ordinal       INTEGER NOT NULL,        -- position in the content: 0, 1, 2, ...
    locator_kind  TEXT    NOT NULL,        -- what the locator counts: "page", "paragraph", "line"
    locator_start INTEGER NOT NULL,        -- first page/paragraph/line of the chunk
    locator_end   INTEGER NOT NULL,        -- last one (a chunk can span two pages)
    text          TEXT    NOT NULL,
    lang          TEXT    NOT NULL,        -- detected language: always "en" until Phase 5
    UNIQUE (content_id, ordinal)           -- also serves as the index for "chunks of this content"
) STRICT;

-- Chunk ids stay the same: they are the keys of the saved vectors.
INSERT INTO chunks_v2 (id, content_id, ordinal, locator_kind, locator_start, locator_end, text, lang)
    SELECT chunks.id, kept.content_id, chunks.ordinal, chunks.locator_kind, chunks.locator_start,
           chunks.locator_end, chunks.text, chunks.lang
    FROM chunks JOIN kept ON kept.file_id = chunks.file_id;

-- Never reuse an id, even of a deleted chunk: the new table continues the old one's counter.
DELETE FROM sqlite_sequence WHERE name = 'chunks_v2';
INSERT INTO sqlite_sequence (name, seq)
    SELECT 'chunks_v2', seq FROM sqlite_sequence WHERE name = 'chunks';
DROP TABLE chunks;
ALTER TABLE chunks_v2 RENAME TO chunks;

-- Copies share one state: the kept file's (its chunks are the ones whose vectors count).
UPDATE files SET
    status = (SELECT source.status FROM kept JOIN files AS source ON source.id = kept.file_id
              WHERE kept.content_id = files.content_id),
    indexed_at = (SELECT source.indexed_at FROM kept JOIN files AS source ON source.id = kept.file_id
                  WHERE kept.content_id = files.content_id),
    embed_model = (SELECT source.embed_model FROM kept JOIN files AS source ON source.id = kept.file_id
                   WHERE kept.content_id = files.content_id)
    WHERE content_id IS NOT NULL;

DROP TABLE kept;
