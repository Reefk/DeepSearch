# ADR-007 — Hebrew keyword search: prefix rules by default, a lemma model as an option

- **Status:** accepted (prefixes). The rest of the Phase 5 analyzer ablation (letter trigrams,
  English stemming, fusion on Hebrew) will be added here when it is measured.
- **Date:** 2026-12-14
- **Phase:** 5

## Context
Hebrew glues short words to the front of the next one: ו "and", ה "the", ב "in", כ "as", ל "to",
מ "from", ש "that", and combinations such as "וכשב". Keyword search (SQLite FTS5, BM25) matches
whole words, so "בית" (house) does not find "ובבית" (and in the house). Hebrew also has spelling
variants: niqqud, final letters (ם ן ץ ף ך), geresh and gershayim (צה"ל / צה״ל), maqaf.

Constraints: local and CPU only; no GPL/AGPL code (HebMorph is AGPL, and Snowball has no Hebrew
stemmer); the index and the query must go through the same function (symmetric); one chunk
can mix Hebrew, English and codes (decided 2026-12-13: each word is treated by its own script).

## Options considered
1. **No prefix handling** (spelling cleanup only). Cheap, but a word with a prefix is never found.
2. **(A) Prefix rules** (`search.hebrew_prefixes: rules`). Each Hebrew word is indexed as itself
   plus every form with an allowed prefix removed: ו first, then ש / כש / מש, then ב כ ל מ ה / מה;
   at most 3 letters removed, at least 2 left. An exception list stops wrong cuts (מים, משה...).
   No model, about 60 lines. It adds some noise: a word whose first letter only looks like a
   prefix gets an extra form.
3. **(B) A lemma model** (`search.hebrew_prefixes: model`): adds each word's base form, read in
   context by DictaBERT-lex (CC BY 4.0, ~740 MB). It also handles endings and words that rules
   cannot tell apart. Costs a large download, slower queries, minutes to index.
4. **Letter trigrams** (FTS5 `trigram`): no language knowledge, tolerant of typos, larger index.
   Not measured yet (see Status).

## Decision
**A, prefix rules, is the default.** B stays as a setting, `model`, for anyone who wants to try
it; `none` stays for ablations. The keyword index records which mode built it and rebuilds itself
when the setting changes.

## Evidence
Arctic-l ONNX int8, hybrid search as shipped; only the keyword analyzer changes (the vectors are
reused). nDCG@10:

| Question set | none | A rules | B model |
|---|---|---|---|
| Synthetic Hebrew fixtures, 28 q (`eval/queries/fixture-he.jsonl`) | 0.834 | **0.862** | 0.847 |
| Owner's private Hebrew set, 64 q (60 scored)* | 0.712 | 0.733 | **0.744** |
| — paraphrase (26) | 0.655 | 0.704 | **0.741** |
| — cross-lingual (16) | 0.614 | **0.637** | 0.614 |
| — file name (6) | **0.830** | 0.772 | 0.785 |
| — keyword (8) / identifier (4) | 0.919 / 0.875 | same | same |
| Owner's private English set, 100 q | 0.874 | 0.874 | 0.874 |

\* 44 questions drafted by Claude and 20 added later, all checked and edited by the owner.

Cost, on the owner's 472 files: A makes the keyword index 11% bigger (2.84 → 3.14 MB) and is
built in seconds. B needs a 740 MB model, the query p50 goes from ~39 to ~82 ms, and rebuilding
the keyword index takes about 6.5 minutes.

Reading: both A and B clearly beat no prefixes. B is 0.011 ahead of A on the private set and
0.015 behind on the fixtures; with 60 and 28 questions, differences this small are noise. For
the same quality, A is far cheaper and has no model to download.

## Consequences
- Hebrew words with prefixes are found by keyword search, with no new dependency. English
  results don't change.
- Both A and B score file-name questions lower than no prefixes (0.830 → ~0.78). Name search
  has its own index (no prefixes), so the cause is likely extra keyword matches pushing files
  down. To look into in the Phase 5 ablation.
- B's model is downloaded only if someone chooses `model`; `THIRD_PARTY.md` lists it. Its
  `use_lexicon` mode is not used: the wordlist behind it is CC BY-NC 4.0.
- Revisit when the Kol-Zchut benchmark (thousands of Hebrew questions) is in: with that many
  questions, a 0.01 difference between A and B can be told from noise.

## Re-check with the paired bootstrap (2026-12-14)
`deepsearch eval compare` now gives each change a 95% range from a paired bootstrap (ROADMAP
Phase 5). The runs above, re-read with it (nDCG@10, change and range):

| Comparison | Owner's Hebrew set, 60 scored | Hebrew fixtures, 28 |
|---|---|---|
| none → A rules | +0.021 [−0.013, +0.063] | +0.028 [+0.000, +0.066] |
| A rules → B model | +0.011 [−0.011, +0.037] | −0.015 [−0.043, +0.000] |

So the small sets could not prove "A and B clearly beat no prefixes" (Reading, above): every
range reaches 0. They do confirm that A and B are a tie, so the decision (A, the cheaper) stands.

The Kol-Zchut benchmark (2,949 Hebrew questions; vectors reused, only the keyword index rebuilt)
settles the first question:

| none → A rules, Kol-Zchut | nDCG@10 | Recall@10 |
|---|---|---|
| Keyword search only | +0.020 [+0.014, +0.027] (0.125 → 0.145) | +0.034 [+0.023, +0.046] |
| Hybrid, as shipped | +0.004 [+0.000, +0.007] (0.314 → 0.318) | +0.004 [−0.002, +0.009] |

Prefix rules clearly help Hebrew keyword search; in hybrid search the gain is small (its questions
are reworded, so meaning search does most of the work) but not below zero. B was not run on
Kol-Zchut: its model would take hours on 24k paragraphs, and A vs B is already a tie.
