# ADR-005 — Embedding model: snowflake-arctic-embed-l-v2.0

- **Status:** accepted
- **Date:** 2026-12-10
- **Phase:** 2

## Context
The embedding model decides what "close in meaning" is, so it sets the quality ceiling of semantic
search. Phase 1 used multilingual-e5-small as a placeholder. The final model must:
- search English now and Hebrew from Phase 5, including an English question about a Hebrew file
  (ADR-001), so it has to be multilingual;
- support **Matryoshka** vectors (owner, 2026-12-06): the small-index profiles of ADR-011 shorten
  the vectors, and only a model trained for it keeps its quality when shortened;
- run on a laptop CPU, with a license that allows commercial use (or ADR-014's exceptions);
- read chunks of 400 tokens (ADR-004).

Leaderboards don't predict quality on one person's files, and none of them test Hebrew well, so
the choice was measured on our own data.

## Options considered
Nine models in round 1 (ROADMAP Phase 2, task 12). Round 1 measured speed, memory and size on the
dev laptop and dropped six, mostly for CPU speed; three went to round 2:
1. **multilingual-e5-small** (MIT, 384 dims, 0.5 GB) — very fast, small; no Matryoshka.
2. **bge-m3** (MIT, 1024 dims, 4.6 GB) — proven on Hebrew (MAFAT challenge winners); no Matryoshka.
3. **snowflake-arctic-embed-l-v2.0** (Apache-2.0, 1024 dims, 2.3 GB) — bge-m3's XLM-RoBERTa base,
   74 languages incl. Hebrew, Matryoshka trained for 256, 8k-token input.

## Decision
**snowflake-arctic-embed-l-v2.0** is the default (owner, 2026-12-10). multilingual-e5-small stays
the model of the tests and CI (fast, cached, `eval/baseline.json` is its). bge-m3 stays in the
registry as the Hebrew yardstick for Phase 5.

## Evidence
Round 2, private corpus (git-ignored, `eval/private/`): 495 files — 395 copies of the owner's
files (studies, notes, project documents, downloads) and 100 synthetic files on topics his files
don't cover — 472 with text, ~4,900 chunks. 48 queries (45 with answers, 3 without): 28 from the
owner's real needs, 20 by Claude in his style. Labeled by pooling the three models' top 10s
(`deepsearch eval pool`); 7 queries graded by the owner, 38 by Claude at his request. Laptop CPU,
400-token chunks, exact vector search.

| nDCG@10 | e5-small | **arctic** | bge-m3 | queries |
|---|---|---|---|---|
| All | 0.790 | **0.891** | 0.869 | 45 |
| Graded by the owner | 0.689 | 0.886 | **0.918** | 7 |
| Graded by Claude | 0.808 | **0.892** | 0.860 | 38 |
| English, not cross-lingual | 0.855 | **0.880** | 0.869 | 40 |
| Cross-lingual (English question, Hebrew file) | 0.336 | **0.995** | 0.852 | 4 |
| Recall@10, all | 0.837 | 0.901 | **0.911** | 45 |
| MRR@10, all | 0.852 | **0.944** | 0.933 | 45 |
| Query time p50 | **21 ms** | 109 ms | 125 ms | |
| Indexing the 495 files | **11.5 min** | 1 h 35 min | 1 h 33 min | |

- e5-small is clearly behind (~0.1 nDCG@10) and fails English questions about Hebrew files.
- arctic and bge-m3 are within noise of each other on 45 queries (0.02); arctic leads overall and
  cross-lingual, bge-m3 on the owner's own 7. Matryoshka decides: only arctic has it.
- All three missed an ID query (`PH-44721`): a job for keyword search (Phase 3), not the model.
- Round 1 (test corpus, `bench/models.md`): arctic 0.87 chunks/s against e5-small's 9.7.

## Consequences
- **Indexing is ~8x slower** than with e5-small on a CPU (1.5 hours for 495 files here). Task 14
  (indexing speed: ONNX, int8, batch size) becomes more important.
- **Bigger vectors:** 1024 dimensions instead of 384. Task 13 measures Matryoshka 256 and int8 to
  bring the index back down; arctic's quality at 256 dimensions is measured there, and this ADR is
  revisited if it drops too much.
- **A model change means indexing everything again.** Search refuses an index made with another
  model, so an e5-small index is never mixed with arctic vectors.
- **Two models to keep working:** tests and CI pin e5-small (`DEEPSEARCH_MODELS__EMBEDDER` in the
  workflows, `TEST_MODEL` in the end-to-end tests); the default is only exercised by hand and by
  the private evaluation. The nightly run can add arctic later.
- **Revisit in Phase 5** with Hebrew queries: if arctic is weak on Hebrew, bge-m3 or a round-1
  model comes back.
- 2.3 GB download instead of 0.5 GB.
