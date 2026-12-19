# ADR-017 — Reuse the vectors of an edited file's unchanged chunks

- **Status:** accepted
- **Date:** 2026-12-19
- **Phase:** 9 (moved from Phase 6)
- **Decided by:** the owner ("measure first", 2026-12-14 and 2026-12-16; "build the reuse within
  edited files" after the numbers, 2026-12-19)

## Context
When a file changes, the indexer reads it again, cuts it into chunks and embeds **every** chunk,
even when only one paragraph changed. Embedding is the slow step: about 2.6 chunks a second on the
dev laptop with arctic (ADR-005), so a 100-page document (~150 chunks) costs about a minute of CPU
on every save the watcher sees. Copies of a whole file already share their vectors (ADR-016), and
a renamed file re-embeds only its first chunk (ADR-023 step 6).

An outside review of v0.2.0 proposed a chunk-level cache: a chunk whose text was already embedded,
in the same file or any other, gets that vector. The roadmap asked to measure the hit rate first,
without a model.

## Options considered
1. **A full cache**: a hash of every chunk's text (plus model, revision, size and title) in a new
   column, so any chunk with text seen anywhere reuses its vector. Needs a schema migration and an
   index on the hash.
2. **Reuse within an edited file only**: when a file is read again, its new chunks are compared
   with the chunks it held before; those with the same text take the old vectors. No new column.
3. **No cache.**

## Decision
**Option 2.** In `catalog.write_file`, before the old chunks go, each new chunk with a vector is
paired with an old chunk of the same text (`WrittenFile.reusable`). The pipeline copies those
vectors to the new chunk ids (`VectorIndex.restore`: they are already rounded to the index's
precision) before it removes the old ones, and the embedding pass embeds only the chunks without a
vector. `IndexReport.reused` counts them; `deepsearch index` shows the count.

The rules that keep it correct:
- **Only the same file's previous chunks** (and those of its new content, when it is read again
  with the same bytes, e.g. after a new cap). Other files' chunks are never offered.
- **A first chunk only from the old first chunk, and only if its vector carries this file's name**
  (`contents.title_path` is this path): the first chunk is embedded with the file's name and folder
  (ADR-023). Other chunks' vectors depend on their text alone.
- **A stored vector is always its chunk's**: chunk ids are never reused (AUTOINCREMENT), and every
  change of model or chunk settings starts an empty vector index. So the embedding pass also skips
  a pending file's chunks that already have a vector (a run cut short after a save); a first chunk
  is skipped only if this run copied it.
- Old chunks with no vector yet (the file was never embedded) are not copied: their new chunks are
  embedded as usual.

## Evidence
`scripts/bench_chunk_cache.py` (no model; counts only, never text or names).

**Edits** (simulated, 472 private-corpus files, chunked as the indexer does: arctic's tokenizer,
400 tokens, 50 of overlap; share of the edited file's tokens whose chunk text was there before):

| Edit | All files | Files with 5+ chunks |
|---|---|---|
| A paragraph added at the end | 93.4% | 96.6% |
| One word changed in the middle | 90.2% | 93.7% |
| A paragraph in the middle deleted | 84.4% | 86.9% |
| A paragraph added near the start | 80.7% | 84.6% |

Paragraph-first chunking (ADR-004) keeps the cuts where they were, so an edit changes only the
chunks around it.

**Repeated text across files** (what option 1 would add; share of embedded text):

| Index | Contents | Chunks | Repeated |
|---|---|---|---|
| Owner's real index | 1,002 | 10,644 | 9.6% |
| Private test corpus | 472 | 4,878 | 4.1% |
| Kol-Zchut | 21,149 | 33,289 | 3.3% |
| Test fixtures (EN, HE) | 228 | 316 | 0% |

On the real index the repeats are concentrated: 10 files hold over half, and 29 files are 80%+
the same as another (near-copies, such as versions of one document).

## Consequences
- Saving an edited document re-embeds only what changed: about 3-10 s instead of ~1 min for a
  100-page file on the dev laptop, so less background CPU and battery.
- A lower cap on chunks or stored text re-reads the files it affects but embeds nothing: the
  chunks that stay keep their vectors.
- **No disk cost**: the old chunks' text is already stored; no new column, no migration.
- Not covered: repeated text across different files (option 1, ~4-10% of a first index). Revisit
  if a real index shows much more of it; `bench_chunk_cache.py repeats` measures it in seconds.
- The real edit pattern isn't known (the numbers are simulated edits); the `reused` count in the
  indexing report shows the real share over time.
