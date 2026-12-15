-- Schema version 8: which file's name the first chunk's vector carries (ADR-023 step 6). The
-- first chunk is embedded with the file's name and folder as a title; when that file is renamed,
-- moved or deleted while another file still holds the content, only that chunk is embedded
-- again, with the remaining file's name. NULL: not known (not embedded yet).
--
-- Applied by deepsearch.store.db.migrate(), in one transaction. Never edit it once released.

ALTER TABLE contents ADD COLUMN title_path TEXT;

-- The existing index: the embedding pass embedded a content once, with the first of its files
-- (the smallest id), and marked every copy indexed.
UPDATE contents SET title_path = (
    SELECT path FROM files
    WHERE files.content_id = contents.id AND files.status = 'indexed'
    ORDER BY files.id
    LIMIT 1
);
