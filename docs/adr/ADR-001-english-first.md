# ADR-001 — English first, Hebrew as a dedicated phase

- **Status:** accepted
- **Date:** 2026-12-05
- **Phase:** 0

## Context
The original roadmap made every phase bilingual from Phase 1: Hebrew normalization was bundled with
hybrid search (Phase 3), and Hebrew-specific extraction (windows-1255, reversed Hebrew in PDFs) was part
of the semantic core (Phase 1).

Phase 0 already showed how much Hebrew-specific work there is:
- SQLite FTS5 `remove_diacritics` strips Latin accents but **not** niqqud, so a Hebrew normalizer is
  mandatory for lexical search (`tests/unit/test_sqlite_fts5.py`).
- The dev machine's console uses the Hebrew code page (cp1255), which breaks naive output.
- Reversed Hebrew in PDFs and windows-1255 text files each need dedicated handling and fixtures.

The owner wants a working system as early as possible, then to expand it.

## Options considered
1. **Bilingual from Phase 1** (original plan) — the differentiator is present from the start, but every
   early phase carries Hebrew complexity, and the first working demo arrives later.
2. **English first, Hebrew as a dedicated phase right after the UI** — a complete English system after
   Phase 4; Hebrew + cross-lingual search as Phase 5. Risk: English-only assumptions creep into the code.
3. **English through every feature, Hebrew last** — fastest path to many features, but the main
   differentiator arrives last, and late-added language support tends to need a rewrite.

## Decision
Option 2. Phases 0–4 are English-only; Phase 5 adds Hebrew and cross-lingual search. Later phases
(audio, reranker, query understanding, OCR) cover both languages from the start.

To keep Hebrew an addition rather than a rewrite, these guardrails apply from day one:
- a multilingual embedding model (cross-lingual retrieval comes almost for free);
- a `lang` column in the schema;
- text normalization behind a per-language `Normalizer` interface, applied symmetrically to indexed
  text and queries;
- no Latin/ASCII assumptions: encoding detection, UTF-8 everywhere, `dir="auto"` in the UI.

## Evidence
Not measured — this is a scoping decision. The Phase 0 findings above show the size of the Hebrew work.
Phase 5's evaluation (Hebrew and cross-lingual queries, broken down by language) is where the guardrails
are proven or not.

## Consequences
- A demo-able English system sooner (after Phase 4); the first CV point (Phase 3) is English hybrid search.
- Some Phase 1–3 code will need small changes in Phase 5 (FTS tokenization, snippet highlighting).
  With the guardrails this should be hours, not days.
- The embedding model is chosen on English in Phase 2 and must be re-checked on Hebrew in Phase 5.
- Revisit if Phase 5 turns out to need structural changes to Phases 1–4 code — that would mean the
  guardrails were insufficient.
