# ADR-014 — Model licenses: non-commercial models allowed

- **Status:** accepted (owner's decision, 2026-12-06)
- **Date:** 2026-12-06
- **Phase:** 1
- **Phase numbers updated 2026-12-14 (roadmap reorder).**

## Context
Until now every model had to allow commercial use (ROADMAP principles, `THIRD_PARTY.md`, a registry
test), so the index would never need rebuilding for licensing reasons. That ruled out the Jina models
(CC BY-NC 4.0), which are strong candidates for exactly what DeepSearch needs:
- jina-embeddings-v5-text-small: text, Matryoshka 32–1024 (Phase 2 requires Matryoshka);
- jina-clip-v2: text and images in one space, Matryoshka 64–1024, 89 languages, trained on images
  that contain text (Phases 10 and 12);
- jina-reranker-v3: a reranker to compare with bge-reranker-v2-m3 (Phase 8).

DeepSearch is a personal, non-commercial portfolio project.

## Options considered
1. **Keep "commercial use required"** — no licensing risk ever, but these candidates stay out, even if
   they turn out best on our Hebrew and image queries.
2. **Allow non-commercial models, with each license on record** — the widest choice; the cost is
   paid only if the project ever becomes commercial.
3. **Allow them only as an opt-in setting, off by default** — the earlier idea for jina-clip-v2. Keeps
   the default clean, but the best model might never be the default.

## Decision
Option 2 (owner's decision, 2026-12-06). Non-commercial model licenses (such as CC BY-NC 4.0) are
allowed. Every model's source, license and commercial-use flag are recorded in the model registry
(`src/deepsearch/models/registry.py`) and in `THIRD_PARTY.md`.

This covers **models only**. Code dependencies keep the no-GPL-family rule (CLAUDE.md §7); ADR-013 is
the only exception.

## Evidence
A licensing decision, not a measured one. Whether a non-commercial model is actually chosen is decided
by the Phase 2, 8 and 10 comparisons on our own queries.

## Consequences
- If DeepSearch ever becomes commercial, every model whose `commercial_use` flag is false must be
  replaced, which means a full re-index. The flag makes that list easy to produce.
- The registry test now requires a recorded license instead of commercial use.
- CC BY licenses require credit: the README names every non-commercial model in use and its license.
- The repository is public, so other people may install DeepSearch. When the default model is
  non-commercial, the README says so plainly: for example, using it for work may not be allowed.
