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

## Amendment (2026-12-11): ONNX Runtime with int8 is the default engine (task 14)
**Decision (owner, 2026-12-11):** the default model stays arctic-l, but it now runs on **ONNX
Runtime** (`models.backend: onnx`, the new default) from the int8 file in its own repository
(`onnx/model_int8.onnx`: its numbers stored in 1 byte instead of 4). Each registry entry names its
ONNX file (`ModelSpec.onnx_file`): int8 where the repository has one that runs on any CPU, else
the 32-bit file (e5-small's only int8 file is made for AVX-512 VNNI CPUs). PyTorch stays as
`models.backend: torch`. onnxruntime (MIT) moves from an optional extra to a required dependency.

**Why:** the "runs on ordinary PCs" rule (ROADMAP, owner 2026-12-10). The speedup helps every CPU
(Windows, macOS, Linux; Intel, AMD, ARM) without a GPU or a special chip feature.

| arctic-l | PyTorch | ONNX int8 |
|---|---|---|
| nDCG@10, private corpus (45 queries) | 0.891 | 0.888 (-0.003) |
| Cross-lingual (4) | 0.995 | 0.993 |
| Recall@10 / MRR@10 | 0.901 / 0.944 | 0.884 / 0.956 |
| Keyword (type) | 0.948 | 0.915 |
| Indexing speed (`scripts/bench_engines.py`) | 1x | 1.8x dev laptop (i7-13620H), 3.1x Intel Xeon, 3.7x AMD EPYC (GitHub runners) |
| Download | 2.3 GB | 0.6 GB |

It passes the pass rule set before measuring (at most ~0.02 lower nDCG@10, no real cross-lingual
drop). The smaller arctic-embed-m-v2.0 was 3.7-8.5x faster but failed it (0.840; cross-lingual
0.880), so it stays a registry candidate only. Vectors of the two engines differ slightly (cosine
0.96-0.98), so the engine is recorded with the index (`embed_engine`): an index made with PyTorch
is embedded again once, never mixed.

**Searching on laptops with fast and slow cores:** by default ONNX Runtime's idle threads spin
(busy-wait) for work. On the dev laptop (6 fast + 4 slow cores) that made one search 3-6x slower
than with PyTorch (450-860 ms against 115-135 ms), with any thread count. Letting idle threads
sleep (`session.intra_op.allow_spinning = 0`) fixed it on every thread count tried, with the same
indexing speed. It is a library setting on every OS and CPU, so it replaced the planned per-PC
thread measurement: nothing to measure or store on each machine.

**Consequences:**
- The CI model (e5-small) also runs on ONNX Runtime now (its 32-bit file); the quality gate's
  numbers were unchanged (nDCG@10 0.946 against the 0.947 baseline), so `eval/baseline.json`
  stays. CI also downloads e5-small's PyTorch files, for the tests that compare the engines.
- torch and sentence-transformers are still installed for the PyTorch option. Making them optional
  would cut the install by ~1 GB; that is a separate decision.
- Indexing all of the owner's folders still needs shared duplicates (ADR-016) and a rule for very
  long files to reach the 1-3 hour target (ROADMAP task 14).

## Amendment (2026-12-15): re-checked on Hebrew (Phase 5); arctic stays
The Phase 5 rule (owner, 2026-12-13): keep arctic unless it clearly loses on Hebrew. bge-m3 was
run through its only ONNX file (32-bit, 1,024 numbers; `eval/configs/bge-m3-onnx.yaml`), search
as shipped. Change = bge-m3 − arctic, with the paired bootstrap's 95% range:

| Question set | arctic | bge-m3 | Change (nDCG@10 unless noted) |
|---|---|---|---|
| Kol-Zchut, 2,949 Hebrew questions (NDCG@20, hybrid) | 0.340 | 0.340 | −0.001 [−0.008, +0.006] |
| Test corpus, 28 Hebrew questions | 0.890 | 0.931 | +0.042 [+0.001, +0.095] |
| of which cross-language (8) | 0.729 | 0.865 | +0.136 [+0.025, +0.277] |
| Owner's files, 64 Hebrew questions | 0.730 | 0.753 | +0.024 [−0.036, +0.088], may be noise |
| of which cross-language (16) | 0.656 | 0.792 | +0.137 [−0.016, +0.309], may be noise |

**Decision: arctic stays the default.** It doesn't clearly lose: Hebrew questions in Hebrew files
tie, and bge-m3 costs about 2x the indexing time and the vector file (no shorter vectors), a
2.3 GB model instead of 544 MB, and 2.3x the time per query.

**Known weakness:** questions in one language for files in the other. bge-m3 gains about +0.14
on both sets that have them, the same size each time, proven on one. Kol-Zchut can't show it (no
cross-language questions). Phase 7's query routing (cross-language questions want less keyword
weight, ADR-006) is the first, cheaper answer; the model question returns if that isn't enough.

