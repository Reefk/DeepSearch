# ADR-003 — Vector index: a usearch HNSW graph, the only copy of the vectors

- **Status:** accepted (owner: HNSW from the start, 2026-12-05; D1 "vectors only in the HNSW file",
  2026-12-06, re-confirmed the same day: "keep it small")
- **Date:** 2026-12-06
- **Phase:** 1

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
Implementation: `src/deepsearch/store/vectors.py` (`VectorIndex` interface, `HnswIndex`).

How the two stores stay consistent (the pipeline does this in task 8):
1. A file's chunks are written to SQLite with status `pending`, in one transaction.
2. Its vectors are added to the index in memory; its old chunks' vectors are removed.
3. The index is saved **atomically**: a temporary file, synced to disk, then renamed over the old
   one (on Linux the folder is synced too, so the rename survives a power cut).
4. Only then are the files whose vectors are in the saved file marked `indexed`.

After a crash, the last saved file is loaded and the `pending` files are embedded again (`add`
replaces a vector that is already there). Chunk ids that SQLite no longer knows are removed from the
index; ids are never reused (AUTOINCREMENT), so a stale vector can't point at another chunk. If the
file is missing or damaged, every file goes back to `pending`: the one expensive case.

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
- **Recall falls as the index grows**, hence 512: it costs 1.6–1.8 ms per search at 150,000 vectors,
  while embedding even a short text (the 5,106 sentence windows above) took ~15 ms on this CPU.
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
  rewrites the whole file, so the pipeline saves in batches (task 8 decides how often).
- Revisit: int8 (532 bytes per chunk) or shorter vectors in the profiles (Phase 2, ADR-011);
  memory-mapped, read-only loading for the search service (Phase 4), which needs a path usearch can
  open; and saving straight to the file if usearch learns to open such paths.
