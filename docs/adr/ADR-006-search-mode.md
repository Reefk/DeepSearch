# ADR-006 — Hybrid search with min-max fusion is the default

- **Status:** accepted
- **Date:** 2026-12-12
- **Phase:** 3

## Context
Phase 3 added keyword search (SQLite FTS5, BM25) and name search (file names by word and by
3-letter piece, typos included) next to Phase 2's meaning search. It also added three ways to
combine their lists (`search/fusion.py`). Until now the default stayed meaning search alone, as
in Phase 2, until an evaluation picked one.

The searches fail in different places:
- Meaning search misses exact codes (`W-33901`, `RFC 4180`) and file names.
- Keyword search misses questions put in other words, and questions in another language.
- Name search is the only way to find a file whose text isn't read (a photo, a zip).

Constraints: everything runs locally on a laptop CPU, and a search should stay well under 100 ms
once the model is loaded.

## Options considered
1. **Meaning search only** (the Phase 2 behaviour): the best on paraphrase and cross-lingual
   questions, but weak on codes and blind to files without text.
2. **Keyword + name search, no model:** fast and strong on exact words, codes and names, but poor
   on paraphrases and useless across languages (this English-first index has no translation).
3. **Hybrid, reciprocal rank fusion (RRF):** the common default elsewhere, and needs no tuning.
   But it adds ranks equally, so a list that is confidently wrong counts as much as one that is
   right. On cross-lingual questions keyword and name search return noise, and it drags meaning
   search's correct answers down.
4. **Hybrid, z-score fusion:** keeps meaning search's strengths. But the name list is short, and
   a z-score in a short list can't get high, so file names barely help.
5. **Hybrid, min-max fusion** (chosen): each list is scaled to 0..1 and then weighted. Meaning
   gets 1 minus the keyword weight; keywords and names get 0.3 each.

## Decision
`search.mode: hybrid`, `search.fusion: linear` (min-max), `lexical_weight: 0.3`,
`name_weight: 0.3`. `deepsearch search --mode` and `config.yaml` still choose any other mode.

## Evidence
Private test set: 100 questions over 519 of the owner's files (472 with text and 47 by name
only). The model is Arctic-l through ONNX int8, and every variant uses the same index. Ten
variants were run with `deepsearch eval --index` (configs in `eval/configs/ablation/`).
nDCG@10:

| Variant | All | Paraphrase | Keyword | Identifier | File name | Cross-lingual | Owner's 12 |
|---|---|---|---|---|---|---|---|
| Meaning only | 0.733 | 0.902 | 0.895 | 0.643 | 0.274 | 0.993 | 0.836 |
| Keywords only | 0.684 | 0.739 | 0.896 | 0.977 | 0.215 | 0.332 | 0.590 |
| Keywords + names | 0.823 | 0.757 | 0.927 | 0.926 | 0.827 | 0.332 | 0.590 |
| Hybrid RRF | 0.850 | 0.853 | 0.897 | 0.859 | 0.835 | 0.582 | 0.709 |
| Hybrid z-score (0.15) | 0.763 | 0.900 | 0.909 | 0.710 | 0.357 | 0.992 | 0.819 |
| Hybrid min-max (0.15) | 0.852 | 0.900 | 0.910 | 0.713 | 0.772 | 0.977 | 0.814 |
| **Hybrid min-max (0.3)** | **0.857** | 0.886 | 0.912 | 0.763 | 0.781 | 0.963 | 0.815 |

- **Names:** without them, every hybrid scores 0.73–0.74 and file-name questions 0.27.
- **A fix the ablation found:** a file with no text was first marked down by the meaning and
  keyword lists, which can never hold it. Fixing that (`e239785`) took min-max from 0.744 to
  0.852.
- **Speed:** p95 59 ms per query, against 26 ms for meaning search alone.
- **The CI test corpus** (e5-small, 56 questions): nDCG@10 went from 0.946 to 0.961. Recall@10
  stayed at 0.990. Paraphrase questions fell from 0.942 to 0.923.

Limits of the evidence:
- 81 of the 93 scored questions were written by Claude after reading the files, which favours
  exact words.
- On the owner's own 12 questions, meaning search alone is slightly ahead (0.836 against 0.815),
  which is too few to separate them.
- The weights were tuned on the same 100 questions, so 0.857 is a little optimistic.
- Not measured: BM25 with stemming or stopword lists. Neither exists in the analyzer, so there
  was nothing to compare.