## Amendment (2026-12-17): re-checked on top of query routing (Phase 7); arctic stays
Routing (ADR-006, Phase 7 amendment) found no good rule for cross-language questions, so bge-m3
was compared again as the plan said: both models with code routing, both with the "No results
found" rule off (bge-m3 has no cut-off yet), 268 questions on 4 sets (public English and Hebrew,
the owner's English and Hebrew). Change = bge-m3 − arctic, paired bootstrap, 95% range:

| Group | n | arctic | bge-m3 | Change (nDCG@10) |
|---|---|---|---|---|
| All questions | 268 | 0.880 | 0.890 | +0.009 [−0.007, +0.028], a tie |
| Cross-language | 28 | 0.721 | 0.831 | **+0.110 [+0.015, +0.221]** |
| File names | 34 | 0.863 | 0.886 | +0.023 [−0.006, +0.062] |
| Codes | 66 | 0.951 | 0.949 | −0.002 |
| Keywords | 50 | 0.936 | 0.931 | −0.005 |
| Paraphrase | 90 | 0.855 | 0.844 | −0.011 [−0.035, +0.013] |

Per set it is a tie everywhere (English −0.010, the Hebrew sets +0.02, all ranges cross zero).
Search time p50 44 → 66 ms, p95 84 → 115 ms; vectors about 2x the size.

**Decision (owner, 2026-12-17): arctic stays the default; bge-m3 is the fallback for
cross-language.** The gain is real but on one type of question (28 of 268), while the cost (2x
vectors and indexing time, a 2.3 GB model, 1.5x search time, a new no-answer cut-off) falls on
every user, file and search. Phase 8's multilingual reranker and the cross-language detector are
cheaper answers to the same weakness. If they leave cross-language well behind, bge-m3 comes back
with these numbers, before query translation is tried.

## Amendment (2026-12-17, Phase 8): re-checked on top of the cross-language route; arctic stays
Phase 8 added a cross-language route (ADR-006, Phase 8 amendment) and measured no reranker worth
its time (ADR-009), so bge-m3 was compared once more as the Phase 7 amendment planned: both
models with code and cross-language routing, both with the "No results found" rule off (bge-m3
has no cut-off), same cached indexes as Phase 7 (a run without the new route reproduced the Phase
7 numbers exactly). 268 questions on 4 sets; change = bge-m3 − arctic, paired bootstrap, 95%:

| Group | n | arctic | bge-m3 | Change (nDCG@10) |
|---|---|---|---|---|
| All questions | 268 | 0.886 | 0.887 | +0.001 [−0.017, +0.018], a tie |
| Cross-language | 28 | 0.786 | 0.872 | **+0.086 [+0.007, +0.186]** |
| File names | 34 | 0.863 | 0.886 | +0.023 [−0.007, +0.061] |
| Codes | 66 | 0.951 | 0.949 | −0.002 |
| Keywords | 50 | 0.936 | 0.922 | −0.014 [−0.047, +0.021] |
| Paraphrase | 90 | 0.852 | 0.827 | −0.025 [−0.055, +0.004] |

The route lifted arctic's cross-language questions from 0.721 to 0.786 and closed part of the
gap; bge-m3 is still ahead on them, and a little behind on paraphrases (may be noise).

**Decision (owner, 2026-12-17): arctic stays the default.** The overall score is the same, and
bge-m3's cost (2x the index and indexing time, a 2.3 GB model, 1.5x search time, a new no-answer
cut-off) falls on every user. Query translation, the last idea for cross-language, moved to the
roadmap's Future additions.
