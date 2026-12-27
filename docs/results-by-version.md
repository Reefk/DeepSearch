# Results by version

What was measured for each version, as it was written then. The short list is in the
[README](../README.md#measured-results); how these are measured, and their limits, is in [evaluation.md](evaluation.md).

## v0.2.0: the embedding model
`deepsearch eval` scores search quality on a set of questions with graded answers (nDCG@10,
Recall@10, MRR@10, latency) and compares runs; CI fails a change that lowers quality by more than
2 points. Two sets: a committed English test corpus (100 files, 56 questions) and a private one
(~470 of the owner's own files plus synthetic ones, 48 real questions, kept out of git).

| Private set (45 scored questions) | Phase 1 default (multilingual-e5-small) | **v0.2.0 default** (arctic-embed-l v2.0, ONNX int8, 512 dims) |
|---|---|---|
| nDCG@10 | 0.790 | **0.888** |
| Cross-lingual (English question, Hebrew file) | 0.336 | **0.993** |
| MRR@10 | 0.852 | **0.956** |
| Query time, p50 | 21 ms | 26 ms |

Indexing the owner's real folders (1,390 files, dev laptop): estimated ~37 hours before Phase 2's
changes, **47 minutes** after them (ONNX Runtime with int8, copies shared, long files capped),
with an index of 57 MB for 640 MB of files. Details: [ROADMAP.md](../ROADMAP.md) Phase 2 and
[docs/adr/](adr/).

## v0.3.0: hybrid search
The private set grew to 100 questions (exact words, codes, file names, paraphrases, questions
with no answer), and ten ways of searching were compared on one index
([ADR-006](adr/ADR-006-search-mode.md)). nDCG@10:

| Private set (93 scored) | All | Paraphrase | Codes | File names | Cross-lingual | Query p95 |
|---|---|---|---|---|---|---|
| Meaning only (v0.2.0) | 0.733 | **0.902** | 0.643 | 0.274 | **0.993** | 26 ms |
| Words only (BM25) | 0.684 | 0.739 | **0.977** | 0.215 | 0.332 | 5 ms |
| Hybrid, reciprocal rank fusion | 0.850 | 0.853 | 0.859 | **0.835** | 0.582 | 61 ms |
| **Hybrid, min-max fusion (default)** | **0.857** | 0.886 | 0.763 | 0.781 | 0.963 | 59 ms |

Storing chunk text compressed shrank the owner's index from 22.8 to 14.9 MB with no change in
snippet speed ([ADR-018](adr/ADR-018-chunk-text-storage.md)).

## Phase 4 (v0.4.0)
- Warm search through the local service, end to end over localhost: **p50 60.5 ms, p95 94.6 ms**
  (target p50 ≤ 100 ms).
- From Ctrl+Shift+Space to a visible, focused window: **2.6-10.8 ms** (target < 300 ms).
- A fusion fix raised the private set's nDCG@10 from 0.857 to 0.874 ([CHANGELOG.md](../CHANGELOG.md)).

## v0.5.0: Hebrew and cross-language search
Three Hebrew question sets, each answering a different question: committed test files (anyone can
re-run them), the owner's own files (real documents, private), and a public benchmark (volume,
and comparable with published results). Changes carry a 95% range from a paired bootstrap, and
"may be noise" when the range includes 0.

| Set (hybrid search, arctic) | Questions | nDCG@10 | Recall@10 | Across languages |
|---|---|---|---|---|
| Hebrew test files | 28 (8 across languages) | **0.890** (start of phase: 0.834) | 1.000 | 0.729 (0.594) |
| Owner's files, Hebrew questions | 64 (16 across languages) | 0.730 | 0.849 | 0.656 |
| Kol-Zchut (NDCG@20) | 2,949 | 0.342 | 0.473 | — |

- **Prefix rules** ("ובבית" finds "בית"): on Kol-Zchut, keyword search +0.020 nDCG@10
  [+0.014, +0.027]; on the smaller sets the gain is within noise. A model that finds the base word
  (DictaBERT-lex) scored the same on the owner's files at 740 MB and twice the query time, so the
  light rules are the default ([ADR-007](adr/ADR-007-hebrew-keyword-analysis.md)).
- **Backwards Hebrew in PDFs**: 273 of 2,033 Hebrew pages in the owner's PDFs were stored
  backwards; repairing them raised the test files' score from 0.862 to 0.890.
- **Kol-Zchut**, a public Hebrew benchmark (24,486 paragraphs): NDCG@20 **0.340**, or **0.345**
  counting repeated paragraphs once, as the
  [published results](https://github.com/odedia/hebrew-embedding-benchmark) do. Those are 0.333
  for nomic-embed-text-v2-moe, 0.371 for Qwen3-Embedding-8B and 0.465 for Nemotron-3-Embed-8B;
  the last two are far larger models.
- **Model and vector size re-checked on Hebrew:** bge-m3 ties arctic on Kol-Zchut and is within
  noise on the owner's files (0.753 vs 0.730) at twice the indexing time and index size, so arctic
  stays ([ADR-005](adr/ADR-005-embedding-model.md)). Questions across languages are arctic's
  weak spot (bge-m3 +0.14 on both sets that have them): re-checked in v0.7.0. Vectors of 1,024 numbers
  gain +0.004 on Kol-Zchut for twice the size, 256 lose 2-3 points on the owner's files: 512 stays.
- **CI** checks the Hebrew test questions on every push, like the English ones.

## v0.6.0: an index that keeps itself up to date
The owner's files (519 files, 360 MB), arctic int8, on a 16-thread laptop
([ADR-023](adr/ADR-023-incremental-indexing.md)):

| Measure | Before Phase 6 | v0.6.0 |
|---|---|---|
| Searches that find something during the first indexing | 18% | **98%** |
| A saved file found by search | after pressing Update | **4.3 s** |
| App memory while indexing | 3.3 GB | **1.26 GB** |
| Vector index writes per day, 1 GB of text | 18.0 GB | **0.25 GB** (72x less) |
| One edited file: bytes written | 2.8 MB | **0.2 MB** |
| Search p95 while indexing / idle (goal 2x) | 2.52x | 2.29x (228 / 100 ms) |

- **Crash-safe, tested by killing it:** indexing is ended at every risky moment (and 30 times at
  random, nightly); the next run finishes, `doctor` finds no orphans, and search answers exactly
  as on a clean index. The kill tests found one real bug, fixed.
- **Search quality unchanged** with the new indexing: private English nDCG@10 0.876, Hebrew 0.730,
  Kol-Zchut NDCG@20 0.342, all as in v0.5.0.
- **Threads:** each model gets half the cores, so search and the indexing worker fit the CPU
  together. A quarter met the 2x goal (1.84x) but made indexing 47% slower.

## v0.7.0: trust and query routing
Four question sets: the test files and the owner's files, each in English and Hebrew; nDCG@10,
with the paired bootstrap's 95% range ([ADR-024](adr/ADR-024-no-answer-rule.md),
[ADR-006](adr/ADR-006-search-mode.md)).

| Measure | Before | v0.7.0 |
|---|---|---|
| Searches without an answer that say "No results found" (65) | 0% | **37%**, right 83% of the time |
| Searches with a code (66) | 0.828 | **0.931** |
| All searches with an answer (268) | 0.850 | **0.873** (+0.023 [+0.002, +0.044]) |

- **"No results found"** needs two signs together: a word of the search is in none of the files,
  and the best meaning match is weak. No single score worked: codes have low meaning scores and
  common words high keyword scores. It costs answerable searches 0.008 nDCG@10, mostly
  questions across languages, the weakest type (0.721 → 0.692).
- **Codes:** one rule (letters with digits, a `--flag`, snake_case, a version) gives keyword
  search 0.7 of the weight instead of 0.3. Rules for questions, quoted phrases and cross-language
  searches were measured and left out (noise level, or no reliable detector).
- **bge-m3 again**, on top of the routing: a tie overall (+0.009), +0.110 on searches across
  languages (28), at 2x the index size and 1.5x the search time. Arctic stays; the reranker
  (Phase 8) tries first ([ADR-005](adr/ADR-005-embedding-model.md)).

## v0.8.0: the reranker, measured first
The same four question sets, nDCG@10 with the paired bootstrap's 95% range
([ADR-009](adr/ADR-009-reranker.md), [ADR-006](adr/ADR-006-search-mode.md)).

| Option | Time per search (p95, laptop CPU) | All 268 | Across languages (28) |
|---|---|---|---|
| v0.7.0 | ~0.15 s | 0.873 | 0.692 |
| Small reranker (mMiniLM, top 5 files), blended | +0.65 s | 0.880 (+0.007 [+0.000, +0.015]) | +0.057 to +0.090 per set |
| Large reranker (bge-reranker-v2-m3, top 10), blended | ~20 s | 0.889 (+0.017 [+0.007, +0.028]) | +0.090 to +0.112 per set |
| **v0.8.0: keywords weigh less across languages** | **no extra time** | **0.879** (+0.006 [−0.001, +0.014]) | **0.757** (+0.065 [+0.015, +0.123]) |

- **Only 5 files fit the 1-second budget.** Six rerankers were timed; even the smallest scores
  ~8 files a second on a laptop CPU. Alone, every one lost points (codes above all); only a blend
  with the fast score gained, and almost all of that gain was on questions across languages.
- **The cheap fix for the same questions:** when a question's best match by meaning is in the
  other script (Hebrew / English), its words can't match that file's, so keyword search weighs
  0.15 instead of 0.3. It catches 20 of the 28 such questions and 14 others, which don't lose.
- **Also measured and not kept:** bge-m3 on top of the new rule (a tie overall, +0.086 across
  languages, 2x the index; arctic stays), a boost for recent files and a penalty for deep folders
  (flat or worse).

## v0.9.0: a first usability pilot against Windows Search
Twenty "find the file that…" tasks on a made-up demo folder of 128 English and Hebrew files,
each task done in one tool only, two minutes a task (`scripts/usability_kit.py`,
[guide](usability-test.md)). **A pilot with one tester, the developer**, so it leans
toward DeepSearch; a test with other people is still to come.

| Tool | Found | Median time when found |
|---|---|---|
| **DeepSearch** | **9 of 10** | **4 s** |
| Windows Search (File Explorer) | 4 of 10 | 12 s |

- **Hebrew, and Hebrew searches for English files:** DeepSearch 4 of 4, Windows 0 of 4. Windows
  doesn't strip Hebrew prefixes (רכב doesn't match a file named …לרכב) and can't match across
  languages.
