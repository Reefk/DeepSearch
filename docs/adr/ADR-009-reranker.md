# ADR-009 — Reranker: measured, not used for now

- **Status:** accepted
- **Date:** 2026-12-17
- **Phase:** 8
- **Decided by:** the owner (the budget, the candidates and the "measure first" rule at the phase
  start; "cross-language only" after the first numbers; "less keyword weight" instead of the
  reranker after the detector's numbers; all 2026-12-17)

## Context
A reranker (a cross-encoder) reads the query and a passage together and scores how well they
match. It is usually more accurate than a bi-encoder's vectors, but it runs once per (query,
passage) pair at search time, while vectors are computed when indexing. The roadmap asked to
measure first: go only with a significant nDCG@10 gain (paired bootstrap) and an affordable
time. The owner set the budget at the phase start: the fast results within 150 ms as today, and
the reranked order replacing them within **1 s (p95)** on the dev laptop (i7-13620H, CPU only).

The research radar (2026-12-17) found no reranker evaluated on Hebrew, and publishers' CPU
numbers of 13-19 pairs per second for the smallest multilingual ones.

## Options considered
Six registered models (`models/reranker.py`, pinned, all Apache-2.0): mMiniLM (118M),
lupe-small and Horizon-small (141M), gte-multilingual-base and Horizon-base (~300M), and
bge-reranker-v2-m3 (568M) as the best score to expect. Each re-scores the top K files by their
best passage (`search/rerank.py`); files found only by their name keep their place.

1. **Rerank every search** with the fastest model that fits the budget.
2. **Rerank only cross-language searches**, told by a detector.
3. **No reranker**; for cross-language searches, weigh keywords less instead (ADR-006, Phase 8
   amendment).

## Decision
No reranker for now (option 3). The reranker step, its settings (`rerank:`, off by default) and
the measuring tools stay in the code, so a faster PC or a faster model can be measured again in
minutes.

## Evidence
**Speed** (`scripts/bench_rerank.py`; int8 ONNX, 8 threads; p95 to score K files with one
passage each):

| Model | 5 files, 128 tokens | 10 files, 128 tokens | 20 files, 128 tokens |
|---|---|---|---|
| mMiniLM | **646 ms** | 1052 ms | 2191 ms |
| lupe-small | **834 ms** | 2815 ms | 3532 ms |
| Horizon-small | 1697 ms | 1996 ms | 3818 ms |
| gte-base | 1141 ms | 2562 ms | 7911 ms |
| Horizon-base | 2996 ms | 4798 ms | 9124 ms |

The time is compute, not the engine: for 20 short pairs mMiniLM takes 1.13 s with the VNNI int8
ONNX file, 1.64 s with the AVX2 one, 1.66 s in fp32 and 1.74 s in PyTorch. Only **5 files, one
passage, 128 tokens** fits, with the two smallest models. In a real search mMiniLM adds about
0.4 s (private set: p50 483 / p95 587 ms, against 77 / 155 ms without). bge-reranker-v2-m3 on
10 files at 256 tokens takes about **20 s per search**.

**Quality** (`scripts/rerank_sweep.py`; the four test sets of the v0.7.0 release check, 268
scored questions; nDCG@10; `weight` is the reranker's share of the final score, the rest the
fast search's own, both scaled to 0..1):

| Reranker (files, tokens) | Weight | All 268 | Change [95% range] |
|---|---|---|---|
| none (v0.7.0) | | 0.873 | |
| mMiniLM (5, 128) | 1 (alone) | 0.838 | −0.035 [−0.055, −0.017] |
| mMiniLM (5, 128) | 0.25 | 0.880 | +0.007 [+0.000, +0.015] |
| lupe-small (5, 128) | 0.25 | 0.874 | +0.002 [−0.005, +0.009] |
| bge-v2-m3 (10, 256) | 1 (alone) | 0.869 | −0.003 [−0.025, +0.018] |
| bge-v2-m3 (10, 256) | 0.5 | 0.889 | +0.017 [+0.007, +0.028] |

- Alone, the small rerankers lose points, codes most of all (private identifiers 0.918 -> 0.710):
  they don't know what the fast search knows, such as exact codes and file names. Blended, they
  gain a little.
- Almost all of the gain is in **cross-language** questions (28): mMiniLM at 0.25 lifts them
  +0.057 and +0.090 on the two Hebrew sets (both significant); other types stay flat.
- Reading a window around the query's words instead of the chunk's start helped the reranker
  (mMiniLM alone, private set: 0.824 -> 0.863).

**Cross-language only.** A detector (the query's script differs from that of its best match by
meaning, ADR-006 Phase 8 amendment) flags 20 of the 28 cross-language questions and 14 of the
other 305. Reranking only the flagged searches (mMiniLM, 0.25): cross-language 0.692 -> 0.757
(+0.065 [+0.015, +0.123]), all questions +0.006 [+0.001, +0.013]. But a keyword weight of 0.15
on the same flagged searches gives the **same** cross-language score (0.757; the same six
questions move to the top), with no extra time and no extra model. Both together: 0.768.

Kol-Zchut was not run: the go/no-go was settled on the four sets, and it holds no cross-language
questions.

## Consequences
- Searches stay fast (no 0.4 s, no 120 MB model, no "show fast, then reorder" step in the app).
- The roadmap's reranker tasks that only make sense after a go (the switch in the API and UI,
  showing fast results first, a cache of reranked results) are skipped.
- Revisit when a reranker gets much faster on CPU, or the app runs on a GPU: bge-reranker-v2-m3
  blended at 0.5 is the one real gain measured (+0.017), and `rerank_sweep.py` measures a new
  candidate in one command.
- The gains here rest on few questions (28 cross-language, of which about 6 change), so they are
  real but small; a larger cross-language set would make the next measurement sharper.
