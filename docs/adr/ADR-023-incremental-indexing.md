# ADR-023 — Incremental indexing: a job queue, two passes, a worker process

- **Status:** accepted
- **Date:** 2026-12-15
- **Phase:** 6
- **Decided by:** the owner (worker process and watchdog at the phase start; this design and the
  Python switch, 2026-12-15)

## Context
Until Phase 5, indexing is one long loop (`ingest/pipeline.py`): list the folders, then for each
file hash, read, chunk, embed, and every few minutes save the vector file and mark the files done.
The app runs that loop on a thread of the search service, with the service's model.

Phase 6 needs the index to follow the files by itself (a watcher, a check scan at start) and
search to work during indexing. The "before" bench (`scripts/bench_indexing.py`, `5c17ff2`) showed
what the loop costs:

- Search is blank during the first indexing: a file is searchable only after the vector file is
  saved (0% of searches had results on the test files, 18% on the owner's files).
- Search p95 is 2.5x slower while indexing (goal ≤ 2x): indexing and search share one process.
- The service holds 3.3 GB during indexing and doesn't give it back when indexing ends.

Already decided at the phase start: the worker is a **separate process** (Windows background mode
then covers ONNX Runtime's threads, and an indexing crash can't take search down), and the watcher
is **watchdog 7.x**.

## Options considered
**What a job is**
1. **"Look at this path"** (chosen): the job holds only the path. The worker compares the disk with
   the database and does what is needed (skip, update the time, link a copy, read, keep by name,
   remove). Running it twice is harmless, so two events on one path merge into one job.
2. **Explicit actions** (add, change, delete): the watcher must decide, and a lost or reordered
   event leaves a wrong action in the queue.

**The state "text stored, waiting for a vector"**
1. **Keep `pending` with a new meaning** (chosen): "keyword-searchable, waiting for a vector"
   (until now it meant "vectors in memory, not saved yet"). No table copy; old indexes work as
   they are; after a crash only the embedding is redone, not the reading.
2. **A new state** (`awaiting_vector`): a clearer name, but a table copy to change the `CHECK`.

**Where the embedding queue lives**
1. **The files table** (chosen): files with `status = 'pending'` are the queue. One source of
   truth, so the queue and the files can't disagree.
2. **Embed jobs in the `jobs` table:** their own priority, but two records of the same fact.

**Who runs the check scan**
1. **The worker, at its start** (chosen): the service stays light, and a slow scan can't slow
   down search. A change made while the app was closed is seen a few seconds after the start.
2. **The service:** the scan would compete with search in the same process.

**Two processes writing one database**
The service (adding jobs) and the worker (writing files) both write. SQLite's WAL mode handles it,
but Python 3.12.8 from python.org bundles SQLite 3.45.3, which has the 2026 WAL-reset bug (a rare
race between a checkpoint and another connection's write can drop pages; fixed in 3.51.3).
1. **Switch to uv's Python 3.12.16**, which bundles SQLite 3.54.1 (chosen). Same 3.12, so no code
   change; the venv is rebuilt once.
2. **Stay on 3.12.8** and let only the worker write: the service would hand jobs over another way
   (more code), and the bug stays for every other write.

## Decision
- **Two functions:** `index_file(path)` is the keyword pass: it brings one path up to date without
  a model; a read file's chunks are stored and its text goes into the keyword index with status
  `pending`, so keyword search finds it at once. `embed_pending()` is the embedding pass: it embeds
  the stored chunks of `pending` files in batches (it never reads a file again), saves, and marks
  them `indexed`.
- **Keyword search includes `pending` files.** Semantic search only ever sees saved vectors.
- **A `jobs` table** (schema version 7):
  `jobs(id, path UNIQUE, action, from_path, priority, size, attempts, not_before, last_error,
  revision, created_at)`. `action` is `check`, or `read` to read a file again that looks unchanged
  (a cap on stored text changed); the column leaves room for Phase 12's OCR queue. `revision`
  grows at each merged event, so a job queued again while it ran isn't removed when the run ends. `from_path` is the old path of a move the watcher saw. `priority`: 0 the watcher
  (just saved), 1 changed in the last 30 days, 2 the rest; then smallest first. A locked file is
  retried after 3 s, 30 s and 5 min (`attempts`, `not_before`); then it is `failed`.
- **The service** runs search and the watcher (3 s debounce, temp files ignored). A settled event
  adds a job and starts the worker if it isn't running.
- **The worker** (`python -m deepsearch.worker`, background priority): check scan at the start,
  then the keyword pass over the jobs, then the embedding pass, checking for new jobs between
  batches; it exits when there is nothing left, which frees its model.
- **`deepsearch index`** runs the same worker code in the foreground.
- **Progress** needs no messages between processes: `/api/status` counts jobs left and `pending`
  files.
- **Python 3.12.16 from uv** (`.python-version`); `deepsearch doctor` warns on an SQLite with the
  WAL-reset bug.

## Evidence
- Before numbers: Phase 6 note and `Metrics.md` (bench of 2026-12-15, `5c17ff2`).
- uv's Python 3.12.16 reports SQLite 3.54.1 (checked on the owner's PC, 2026-12-15); the compiled
  dependencies load and the full test suite passes on it.
- The after numbers (search during the first indexing, p95, memory) are measured again at the end
  of the phase with the same bench script.

## Consequences
- Keyword search works minutes into the first indexing, long before the embedding is done.
- A second copy of the model sits in memory while the worker runs; none when it is idle.
- A crash during embedding costs only the embedding of the unsaved files, not their reading.
- Other PCs with an older SQLite still work; `doctor` tells them how to get a fixed one.
- The vector file is still rewritten at every save. The delta file (later in Phase 6) fixes that.
