-- Schema version 10: photos the image model couldn't read (Phase 10, ADR-008).
--
-- A photo's vector from the image model lives in its own vector file (ingest/photos.py), keyed
-- by the id of the photo's one chunk. Which photos still need one is worked out from the
-- database and that file each run; a photo that can't be decoded (damaged, or too large for
-- images.decode_budget_mb) is recorded here so it isn't tried again every run. When the photo
-- changes, its chunk is replaced and the row goes with it.
--
-- Applied by deepsearch.store.db.migrate(), in one transaction. Never edit it once released.

CREATE TABLE image_failures (
    chunk_id INTEGER PRIMARY KEY REFERENCES chunks (id) ON DELETE CASCADE,
    error    TEXT    NOT NULL
) STRICT;
