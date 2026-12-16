# ADR-010 — Query understanding: rules only, a local AI model only if measured

- **Status:** accepted
- **Date:** 2026-12-16
- **Phase:** 11

## Context
Phase 11 turns a query like "PDFs from last summer about budgets" or "הסיכומים ששמרתי בחודש
שעבר" into search text plus filters (file type, date range). The ROADMAP planned two layers: rules
(word lists for file types and dates, in English and Hebrew) and an optional local LLM (a 1-3B
GGUF model through `llama-cpp-python`, output held to a JSON schema), with the rules as fallback.
This ADR was to choose between them "by accuracy and time cost".

Constraints: everything runs locally on ordinary Windows PCs, not only the dev laptop; search
stays fast (a fraction of a second today); the install stays small; Windows Smart App Control
blocks many unsigned native extensions; results must be explainable and testable.

## Options considered
1. **Rules only** (chosen): word lists in `search/query_words.py`, logic in
   `search/query_parser.py`. Pros: microseconds per query, no download, no new dependency, the same
   answer every time, every case testable. Cons: misses phrasings outside the lists ("around
   Passover", "two summers ago", typos).
2. **Rules + a local LLM for what the rules miss.** Pros: understands free phrasing. Cons: a 1-2 GB
   model on every PC; roughly 0.5-3 s per query on a laptop CPU (estimate from the model sizes, not
   measured here); a compiled dependency that must pass Smart App Control; less predictable output.
3. **LLM only.** All of option 2's costs on every query, and no fast path.

## Decision
Rules only (owner, 2026-12-16). The LLM layer is not built now. It is reconsidered only if the
Phase 9 usability test shows that many real queries carry a date or file type the rules miss; even
then, cheaper fixes come first (more words in the lists, typo tolerance).

The rules are careful by design: a word that may be the topic ("presentation skills", "summer
camp", "budget 2025") stays in the search text unless a clear sign makes it a filter. A missed
filter costs a few extra results; a wrong one would hide the file.

## Evidence
- Practice table (`tests/unit/test_query_parser.py`): about 140 English, Hebrew and mixed cases,
  including traps that must stay unfiltered (סדר היום, ראש השנה, במאי, מיוני); all pass, and the
  dated ones pass on every day of 2027-2028.
- Exam set (`eval/query_parser_cases.yaml`), written before the parser and never used to tune it:
  42/42 (target 90%). Optimistic: the same author wrote the rules and the exam. Real queries from
  other people (Phase 9) are the honest check.
- Dry run on the owner's real index (5,362 files, read-only, counts only, 2026-12-16): every test
  query was understood as intended, and the filter step (`store/filters.py`) took about 18 ms on
  100,000 files.
- Not measured: the LLM's accuracy and speed on this task; no model was downloaded.

## Consequences
- No model, no new dependency, no extra latency: the parser can run on every search.
- Unusual phrasings stay plain search text: never wrong, sometimes less precise. The UI's
  "understood as" line, with an ✕ per filter, lets a user see and undo a filter.
- Revisit after the Phase 9 usability test: count the queries with a date or type the rules
  missed. If it is high, measure word-list growth and typo tolerance first, then an LLM against
  the rules on the same cases (accuracy and p95 latency), and update this ADR.
