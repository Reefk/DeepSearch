# ADR-003 — Vector index: a usearch HNSW graph, the only copy of the vectors

- **Status:** accepted (owner: HNSW from the start, 2026-12-05; D1 "vectors only in the HNSW file",
  2026-12-06, re-confirmed the same day: "keep it small"); amended 2026-12-07 (owner): when the
  index is saved, and a delta file for Phase 6; note 2026-12-07: vectors are added on one
  thread because of a usearch bug; amendment **proposed** 2026-12-07 (owner, from the Kensaku
  review): exact search below a size threshold, decided by Phase 2's measurements (all at the end);
  note 2026-12-09 (owner): Smart App Control blocked usearch, exact search is the fallback;
  **amendment accepted 2026-12-09 (owner): exact search is the default at every size, HNSW is an
  option (`kind: hnsw`)** — see the last section
- **Date:** 2026-12-06
- **Phase:** 1
- **Phase numbers updated 2026-12-14 (roadmap reorder).**

## Context
Semantic search needs the chunks whose vectors are closest to the query's vector. A whole disk holds
hundreds of thousands of chunks (~716,000 per GB of text, ADR-011). Constraints: local only, Windows
and Ubuntu, Windows Smart App Control on the dev machine, a permissive license, real deletes (files
change and disappear), little disk space (owner's wish), and paths with Hebrew letters.

Two questions: which index, and how it stays consistent with SQLite, which knows the files and
chunks.

## Options considered
The index:
1. **Exact search** (compare the query with every vector) — simple and exact / the time grows with
   the disk, and the owner chose an approximate index from the start.
2. **hnswlib** — Apache-2.0 / deletions are only marked, never removed; no float16 storage.
3. **FAISS** — MIT / can't delete from its HNSW index; a large dependency.
4. **usearch** — Apache-2.0 / real deletes with reuse of the freed space, float16 storage, a small
   compiled wheel (plus numkong, Apache-2.0) that loads under Smart App Control.

Consistency with SQLite:
- **A. A second copy of every vector in SQLite** (first proposal) — a lost index file is rebuilt in
  minutes / ~550 MB more per GB of text.
- **B. The vectors only in the HNSW file** (D1) — small / a lost or damaged file means embedding
  everything again.

## Decision
usearch's HNSW graph, inner product on vectors of length 1 (= cosine similarity), float16, keyed by
chunk id; the vectors live **only** in its file (option B). Settings in `config.yaml`
(`vector_index:`): connectivity **16**, expansion_add **128**, expansion_search **512**.
Implementation: `src/deepsearch/store/vectors.py` (`VectorIndex` interface, choosing the kind),
`src/deepsearch/store/hnsw.py` (`HnswIndex`); since 2026-12-09 also `store/exact.py` (see the note
at the end).

How the two stores stay consistent (the pipeline does this in task 8):
1. A file's chunks are written to SQLite with status `pending`, in one transaction.
2. Its vectors are added to the index in memory; its old chunks' vectors are removed.
3. The index is saved **atomically**: a temporary file, synced to disk, then renamed over the old
   one (on Linux the folder is synced too, so the rename survives a power cut).
4. Only then are the files whose vectors are in the saved file marked `indexed`.

After a crash, the last saved file is loaded and the `pending` files are embedded again (`add`
replaces a vector that is already there). Every run starts by comparing the two stores
(`ingest/pipeline.py`, task 8):
- Chunk ids that SQLite no longer knows are removed from the index. Ids are never reused
  (AUTOINCREMENT), so a stale vector can't point at another chunk.
- `indexed` files whose chunks have no vector go back to `pending`. This covers a missing or damaged
  file, where every file is redone (the one expensive case), and an older copy of the file put
  back, where only the files it lacks are redone.

Removing vectors leaves unused slots: later adds reuse them, and `rebuilt()` reads the vectors back
and builds a compact graph, without the embedding model.

Details that matter:
- usearch's own file functions can't open a path with non-English letters on Windows (tested: a
  Hebrew folder name and "café" both fail). So the index is turned into bytes in memory and Python
  writes and reads the file.
- The search setting isn't stored in the file, so loading applies the configured one.
- Loading checks the metric, the precision and the vector size: a model with another size makes
  the old vectors useless.

## Evidence
Dev machine, 2026-12-06, usearch 2.26.6, 384 dimensions. Recall@10 = the share of the exact top 10
that the index returns, by number of candidates looked at per search (expansion_search):

| Vectors | 64 (library default) | 128 | 256 | 512 |
|---|---|---|---|---|
| Uniformly random, 20,000 | 0.26 | 0.41 | 0.62 | — |
| multilingual-e5-small, test corpus (5,106 sentence windows) | 0.979 | 0.993 | 0.995 | — |
| Text-like (32 hidden directions + noise), 10,000 | 0.965 | 0.992 | 0.995 | — |
| Text-like, 50,000 | 0.902 | 0.975 | 0.995 | 0.997 |
| Text-like, 150,000 | 0.841 | 0.951 | 0.988 | 1.000 |

- **Uniformly random vectors are the wrong test.** In 384 dimensions they are all about equally far
  apart, so the true top 10 differ from the rest by noise. Text vectors have a few dozen main
  directions. The unit test uses text-like vectors, which behave like the real e5 vectors at the
  library default, and it checks both that 512 reaches 0.99 and that 64 would not.
- **Recall falls as the index grows**, hence 512: one search takes ~12 ms at 150,000 vectors (~9 ms
  at 50,000), while embedding even a short text (the 5,106 sentence windows above) took ~15 ms on
  this CPU. *Corrected 2026-12-07:* this line said 1.6–1.8 ms, which was the average per query when
  200 queries run in parallel, not the time a user waits for one query.
- **Size:** 916 bytes per chunk (768 for the float16 numbers, the rest for the graph's links);
  connectivity 32 would be 1,044. At ~716,000 chunks per GB of text: **~650 MB per GB of text**.
- **Build:** 0.6–0.8 ms per vector with all cores, ~10 minutes for 716,000 chunks; embedding them
  takes far longer (over 3 hours even at 15 ms each; Phase 2 measures real chunks).
- **Deletes:** the file doesn't shrink, but the space is reused: removing 2,000 of 4,000 vectors and
  adding 2,000 new ones left the file the same size.
- **Not measured yet:** real e5 vectors beyond 5,106, and the effect on search quality end to end.
  Phase 2 measures HNSW against exact search on the evaluation set (nDCG@10, Recall@10).

## Consequences
- Easier: a small index (no second copy: ~550 MB less per GB of text); paths with Hebrew letters
  work; a crash costs only the files that were not saved yet.
- Harder: a lost or damaged index file means embedding everything again (hours). Memory holds the
  index (~650 MB per GB of text) and, while saving or loading, a second copy of it. Every save
  rewrites the whole file, so the pipeline saves in batches, and Phase 6 needs a delta file (see
  the amendment below).
- Revisit: int8 (532 bytes per chunk) or shorter vectors in the profiles (Phase 2, ADR-011);
  memory-mapped, read-only loading for the search service (Phase 4), which needs a path usearch can
  open; and saving straight to the file if usearch learns to open such paths.

## Amendment (2026-12-07): when the index is saved, and a delta file for Phase 6
Owner's decisions.

**Phase 1 (the indexing pipeline, task 8):** the index is saved every 10 minutes during a long run
(`vector_index.save_every_minutes`) and once at the end, and **only if vectors were added or removed
since the last save** (a "dirty" flag). A run that changes nothing never rewrites the file.

Saving after every file was rejected, because a save always rewrites the whole file. Take a first
run over 1 GB of text in 10,000 files: the index grows to ~650 MB, so each save writes ~325 MB on
average.

| | Saves | Written in total |
|---|---|---|
| After every file | 10,000 | ~3,000 GB, 0.5–1% of a typical SSD's rated lifetime writes (300–600 TB) |
| Every 10 minutes | ~20 | ~6 GB |

The cost: after a crash, up to 10 minutes of work is redone. Those files are still `pending`, so
nothing is lost or wrong.

**Phase 6 (required): a delta file.** The folder watcher runs all day, and small edits through the
day would make most 10-minute windows dirty: 48 saves in an 8-hour day write ~31 GB per GB of text,
and more as the index grows. So Phase 6 adds an append-only **delta file** next to the index:
- **Append:** each change adds a record to the delta: the vectors added (chunk id + float16 vector,
  ~0.8 KB per chunk) and the chunk ids removed. The record is synced to disk, and then its files are
  marked `indexed`. For these small changes, this replaces step 3 of the protocol above.
- **Load:** the full index, then the delta replayed on top. Each record has a length and a checksum,
  so a record cut short by a crash is ignored; its file is still `pending` and is redone.
- **Merge:** the full index is rewritten only rarely: once a day, or when the delta passes a size
  threshold (both in `config.yaml`). It is written atomically with the delta applied, and then the
  delta is emptied. Replaying a delta onto a file that already holds it changes nothing (`add`
  replaces, `remove` ignores missing ids, ids are never reused), so a crash between the two steps
  is harmless.
- **Search** sees the delta: the search service reads new delta records without reloading the full
  index.

Expected: a few MB of delta and one full rewrite a day, ~0.65 GB per GB of text, about 50 times
less than saving every 10 minutes. Phase 6 **measures** the daily disk writes of the index files
on a simulated day of edits, at several index sizes, and records them in `Metrics.md`.

## Note (2026-12-07): vectors are added on one thread

usearch adds vectors on all CPU cores by default, and parallel adds can leave a vector that no
search ever reaches: it is stored, but no link in the graph leads to it (usearch issue #735; the
fix, pull request #772, is not in a release as of 2.26.6). A unit test caught it on CI. Measured
on the owner's 16-core laptop with our settings:

| How the vectors were added | Vectors no search can find |
|---|---|
| 200 random vectors at once, all cores, 2,000 builds | 1,951 builds lost at least one (2.3% of all) |
| 20,000 text-like vectors at once (like `rebuilt()`), all cores | 81 (0.40%) |
| 20,000 text-like vectors, 5 at a time (like the pipeline), all cores | 4 (0.02%) |
| Any of the above on one thread | 0 |

So `HnswIndex` adds on one thread (`_ADD_THREADS` in `store/vectors.py`). The cost is ~2 ms per
vector, about 2% of the time it takes to embed a chunk, but `rebuilt()` (no embedding) takes about
4 times longer: ~25 minutes per GB of text instead of ~6. Revisit when a usearch release includes
the fix: measure again before going back to parallel adds.

## Proposed amendment (2026-12-07): exact search below a size threshold
Status: **superseded** by the amendment of 2026-12-09 at the end (exact at every size, no size
threshold). Was: **proposed** (owner, 2026-12-07, after a review of the Kensaku project). Phase 2 measures
it first and accepts or rejects it here.

Option 1 above (exact search) was rejected because its time grows with the disk. A first
measurement on the dev laptop says it is still fast at the sizes a personal disk has. Synthetic
text-like vectors, 384 numbers, one query at a time, top 10:

| Chunks | Text (at ~716,000 chunks per GB) | Exact, float32 (numpy) | Exact, int8 (usearch) | HNSW, expansion_search 512 |
|---|---|---|---|---|
| 50,000 | ~70 MB | 2.3 ms | 2.7 ms | 7–10 ms |
| 200,000 | ~280 MB | 10 ms | 9.4 ms | ~11 ms |
| 500,000 | ~0.7 GB | 25 ms | 33 ms | not built |
| 1,000,000 | ~1.4 GB | 45 ms | 71 ms | not built |

- Exact search ties HNSW at about 200,000 chunks and is about 3 times slower at 1M, where it still
  takes less time than embedding the query (~15–25 ms).
- usearch's exact search over float16 is slow on this CPU (237 ms at 1M), so exact search keeps
  float32 (1,536 bytes per chunk in RAM, ~1.1 GB per GB of text) or int8 (384 bytes) in memory.
- What it gains: always the true top 10; nothing to build (HNSW on one thread costs ~2 ms per
  chunk, ~24 minutes per GB of text); a file that only grows, so a changed chunk appends 768 bytes
  instead of a full rewrite (the Phase 6 delta file becomes simpler); no graph bugs like usearch
  issue #735.
- What it costs: each query uses every core, competing with background indexing; more RAM than
  HNSW in float32.
- Kensaku reports HNSW with default settings finding ~77% of the true top 10. We measured 84% at
  150,000 text-like vectors with the default (64) and 100% with our 512, so recall alone isn't the
  reason; time to build, rewrites and simplicity are.

**Proposal:** a flat file of vectors below a size threshold, HNSW above it, converted once when the
index crosses it. Never both at once: usearch keeps its own copy of the vectors, so a flat file
plus HNSW would store them twice, against D1 ("keep it small"). Both fit behind the existing
`VectorIndex` interface.

**Phase 2 measures** an `ExactIndex` at 50k / 200k / 500k / 1M chunks: one query's time alone and
while indexing runs, RAM and disk per chunk, saving cost, float32 against int8, and HNSW's recall
against it on the evaluation set. The threshold comes from those numbers. If accepted, ADR-011's
"≥ 0.99 recall in every profile" rule applies only where HNSW is used.

## Note (2026-12-09): Smart App Control blocked usearch; exact search is the fallback
On 2026-12-09 Windows Smart App Control started blocking usearch's compiled file and numkong's on
the dev machine (Code Integrity events 3033 and 3077). The files had not changed since 2026-12-05:
Windows changed its verdict, as it did for `kernels` on 2026-12-07. The same can happen on a
user's PC, and then the whole CLI failed to start, even `--version`.

Owner's decision (option A of three; turning Smart App Control off and testing in WSL were the
others): build the exact index now, which was this phase's first task anyway, and use it when
usearch can't be loaded.
- `ExactIndex` (`store/exact.py`, numpy only) implements `VectorIndex`: float32 in memory, float16
  on disk (776 bytes per chunk at 384 dimensions), file marked by a `DSEXACT` header.
  Since 2026-12-10 (ADR-011 amendment) it stores int8 by default: file format 2 adds the precision
  and one float32 scale per vector (524 bytes per chunk at 512 dimensions); format 1 still opens.
- `vector_index.kind`: `auto` (default then; HNSW when usearch loads, else exact), `hnsw` or `exact`
  (`auto` was removed by the amendment below).
  It applies to a new index; a saved index opens as the kind its file holds. An HNSW file that
  can't be read without usearch is treated like a damaged file: every file is embedded again (the
  vectors live only in that file, D1), with the reason in the report.
- usearch is imported only when an HNSW index is used, so the CLI starts without it.
- Tests: the interface tests run on both kinds. On the dev machine the HNSW ones are skipped with
  the reason shown while usearch is blocked; on CI (no Smart App Control) usearch must load, or the
  run fails, so HNSW stays tested.

This doesn't decide the proposed amendment above: which kind is the default, and from what size,
is still measured in Phase 2.

## Amendment (2026-12-09): exact search is the default; HNSW is an option
Status: **accepted** (owner, 2026-12-09: "make exact the default"). Supersedes the proposed
size-threshold amendment above.

**Measured** (`scripts/bench_vectors.py`; random vectors shaped like text, 384 dims, top 10, one
query at a time; GitHub run 48259705433 on 4-core Ubuntu and Windows machines, and the 16-core dev
laptop for exact):

| Chunks | Exact, Windows | HNSW, Windows | HNSW, Ubuntu | HNSW recall@10 | Exact, laptop |
|---|---|---|---|---|---|
| 50,000 | 2.0 ms | 8.8 ms | 1.0 ms | 0.9995 | 2.6 ms |
| 200,000 | 9.5 ms | 11.6 ms | 2.0 ms | 0.997 | 11 ms |
| 500,000 | 24.6 ms | 13.2 ms | 2.4 ms | 0.9935 | 28 ms |
| 1,000,000 | 49 ms | (not built) | (not built) | — | 52 ms |

- Building HNSW on Windows takes 3.2-5.2 s per 1,000 chunks (about an hour at 1M); exact needs
  no build (0.004 s per 1,000).
- With every core busy, exact at 1M: 81 ms p50 on Windows, 73 ms on the laptop.
- Exact holds ~1.6 GB of RAM per million chunks (float32), HNSW ~1 GB; on disk exact is smaller
  (776 vs 916 MB per million). The HNSW memory reading on Windows was negative (the measurement
  doesn't work there), so it isn't used.
- On the test corpus both kinds give identical quality (nDCG@10 0.947, nightly run 48266796085,
  Ubuntu and Windows).

**Expected sizes:** a first index of 1-3 hours at today's ~7 chunks/s is ~25k-75k chunks; even
with 3x faster indexing (Phase 2 task 14) it is ~200k. There exact answers in 2-10 ms.

**Decision:**
- `vector_index.kind`: `exact` (default) or `hnsw`. `auto` is removed: no automatic choice, no
  size threshold, no switching between kinds — less code to test for a gain users wouldn't notice.
- HNSW stays implemented and tested (CI runs its tests, the nightly evaluation runs both kinds),
  for a user with a very large index who asks for it.
- A saved index still opens as the kind its file holds, so an existing HNSW index keeps working
  while usearch loads; when usearch is blocked it is embedded again into an exact index, as
  before.
- **Revisit** if real indexes pass ~1M chunks, or if memory becomes the problem: then first try
  smaller vectors (Matryoshka 256 dims, int8 — Phase 2 task 13), which shrink exact's memory and
  time 1.5-6x, before HNSW.

**Consequences:** the default install doesn't need usearch's compiled file at all, so Smart App
Control can't break search. Memory grows linearly (1.6 GB at 1M chunks); search time too (~50 ms
per 1M chunks on 4 cores).

## Amendment (2026-12-15): the changes file, as built (Phase 6, ADR-023 step 7)

The delta file planned on 2026-12-07 is built (`store/delta.py`), with these choices and
differences from the plan:

- **Name and place:** `vectors.index.delta` next to the index file (any index kind). It is deleted
  with the index and moved with it.
- **Smaller records:** the vectors are stored as the index stores them, so int8 by default: an
  added chunk costs its id, its scale and its codes, ~0.53 KB at 512 numbers (not ~0.8 KB). Replayed
  vectors are exactly the index's numbers: a new `restore` method on `VectorIndex` puts them back
  without the length check, since int8 rounding moves a short vector's length by up to 0.003.
- **When the whole file is written (owner's choice):** when the changes file passes **5%** of the
  index file's size, or is **24 hours** old, whichever comes first (`vector_index.delta_merge_percent`,
  `vector_index.delta_merge_hours`). A new index, or a changes file that can't be read, is written
  whole at once. The changes file is then deleted, not emptied: a reader that finds another file
  start time knows a merge happened and loads the whole index again.
- **Saves:** the pipeline keeps the chunk ids added and removed since the last save, and each save
  (every `save_every_minutes` and at the end of a run) appends them as two records, synced to the
  disk, before its files are marked `indexed`.
- **After a crash:** a record cut short is ignored and cut off by the next append; its files are
  still `pending`, or `_repair` marks them so. A changes file that can't be read at all (another
  vector size, damaged header) is dropped, and the files whose vectors it held are embedded again.
  When the model changes, the changes file goes with the old index file, before the new settings
  are recorded, so old vectors are never replayed onto new ones.
- **Search:** before each search, two quick looks at the disk (the index file's time, the changes
  file's size) tell whether anything was saved; only the new records are read. Searches take turns
  while that happens (a lock), because catching up changes the index in place.

**Measured** (`scripts/bench_delta.py`, the real code on real files; a day of 300 edited files of
4 passages over 8 hours, a save every 10 minutes, 512 numbers in int8, 3 days averaged):

| Index | Before: whole file every save | Now: changes file + merges | Times less |
|---|---|---|---|
| 10,000 passages (5 MB) | 252 MB/day | 11 MB/day | 23x |
| 100,000 passages (52 MB) | 2.5 GB/day | 36 MB/day | 71x |
| 350,000 passages (183 MB, ~0.5 GB of text) | 8.8 GB/day | 123 MB/day | 72x |
| 715,000 passages (375 MB, ~1 GB of text) | 18.0 GB/day | 250 MB/day | 72x |

The changes file never passed 0.65 MB. Nearly all of what is still written is the once-a-day merge;
a small index merges more often (5% of 5 MB is soon reached), but writes little either way.
