-- Schema version 4: the keyword index (Phase 3). One row per chunk, keyed by the chunk's id, holding
-- the chunk's words after normalization (`deepsearch.text.normalize`), separated by spaces.
--
-- Contentless (content = ''): the table keeps only its search index, never a copy of the text. The
-- stored chunk text differs anyway (it isn't normalized), and may later be compressed or not stored
-- at all (Phase 3, chunk text storage). contentless_delete = 1 lets rows be deleted by rowid
-- (SQLite 3.43 or newer). The words are filled in by Python (`deepsearch.store.keywords`), because
-- normalization isn't SQL.
--
-- Applied by deepsearch.store.db.migrate(), in one transaction. Never edit it once released.

CREATE VIRTUAL TABLE chunks_fts USING fts5(
    terms,
    content = '',
    contentless_delete = 1,
    tokenize = 'unicode61 remove_diacritics 2'
);
