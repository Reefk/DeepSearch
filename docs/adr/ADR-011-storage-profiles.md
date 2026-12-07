# ADR-011 — Storage profiles chosen at setup

- **Status:** proposed — the design is agreed (owner, 2026-12-06); it becomes accepted when the
  Phase 2 and Phase 3 measurements have set the numbers; amended 2026-12-07 (owner, at the end)
- **Date:** 2026-12-06
- **Phase:** 11

## Context
The owner wants the index to take little disk space (2026-12-06), but how much space is worth how
much accuracy depends on the user and their disk. Measured so far (Phase 1, dev machine):

- English text is ~4 bytes per token, so 1 GB of plain text makes ~716,000 chunks of 400 tokens with
  50 tokens of overlap.
- The usearch file takes 916 bytes per chunk at 384 numbers in float16 (≈ 650 MB per GB of text),
  and 532 bytes in int8. These are e5-small's numbers (384 dimensions); they are re-measured after any
  model change.
- The stored chunk text is ~1.1 GB per GB of text, the largest part, and it doesn't shrink with
  shorter vectors.
- multilingual-e5-small reads at most 512 tokens and has no Matryoshka training, so its vectors
  can't be shortened without a quality loss. The Phase 2 candidates (EmbeddingGemma 2,
  Qwen3-Embedding, Nemotron) can.

## Options considered
1. **One fixed configuration** (today) — simplest, but one size for everyone: too big for a small
   disk, or less accurate than it could be.
2. **Only free-form settings** (vector size, precision, chunk size…) — full control, but users can't
   judge what "256 dims int8" costs in accuracy.
3. **Three named profiles + an "Advanced" section** — plain choices with measured size and accuracy
   for each; the raw numbers stay available.

## Decision
Option 3. Economy, Balanced (recommended, default) and Accurate, each a named bundle of settings;
starting values and rules in ROADMAP Phase 11. A pre-scan estimates disk, RAM, accuracy and indexing
time per profile before the user chooses. The active profile is stored in `meta`. Lowering the vector
size or precision later is fast (no re-embedding); every other change re-indexes in the background.

## Refinements (proposed by Claude, all accepted by the owner on 2026-12-06)
1. **Placement:** Phase 11, before release, rather than right after Phase 2: the profiles need the
   keyword index (Phase 3), the setup UI (Phase 4), background re-indexing (Phase 7) and the reranker
   (Phase 8).
2. **Count the keyword index (Phase 3) in the estimate.** Not storing the text doesn't remove the
   keyword index, which is also large. Measure its size in Phase 3.
3. **Economy reading text from the source file:**
   - reranking 50 results can mean opening ~50 PDF/Word files per search (seconds); rerank fewer
     (e.g. 20) in Economy, and measure the latency;
   - the stored offsets break if a reader library changes its output: store the reader's version,
     and re-extract the file when it differs;
   - check size + mtime before using the offsets, and never show text from a changed file.
4. **Let measurements choose each profile's chunk size.** "Smaller chunks = more accurate" is an
   assumption: Phase 2 measures 256 / 400 / 512, and for finding the right *file* larger chunks may
   win. The profile names stay; their numbers come from the evaluation.
5. **Two new pieces of code, not just config:** "text read from the source" and "compressed text"
   are new implementations behind one chunk-text storage interface, built in Phase 3 where the
   storage options are measured. Compression starts with zlib (built into Python 3.12); zstd needs a
   new library until Python 3.14, and short chunks compress poorly without a shared dictionary, so
   it's adopted only if measured worth it.
6. **CI can't test vector shortening with e5-small** (no Matryoshka): unit tests use a
   `FakeEmbedder` that declares Matryoshka sizes; real-model profile runs go to the nightly workflow.
7. **Accuracy shown at setup is DeepSearch's measured accuracy** on its own evaluation set, shipped
   with the app per model and profile — the UI says it may differ on the user's files.

## Amendment (2026-12-07): after the Kensaku review
Owner's decisions, following a review of the Kensaku project:
1. **All profiles use the same model.** A static embedding model (Model2Vec "potion") was suggested
   as the base of Economy. It saves indexing time, not disk: at the same vector size and precision
   its vectors take the same bytes. If Phase 2 finds one worth offering, it is a separate "fast
   indexing" choice, not a profile.
2. **A per-file cap on vectors** (ADR-004, decided in Phase 2) may differ per profile, e.g. only
   in Economy.
3. **The ≥ 0.99 recall rule applies only where HNSW is used.** If ADR-003's proposed amendment is
   accepted, small indexes use exact search, which needs no such test.
4. **Economy never reads an online-only OneDrive file from source:** reading it would download it.
   Its result shows the name and location only, and it isn't reranked.

## Evidence
Not measured yet. Phase 2 (vector size, precision, chunk size against Recall@10 / nDCG@10) and
Phase 3 (text storage and keyword index size) provide the numbers this ADR needs before it is
accepted.

## Consequences
- Users with small disks get a usable index; users who want the best results can pay for them in
  space.
- Every profile must pass the full quality bar: three configurations to keep tested (Balanced in CI,
  the other two in nightly and E2E).
- Profile changes rely on Phase 7's background re-indexing and on the vectors stored in the HNSW file
  (ADR-003) for the fast path.
- Revisit when the embedding model changes: the profiles' numbers are per model.
