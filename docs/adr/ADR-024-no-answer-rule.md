# ADR-024 — "No results found": a missing word and a weak meaning match

- **Status:** accepted
- **Date:** 2026-12-16
- **Phase:** 7
- **Decided by:** the owner (the rule, the cut-off 0.33 as the "sweet spot", reading the acceptance
  over all answerable queries, and a cut-off for the CI model; 2026-12-16)

## Context
Search always showed its best matches, even when nothing in the files answers the query: "how to
tune a piano" on a folder of recipes and invoices still listed ten files. The roadmap asks for "No
results found" below a minimum score, using raw scores (min-max fusion is relative per query, so
the top fused result always looks strong), with no more than 0.01 lost in nDCG@10 on answerable
queries.

The research radar (2026-12-16) warned that the top score alone is a weak sign of "no answer" in
recent papers. So `eval` first recorded several signs per query (`search/trust.py`, `5bece90`) and
the queries without an answer grew to 65 (32 on the public test corpus, 33 on the owner's files),
most of them near misses written to be hard. The rule was chosen from the numbers on four sets:
English and Hebrew, public and private (294 queries, 229 with an answer).

## Options considered
**One raw signal** (top cosine, top BM25, the gap between the top cosine and the next ten, whether
meaning and keyword search agree, the fused score): none catches more than 9% of the queries
without an answer within the budget. Two reasons, measured:
- **Codes** (`INV-2024-11`) get very low cosines (19 of the 40 lowest-cosine answerable queries),
  so any meaning cut-off hides them; keyword search finds them.
- **BM25 is high for common words** ("invoice", "report"), answer or not.

**Word coverage** (new): the share of the query's words found anywhere in the index (a Hebrew word
counts as found through its prefix variants). 54 of 65 queries without an answer have a word that
is in no file, but so do 29% of the answerable ones (paraphrases), so it can't decide alone.

**Coverage and meaning together**, three shapes:
1. Best-passage coverage + cosine: up to 26%, but tuned on the private sets it lost 0.058 on the
   public Hebrew set: it doesn't carry over.
2. Index coverage (as a share) + cosine: 25%, and the same cut-offs whether tuned on the public
   sets or on all four.
3. **A word in no file + cosine below a cut-off** (chosen): the same results as 2 with one number to
   tune instead of two, and easy to explain.

**Where to put the cut-off** (arctic, 512 numbers, on all four sets):

| Cut-off | Caught (of 65) | Answerable hidden | nDCG@10 lost, all 229 | Worst single set |
|---|---|---|---|---|
| 0.284 | 25% | 1 (scored 0) | 0.000 | 0.000 |
| **0.33** | **37%** | 3 cross-language | 0.0035 | 0.019 |
| 0.339 | 45% | 3 cross-language | 0.0035 | 0.019 |
| 0.345 | 45% | + a paraphrase | 0.008 | 0.020 |
| 0.36+ | 54%+ | 6+ | rising fast | 0.058 |

From 0.29 to 0.339 the cost stays the same three cross-language questions (a Hebrew question whose
answer is an English file: its Hebrew words are naturally in no file), while the catch grows; from
0.345 real paraphrases get hidden. Protecting cross-language questions by the language of the top
result was tried and didn't help (the top result's language is an unreliable sign).

## Decision
Say "No results found" when **a word of the query is in none of the files and the best meaning
match has a cosine below the model's cut-off**: **0.33** for the shipped model
(snowflake-arctic-embed-l-v2.0 at 512 numbers), 0.015 below the point where paraphrases start
being hidden (cut-offs moved about that much between sets in the cross-check). The closest matches
stay one click away ("show closest matches"), and files found by name are still listed.

- **Per model and vector size** (`search/trust.py`, `CUTOFFS`): a model or size without a measured
  cut-off has no rule and shows results as before. Re-calibrate on every model change.
- **The CI model** (multilingual-e5-small) gets **0.82**, measured on the public sets and kept low
  on purpose (safe up to 0.8315): CI runs the "No results found" path on every push.
- **Acceptance read over all answerable queries together** (owner, 2026-12-16): nDCG@10 drops by
  0.0035. Per set, the small public Hebrew set loses 0.019 (one half-found question of 26).
- A switch, `search.no_answer` (on by default).

## Evidence
- Calibration: `eval` reports of 2026-12-16 on the four sets (the private ones in
  `eval/private/reports/`, not committed), with the signals `5bece90` added.
- Cross-check: tuned on the public sets only, the cut-off is the same (0.286 for the strict version)
  and the private sets lose nothing; tuned on the private sets, a looser cut-off (0.35) loses 0.02
  on the public ones.
- Answerable quality is unchanged otherwise (private English 0.876, Hebrew 0.730; test corpus
  0.973 / 0.890, shipped model).

## Consequences
- Clearly unrelated queries ("how to tune a piano", a code that doesn't exist) say "No results
  found". **Near misses stay**: "kitten care" next to a puppy file is close in meaning, and no raw
  score separates it. That is input for Phase 8: a reranker reads the query and the passage
  together and may catch them.
- About 1 in 100 answerable queries is hidden, mostly cross-language questions whose results were
  already weak; the link shows them.
- One more keyword lookup per query word (each stops at the first match).
- Every new model, or a new vector size (Phase 13's storage profiles), needs its cut-off measured
  before the rule works for it.

## Follow-up (2026-12-16, owner): a code written inside a path or link
New identifier queries on the owner's files showed the rule hiding 3 codes that are in a file,
written inside a longer token: `r/f_login1004/login_desktop`, `S4/S19-MaxPositionSize`. The
keyword index kept only the whole joined form and the small pieces, so the code itself was a
"missing word". Fix: each part between slashes is also indexed whole (`text/english.py`, keyword
analyzer `words-3`; the index rebuilds itself in seconds). Owner's choice over loosening the rule,
which would also stop catching codes that don't exist (their pieces are all somewhere).

Measured (shipped model): private English 0.827 -> 0.840, its identifiers 0.634 -> 0.686, 2 of
the 3 no longer hidden; the other sets and the no-answer catch unchanged; CI baselines unchanged.
Cost: 0.36% more words in the keyword index. Still hidden: `arXiv 1610.02413`, whose file has
`1610.02413v1`.

## Amendment (2026-12-22): a name with every word is an answer
The rule hid every result for "recipe", though four files have the word in their name: no text says
"recipe", and one word is weak by meaning. It now never hides when a file's name has every word of
the query. Public questions: as many unanswerable ones caught as before (9 of 18 English, 4 of 14
Hebrew). Found while testing filters ([ADR-027](ADR-027-filters-in-the-query.md)).
