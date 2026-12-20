-- Schema version 11: photo thumbnails (Phase 10, ADR-008 amendment, owner 2026-12-20).
--
-- One small WebP picture per photo (256 px on its longest side, ~6 KB), made by the photo pass
-- (ingest/photos.py) from the same decode as the photo's vector, keyed by the photo's one chunk:
-- copies of a photo share it, and when the photo changes its chunk is replaced and the row goes
-- with it. `data` NULL: dropped to keep all thumbnails under images.thumbnails_mb (the oldest
-- photos first); it isn't made again until the photo changes, so a full cap doesn't make every
-- run redo the same photos.
--
-- Applied by deepsearch.store.db.migrate(), in one transaction. Never edit it once released.

CREATE TABLE thumbnails (
    chunk_id INTEGER PRIMARY KEY REFERENCES chunks (id) ON DELETE CASCADE,
    data     BLOB
) STRICT;
