# ADR-004 — Chunking: paragraph first, ~400 tokens, ~50 overlap

- **Status:** accepted (owner's sign-off on D2, 2026-12-06); a per-file cap on vectors to be
  decided in Phase 2 (owner, 2026-12-07, at the end)
- **Date:** 2026-12-06
- **Phase:** 1

## Context
The embedding model reads at most 512 tokens (multilingual-e5-small), about two pages, and a single
vector for a long file can't point to the right page. So every file is cut into chunks and each chunk
gets its own vector. How we cut decides what a search hit looks like:

- Too big: one vector mixes several topics, and the snippet doesn't show the matching part.
- Too small: a chunk loses the context it needs ("it was approved" — what was?), and there are more
  vectors to store (~916 B each in the HNSW file, ADR-003/ADR-011).
- Cut in the wrong place: a sentence or a table row is split in half, and neither half matches well.

Constraints: English now and Hebrew in Phase 5 (no language-specific splitting), every chunk keeps a
locator (page, Word block, or line range), and the length must be counted the way the model counts
it, not in characters or words.

## Options considered
1. **Fixed-size windows** (e.g. 400 tokens, slide by 350) — simple, predictable sizes / cuts anywhere,
   mid-sentence and mid-table.
2. **Sentence-based** — clean cuts / needs a sentence splitter per language, and a chunk can still mix
   two paragraphs about different things.
3. **Paragraph first, merged up to a limit** — follows the author's own structure; cuts inside a
   paragraph only when it is too long for one chunk / chunk sizes vary.
4. **Semantic or LLM-guided chunking** (cut where embeddings change, or ask a model) — needs a model
   call per cut, too slow on a CPU for a whole disk.
5. **Late chunking** (embed the whole document, then pool per chunk) — needs a long-context model;
   research shows it helps corpus search but hurts finding the right place inside a document.

## Decision
Option 3. A file's segments (text-file paragraphs, Word paragraphs/tables, PDF pages) are packed in
order into chunks of at most `max_tokens` (default **400**). A segment that fits in one chunk is never
split over two; a segment too long for any chunk is cut at blank lines and sentence ends, then line
breaks, then spaces, then (text without spaces) into slices that never separate a letter from its
combining marks. Each new chunk starts with up to `overlap_tokens` (default **50**) of whole pieces
from the end of the previous one; keeping a segment whole wins over overlap. Sizes are counted with
the model's own tokenizer (`count_tokens`, a function passed in). Both sizes live in `config.yaml`
(`chunking:`).

Details that matter:
- The text inside a segment is kept exactly (line breaks, indentation, table rows); different
  segments in one chunk are joined by a blank line.
- Locators: chunks that span pages say "pages 3–4"; chunks of a text file get their own line range;
  a cut Word block keeps its block number (the smallest place we can point to).
- No language is assumed: sentence ends include `. ! ? …`, the Arabic question mark and the
  Chinese/Japanese full-width marks; Hebrew needs nothing special.
- The tokenizer is counted roughly 3 times over the text at most, never once per piece, so a huge
  one-paragraph log file stays fast (a unit test guards this).
- The file name + folder prefix (Phase 1, owner's addition) is added at embedding time only, so it
  is not counted here; task 8 keeps prefix + chunk + prompt under the model's 512 tokens.

Implementation: `src/deepsearch/text/chunker.py`, `chunk_segments(segments, count_tokens, *,
max_tokens, overlap_tokens)`.

## Evidence
- Literature (Research Radar 2026-12-06): a 2026 comparison of 36 chunking strategies over 6 domains
  and 5 models found paragraph-group chunking best (mean nDCG@5 ≈ 0.459) and content-aware chunking
  better than fixed-length (arXiv 2603.06976); structure-based beat LLM-guided chunking for corpus
  search (arXiv 2602.16974).
- On our fixture corpus (24 small files, rough tokenizer of 1.3 tokens per word): 24 chunks at 400 and
  27 at 256, and overlap repeats 0–1% of the text, so its storage cost is small here.
- **Not measured yet on search quality.** Phase 2 measures 256 / 400 / 512 tokens (with the real
  tokenizer) on the evaluation set: nDCG@10, Recall@10, chunk count and index size.

## Consequences
- Easier: snippets follow the document's own paragraphs; locators point to a page, block or lines.
- Harder: chunk sizes vary (a short paragraph followed by a long one leaves a small chunk), so there
  are somewhat more chunks than with fixed windows; Phase 2 measures how many.
- Overlap means some text is stored and embedded twice; on real documents with long paragraphs it
  is at most `overlap_tokens / max_tokens` ≈ 12% of the text, usually much less.
- Revisit in Phase 2 (sizes), Phase 5 (Hebrew sentence ends and tokenizer counts), and if we switch
  to a long-context model (late chunking).

## Open for Phase 2 (2026-12-07): a cap on vectors per file
Owner, after a review of the Kensaku project, which embeds at most 48 chunks per file (240-token
windows, 48 overlapping) and keeps a file's full text for keyword search.

Every chunk gets a vector today, so long files dominate the cost: a 40 MB text log is ~28,000
chunks, ~70 minutes of embedding and ~26 MB of vectors. A hard cap would save that, but meaning
search would stop finding passages deep inside long documents (page 200 of a book), which is what
locators are for; keyword search would still find exact words. Our fixture corpus can't measure
this (100 files make 144 chunks), so Phase 2:
- counts, in the count-only scan of the owner's real folders, how much text sits in long files and
  how many chunks caps of 48 / 100 / 200 per file would save, without running the model;
- measures the cost with private-corpus queries aimed deep inside real long files;
- compares no cap, a cap with the embedded chunks spread through the file, a cap in Economy only,
  and keyword search only for low-value long text such as logs;
- sets a per-file text cap for the keyword index too (Kensaku reads at most 4 MB of text per file).

The decision is recorded here as an amendment; if the caps differ per profile, in ADR-011 too.

## Amendment (2026-12-11): at most 200 chunks with a vector per file
**Decision (owner, 2026-12-11):** only a file's **first 200 chunks** get a vector
(`chunking.max_chunks_per_file`, `null` for no cap): about 100-150 pages, so an ordinary document,
even a whole book, is never cut. The rest of a longer file is still chunked and stored (a chunk
row with `vector = 0`, schema version 3), for keyword search in Phase 3. Files are also handled
**smallest first**, so most of them are searchable at the first save and the few huge ones come
last.

**Why:** the count-only scan of two of the owner's folders (ROADMAP task 14). After copies are
shared (ADR-016), ~35,300 chunks are left, and ~24,000 of them come from two files: a 26 MB course
dataset (19,357 chunks) and an Android build's `mapping.txt` (4,552). Meaning search inside such
files is rarely useful, and they would take hours to embed. With the cap, an estimated ~11,000
chunks remain: about 2-5 hours on the dev laptop with ONNX int8 (its speed varies by day) and
about 1 hour on a newer CPU. The estimate comes from the scan's numbers; the real first indexing
will measure it.

**Not measured, and why it was decided anyway:** the plan above asked for queries aimed deep
inside real long files, and a comparison with embedded chunks spread through the file. Neither
was done: the private corpus has no such queries. The owner chose the simple rule; with keyword
search (Phase 3) the cut text is still found by its words. To revisit if searches deep inside long
documents turn out to matter: raise or remove the cap, or spread the embedded chunks.

**Changing the cap** embeds again only the files it affects: those longer than the smaller of the
old and new caps (an index made before the cap counts as having none). The cap is stored in
`meta` (`chunk_max_per_file`).

**Evidence:**
- Private corpus (495 files; two have 203 and 213 chunks): the existing index took the cap in
  place (only those 2 files were embedded again, 137 s for the whole run) and every number stayed
  the same: nDCG@10 0.888, Recall@10 0.884, MRR@10 0.956, cross-lingual 0.993. This shows the cap
  costs nothing on ordinary documents; it says nothing about searches deep inside huge files.
- Tests: `tests/unit/test_pipeline.py` (only the first chunks get vectors, a new cap redoes only
  the files it affects, an older index gets the cap, smallest first),
  `tests/unit/test_catalog.py`, `tests/unit/test_store_db.py` (version 3).

**Consequences:** `deepsearch index` says how many long files were cut and how many chunks wait for
keyword search; `deepsearch stats` splits the chunks the same way. The cut text costs database
space (about the size of that text) but no vectors. Phase 3 also needs a per-file text cap for the
keyword index (Kensaku reads at most 4 MB of text per file).

## Amendment (2026-12-24): the file name and folder stay in the first chunk only
**Decision (owner, 2026-12-24):** no change. Putting the cleaned name and folder in front of
**every** chunk was measured and not taken: no proven gain, one measured loss, and every index
would have to be embedded again.

**How it was measured:** private corpus (479 files, 4,924 vectors, 4,445 of them not a first chunk),
shipped model (arctic-l ONNX int8, 512 numbers), exact vector search, photo search and scanned text
off. Embedding the same text again gave slightly different vectors (mean cosine 0.979; probably
because int8 results depend on the batch, not proven), so the baseline was embedded again without
names in the same batches. Ranges are 95% bootstrap ranges of the paired difference.

| Measure | First chunk only | Every chunk | Difference (95% range) |
|---|---|---|---|
| Hybrid nDCG@10 (167 questions) | 0.839 | 0.844 | +0.005 (-0.009 to +0.019) |
| English set (112) | 0.890 | 0.897 | +0.006 (-0.007 to +0.021) |
| Hebrew (55) | 0.734 | 0.736 | +0.002 (-0.028 to +0.035) |
| Meaning only nDCG@10 (167) | 0.730 | 0.729 | -0.001 (-0.023 to +0.019) |
| Right chunk first within its file | 69.8% | 72.5% | +2.8 points (-0.3 to +5.8) |
| Right file first | 56.8% | 56.8% | 0.0 points (-3.8 to +3.8) |
| Right chunk in the top 10 overall | 79.0% | 75.0% | **-4.0 points (-7.0 to -1.3)** |

The last three rows search for 400 sentences taken from later chunks, by meaning only. In hybrid
search 17 questions got better and 17 worse. Likely reasons: hybrid search already searches names on
their own, and a repeated name makes the chunks of one file more alike.

**Limits:** one model and one corpus; a small gain could still be hidden, above all in Hebrew.
Context written by an LLM for each chunk, and late chunking, were not tested.