## Consequences
- **Gains:** every search finds files by name, files without text included. Codes and IDs are
  found much more often.
- **Cost:** search loads the model, as meaning search did, and takes about twice as long per
  query. Keyword-only search (`--mode lexical`) stays available without the model.
- **Weakest spot:** codes. Keyword search alone gets 0.977 on identifiers, the hybrid 0.763.
  Adapting the weights to the query (more weight on words when it looks like a code) is a
  possible next step, measured before it is adopted.
- **Revisit:**
  - when Hebrew queries arrive (Phase 5): the keyword list is still per-language;
  - after the owner adds more of his own questions;
  - after a model change.

## Amendment (2026-12-12, Phase 4): a fusion fix raised the default to 0.874
Building the local service exposed a fusion bug. A file missing from a list counts as that list's
lowest value, but when every value in a list is equal (one result, say a name that matches one
file), that lowest value is the top value. So every missing file got the same full credit as the
match, and the list changed nothing. Now a missing file counts one unit below in that case (min-max
0 below 1; z-score -1 below 0).

Same index, same settings (private set, 100 questions, nDCG@10): **0.857 -> 0.874**. File names
0.781 -> 0.828, codes 0.763 -> 0.803, keywords 0.912 -> 0.917; paraphrase and cross-lingual
unchanged. CI set (e5-small): 0.961 -> 0.960 (noise), MRR 0.967 -> 0.977. The default stays the
same; the ablation's other variants weren't re-run.

## Amendment (2026-12-14, Phase 5): checked on Hebrew questions, the default stays
Every fusion method was run on three Hebrew question sets, and on the 100 older private questions
to catch losses elsewhere. The rule was set before the runs: a method replaces the default only if
its 95% range (paired bootstrap) is fully above 0 on Kol-Zchut or the private Hebrew questions, and
it loses nothing clearly elsewhere. nDCG@10, except Kol-Zchut, which has no name search:

| Method (keyword and name weight) | Kol-Zchut NDCG@20 | Private Hebrew | Hebrew test files | Private, older 100 |
|---|---|---|---|---|
| **Min-max 0.3 (default)** | 0.340 | 0.730 | 0.890 | **0.876** |
| Min-max 0.15 | 0.344 | 0.743 | 0.898 | 0.869 |
| Z-score 0.3 | 0.340 | 0.754 | 0.891 | 0.773 |
| Z-score 0.15 | **0.344** | **0.757** | 0.908 | 0.765 |
| RRF | 0.290 | 0.612 | 0.725 | 0.853 |
| Meaning only | 0.340 | 0.731 | **0.909** | 0.733 (2026-12-12) |

Questions: 2,949 / 60 scored / 26 scored / 93 scored.

- **RRF is clearly worse** on every Hebrew set: Kol-Zchut -0.050 [-0.056, -0.043], private Hebrew
  -0.118 [-0.191, -0.051].
- **A keyword weight of 0.15 gains a little on Kol-Zchut:** min-max +0.004 [+0.001, +0.007] NDCG@20
  (at nDCG@10 the range touches 0). But it loses on codes: older questions 0.804 -> 0.729
  [-0.148, -0.004], private Hebrew 0.875 -> 0.638 (4 questions). So it fails the rule.
- **Z-score loses file names:** 0.828 -> 0.357 (weight 0.15) and 0.393 (0.3) on the older questions.
- **Cross-language questions want less keyword weight:** on the private Hebrew set min-max gives
  0.656 at weight 0.3 and 0.764 at 0.15 [+0.031, +0.195], the same as meaning only; the test files
  agree (0.729 -> 0.794). The words of a question in one language are mostly noise in the other.

No single weight suits both codes and cross-language questions. That is a case for weights per query
(Phase 7), not for another fixed weight.

## Amendment (2026-12-16, Phase 7): a heavier keyword weight for queries with a code
The Phase 5 amendment ended with "no single weight suits both codes and cross-language
questions". Phase 7 tried weights per query (`search/routing.py`). First the keyword weight was
swept from 0.1 to 0.9 on the four test sets (shipped model, arctic-embed-l-v2.0 at 512 dims; 268
scored queries, after 25 public and 14 private code queries were added). nDCG@10 pooled by type:

| Type (queries) | 0.1 | 0.3 | 0.5 | 0.7 | 0.9 |
|---|---|---|---|---|---|
| Identifier (66) | 0.716 | 0.809 | 0.906 | 0.942 | 0.945 |
| Cross-lingual (28) | 0.770 | 0.692 | 0.559 | 0.421 | 0.294 |
| Paraphrase (90) | 0.849 | 0.855 | 0.829 | 0.762 | 0.721 |
| Keyword (50) | 0.924 | 0.936 | 0.954 | 0.948 | 0.955 |
| File name (34) | 0.853 | 0.858 | 0.863 | 0.858 | 0.831 |

Each candidate rule was then judged by whether it can be detected from the query alone and what
it gains:

- **Code -> keyword weight 0.7: kept** (`search.code_lexical_weight`, on by default). A query
  holds a code when a word mixes Latin letters and digits (`INV-2024-11`, `E35`, `WPA3`), or is a
  `--flag`, a snake_case name or a dotted version (`2.18.3`). It catches 57 of the 66 identifier
  queries; of the 9 other queries it catches, one file-name query loses 0.06. Real runs:

  | Set | Fixed 0.3 | Routed |
  |---|---|---|
  | English test files | 0.942 | 0.980 |
  | Hebrew test files | 0.839 | 0.859 |
  | Private | 0.840 | 0.896 |
  | Private Hebrew | 0.733 | 0.717 |

  Pooled: **+0.031 [+0.012, +0.050]** (paired bootstrap, 95%); 18 queries better, 2 worse, and
  no plain query changes. The private Hebrew loss is one query: a Hebrew question around a hex
  error code, where two common Hebrew words outscore the one rare code in BM25, so the heavier
  keyword list puts the wrong files first. That is a keyword-search weakness (any word can match,
  so many common ones beat one rare one), left as a follow-up. 0.9 scored about the same as 0.7
  (0.8734 vs 0.8725 pooled); 0.7 keeps more of the meaning list for the words around the code.
- **Cross-language -> 0.1: left out.** Cross-language questions do best at 0.1, but no detector
  was good enough. "A query word is in no file" barely separates them: the words usually exist
  somewhere. "The query's script differs from the language of its top results" catches 7 of 28
  and flags 14 others: +0.0001 [-0.003, +0.004]. Even a perfect detector would add only +0.008
  pooled, since there are few such questions.
- **Questions -> 0.1** (+0.004) **and long queries -> 0.1** (+0.005): left out, noise level.
- **Quoted phrases: not measured.** One test query has quotes.

The weights were chosen on the same queries they are scored on, so the gains are a little
optimistic; the public and private sets agreed on the code weight (0.7-0.9 best on both), which
makes overfitting less likely. RRF has no keyword weight, so routing applies only to min-max and
z-score fusion; `search.routing: false` turns it off. Reports list each query's route and a
"By route" table.

## Amendment (2026-12-17, Phase 8): less keyword weight for cross-language queries
Phase 7 left this rule out for want of a detector. Phase 8 tried the one the roadmap proposed:
compare the query's script with that of its **best match by meaning** (not the top fused
result, which depends on the keyword weight itself). A query crosses when one is Hebrew and the
other English (`text/lang.detect`); mixed text, or text without letters, never does. A query
with a code stays a code.

On the four test sets it flags 20 of the 28 cross-language questions, and 14 of the other 305
(the Phase 7 rule: 7 and 14). The rule has no setting to tune; looking deeper than the top match
(3, 5 or 10 passages) caught fewer. A flagged query weighs keywords **0.15**
(`search.cross_lexical_weight`). Real runs (shipped model, same cached indexes as the v0.7.0
release check):

| Set | v0.7.0 | With the route |
|---|---|---|
| English test files | 0.980 | 0.980 |
| Hebrew test files | 0.859 | 0.872 |
| Private | 0.896 | 0.896 |
| Private Hebrew | 0.717 | 0.737 |

Pooled by type: cross-language **0.692 -> 0.757 (+0.065 [+0.015, +0.123])**; paraphrase −0.002
[−0.014, +0.009]; codes, keywords and file names unchanged. All 268: +0.006 [−0.001, +0.014].
33 queries take the route. 0.1 scored the same as 0.15 on the flagged queries; 0.15 is the
smaller change. A reranker on the same flagged queries gains the same and costs 0.4 s (ADR-009).
The CI model (e5-small) scores the same as before on its two baselines: its cross-language
matches are too weak for the route to move them.
