# ADR-016 — Copies of a file share one set of chunks and vectors

- **Status:** accepted
- **Date:** 2026-12-11 (decided 2026-12-09, plan approved 2026-12-11)
- **Phase:** 2

## Context
People keep copies: a download saved twice, a course folder copied to a backup, the same PDF in
three project folders. Until now every copy was read, cut into chunks and embedded again, and each
one was a separate search result, so one document could fill several of the top 10.

The count-only scan of two of the owner's folders (2026-12-11, ROADMAP task 14) measured it: 546
duplicate files held **45,516 of 80,824 chunks** (56%). With the default model on the dev laptop's
CPU, a chunk takes about half a second to a second to embed, so copies alone would add hours to
the first indexing. The target is 1-3 hours.

The file's content hash (sha256 of its bytes) was already stored, to skip unchanged files.

## Options considered
1. **Keep every copy separate** (as before): simple, but embeds the same text again and repeats it
   in the results.
2. **Skip copies entirely:** index only the first path. Search would never show the other
   locations, and deleting the first copy would lose the content until the next run.
3. **Share** (chosen): one copy of the chunks and vectors per content; every file points to its
   content; a result lists every location.

## Decision
Chunks belong to a **content** (a row per distinct hash, in a new `contents` table), not to a file.
Each file points to its content (`files.content_id`). Indexing a file whose bytes match a stored
content links it to that content: nothing is read or embedded, and it takes the content's state
(`indexed`, `pending` or `empty`). Search returns one result per content: the first path, with the
others in `also_at`. A content and its chunks are removed when no file holds it any more.

The schema goes to version 2 (`store/migration_2.sql`). An existing index is upgraded in place,
without reading or embedding anything: of each group of copies, one file's chunks are kept (an
indexed one if there is one), with the same chunk ids, which are the keys of the saved vectors. The
other copies' vectors become leftovers, which search already skips and the next `deepsearch index`
removes (the repair step, ADR-003). The chunk id counter carries over, so an id is never reused.

## Evidence
- The scan above: 546 duplicate files, 45,516 of 80,824 chunks.
- The owner's private index (495 files, 4,933 chunks, no copies) was upgraded in place: same
  chunks, foreign keys checked, and the evaluation gave exactly the same numbers as before (nDCG@10
  0.888, Recall@10 0.884, MRR@10 0.956).
- Tests: the upgrade of a version 1 database with copies (`tests/unit/test_store_db.py`), copies in
  the catalog, the pipeline (embedded once, found later, original deleted, one copy changed, a
  crash before the save) and search (`tests/unit/test_catalog.py`, `test_pipeline.py`,
  `test_semantic_search.py`).

## Consequences
- **Only the first copy's name is in the vector.** A file's first chunk is embedded with its cleaned
  name and folder in front (Phase 1). A shared content keeps the name of the file it was embedded
  for; the copies' own names and folders don't count for meaning. Searching by a copy's folder name
  matches only through keyword search (Phase 3), which indexes every path.
- **Evaluation counts copies as separate files**, next to each other, as before: the runner and the
  pooling expand each result into its paths, so numbers stay comparable with earlier runs.
- A copy is searchable as soon as it is found, without waiting for the model.
- Copies are always in the same state; the catalog changes them together (`mark_indexed`,
  `mark_pending`, `write_file`).
- Phase 3's keyword index (FTS5) will index text per content and names per file, the same way.
- Files that differ by one byte (a re-saved PDF, a different line ending) are not copies. Finding
  near-duplicates is a separate question, not planned.