- **Windows' finds came from file names**, often after a few tries; it didn't read inside
  Markdown files at all on the test PC.
- **DeepSearch's one miss:** "coffee maker clean" put the coffee grinder's manual first and the
  espresso machine's, the right one, second.

Also in v0.9.0: four small embedding models were 2x+ faster to index, but only one kept the
quality bar, with the smallest speed gain and twice the disk space, so none is offered
([ADR-026](adr/ADR-026-fast-indexing-model.md)). Overlapping extraction with embedding was
measured and not built: embedding is 98.9% of indexing time.

## v0.10.0: photos by what they show
58 public-domain test photos named like a phone names them (`IMG_2034.jpg`), with 60 English and
60 Hebrew questions such as "a dog running in a field", two of them with no right photo (nDCG@10,
the shipped models):

| Photo questions | By name only (v0.9.0) | By what they show (v0.10.0) |
|---|---|---|
| English | 0.041 | **0.898** |
| Hebrew (translated for the photo part) | 0.000 | **0.835** |

On **Crossmodal-3600**, a public set of 3,600 photos from 36 countries with human captions, the
right photo among all 3,600 is first for 52% of English captions and 70% of Hebrew ones
(translated), and in the top 10 for 85% and 94%. Without the translator, Hebrew is close to
useless (16% in the top 10), so translating is what makes Hebrew photo search work. It runs on
GitHub weekly and before each release
([workflow](../.github/workflows/crossmodal.yml)).

Documents didn't lose ground: photos join the list only when they match well, and documents
that clearly match keep the first three places. Before that rule, a photo came first on every
document question once 3,658 photos were indexed. Document questions stay at 0.980 English and
0.872 Hebrew; on the developer's private files, 0.892 (−0.003). A new install's photo search is
also tested every night from the portable zip, which has no PyTorch.

## v0.11.0: types and dates in a search
32 questions such as "invoices from November 2024" and "סיכום פגישה מהשבוע שעבר" (a meeting summary
from last week), on the test files with fixed dates (nDCG@10):

| Filters off | Filters on |
|---|---|
| 0.635 | **0.950** (+0.315, 95% range +0.147 to +0.484) |

This is optimistic: the questions and the rules have the same author, and two bugs were found and
fixed on these questions. A harder check is 2,949 real Hebrew questions (Kol-Zchut), which should
get no filter: 17 did at first, 2 after a fix. Searches without a type or a date score the same as
in v0.10.0 ([ADR-027](adr/ADR-027-filters-in-the-query.md)).
