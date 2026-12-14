# ADR-002 — Image search becomes a core phase; audio search moves to future additions

- **Status:** accepted
- **Date:** 2026-12-05
- **Phase:** 0
- **Phase numbers updated 2026-12-14 (roadmap reorder).** The order below is the one decided on 2026-12-05; since
  the reorder, image search is Phase 10 and incremental indexing Phase 6 (`ROADMAP.md`).

## Context
The owner's [design doc](../design/model-choices.md) for models and architecture (reviewed on
2026-12-05) starts from image search:
a query like "a dog running in a field" should find photos as well as documents. In the roadmap, image
search was an "(Advanced)" item inside an optional Phase 10 (Images & OCR).

The design doc does not include search inside recordings, which the roadmap had as Phase 7 and as
project goal #2. The doc proposed images as the second step, right after the text core.

## Options considered
1. **Keep the roadmap as it was:** images optional (Phase 10), audio in Phase 7.
2. **Images second, right after the semantic core** (the design doc's order). The visual demo arrives
   earliest, but before the evaluation harness exists (the image model can't be measured), before the
   web UI (no thumbnails), and it pushes back Hebrew (ADR-001).
3. **Images as a core phase right after Hebrew** (Phase 6), and audio moved out of the phase plan to
   "Future additions".

## Decision
Option 3, the owner's decision. The phase order becomes:
0 Infrastructure · 1 Semantic core · 2 Evaluation · 3 Hybrid search · 4 API + UI · 5 Hebrew +
cross-lingual · **6 Image search** · **7 Incremental indexing** · 8 Reranker · 9 Query understanding ·
10 OCR (optional) · 11 Polish & release.

The audio plan is kept, unscheduled, under "Future additions" in `ROADMAP.md`. Planned ADR numbers shift
by one: ADR-003 vector index, ADR-004 chunking, ADR-005 embedding model, ADR-006 fusion, ADR-007 Hebrew
normalization, ADR-008 image model, ADR-009 reranker, ADR-010 rules vs. LLM. This supersedes the audio
part of ADR-001's list of later phases.

## Evidence
Not measured: this is a scoping decision. Image search comes after the evaluation harness (Phase 2) and
Hebrew (Phase 5), so the image model is measured on English and Hebrew queries from the start.

## Consequences
- Project goal #2 changes from "search inside recordings" to "image search by content".
- Text queries and images must share one vector space. EmbeddingGemma 2 is the first image candidate;
  it is also a text candidate in Phase 2, which could give one model for both.
- Incremental indexing moves from Phase 6 to Phase 7 (`v0.7.0`); image search is `v0.6.0`.
- `faster-whisper` leaves the planned stack until audio is picked up again.
- Audio and video files stay findable by name (Phase 3 name indexing).
