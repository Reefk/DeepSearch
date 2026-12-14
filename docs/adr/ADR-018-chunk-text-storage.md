# ADR-018 — Chunk text is stored compressed with zlib

- **Status:** accepted
- **Date:** 2026-12-12
- **Phase:** 3
- **Phase numbers updated 2026-12-14 (roadmap reorder).**

## Context
Each chunk's text is stored for two uses: the snippet shown under a result, and rebuilding the
keyword index when the normalizer changes. Search itself never reads it. Meaning search uses the
vectors, and keyword search uses the contentless FTS5 index of normalized words, which never holds
a second copy of the text.

The owner wants a small index (2026-12-06). On a copy of his real index after the 4 MB text cap
and a compact (22.8 MB in total), chunk text was the largest part:

| Part | Size |
|---|---|
| Chunk text | 14.3 MB (63%) |
| Keyword index | 5.8 MB |
| Name index | 0.6 MB |
| Everything else | 2.1 MB |
| Vectors (separate file) | 3.3 MB |

## Options considered
1. **Stored as is:** the simplest. ~1.3 GB of disk per GB of plain text.
2. **Compressed with zlib** (chosen): zlib is built into Python, and each chunk is compressed on
   its own, so one snippet unpacks one chunk. zstd would need a new dependency until Python 3.14,
   and gains little on short chunks without a shared dictionary.
3. **Not stored, read back from the source file:** the smallest. But each snippet means opening
   the file again, and:
   - a moved or edited file has no snippet until it is re-indexed;
   - an OneDrive online-only file would be downloaded just to show a snippet;
   - it needs stored offsets and the reader's version.

## Decision
Chunk text is stored with zlib by default (`storage.chunk_text: zlib`); `plain` stays available.
Each row says how it is stored: `chunks.text` holds the text, or is empty with the zlib bytes in
`chunks.text_zlib` (schema version 6). Mixed databases are always readable, so a change of the
setting needs no migration; the next `deepsearch index` repacks once (`meta.chunk_text`). A chunk
that zlib can't shrink (a short one) stays as is.

Option 3 moves to Phase 13's Economy profile (owner, 2026-12-12). It plugs in as a third
`ChunkTextStore` in `store/chunk_text.py`.

## Evidence
Measured on the same copy of the owner's index, 8,996 chunks (`store/chunk_text.py`; numbers from
2026-12-12):

| | As is | zlib |
|---|---|---|
| Database after VACUUM | 22.8 MB | **14.9 MB** |
| Chunk text | 14.3 MB (11.3 MB of UTF-8 text) | ~6.4 MB (5.7 MB of zlib data) |
| Per GB of plain text | ~1.3 GB | ~0.6 GB |
| Reading 10 snippets | 0.39 ms | 0.39 ms |

- Repacking all 8,996 chunks took 1.3 s, and 8,969 of them got smaller.
- Unpacking one chunk takes ~20 µs.
- Not measured: option 3's size and speed. It wasn't built (moved to Phase 13).

## Consequences
- The index is about a third smaller, at no cost to search speed.
- The keyword index is unchanged: it stays contentless, and its rebuild unpacks the text.
- `contents_with_text_of_at_least` (used when the text cap changes) unpacks the text to measure
  it, because compressed bytes aren't the text's size. It runs only when the cap changes.
- An existing index keeps its plain rows until the next `deepsearch index`. `deepsearch compact`
  then gives the space back (the index command suggests it).
- Revisit in Phase 13, when Economy adds option 3 and its measured size and speed.
