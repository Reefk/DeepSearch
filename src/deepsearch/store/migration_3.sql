-- Schema version 3: a chunk can be kept without a vector (ADR-004 amendment). Only a file's first
-- `chunking.max_chunks_per_file` chunks are embedded; the rest of a long file is stored for keyword
-- search (Phase 3), with vector = 0.
--
-- Applied by deepsearch.store.db.migrate(), in one transaction. Never edit it once released.

-- 1: the chunk has a vector in the vector index (every chunk until now); 0: kept for keyword
-- search only.
ALTER TABLE chunks ADD COLUMN vector INTEGER NOT NULL DEFAULT 1 CHECK (vector IN (0, 1));
