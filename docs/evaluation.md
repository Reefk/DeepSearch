# Evaluation

How DeepSearch measures whether search is good, and what the numbers say. How search itself works is in
[architecture.md](architecture.md).

**Contents:** [Why measure](#why-measure) · [The questions](#the-questions) · [The scores](#the-scores) ·
[Is a change real?](#is-a-change-real) · [The quality gate](#the-quality-gate) · [Results](#results) ·
[What was measured and not kept](#what-was-measured-and-not-kept) · [Limits](#limits) ·
[Run it yourself](#run-it-yourself)

## Why measure

Search always returns *something*, so trying a few queries says little: a change that fixes one query can
quietly break ten others. So each choice about ranking is tested on questions with known answers, before
it becomes the default. Several ideas that sounded good were dropped this way.

## The questions

Each question lists the files that answer it, with a grade: **2** is the answer, **1** is partly relevant.
Some questions have no answer on purpose, to test "No results found".

| Set | Questions | Files | Public | What it is for |
|---|---|---|---|---|
| English test files | 88 | 100 made-up documents | yes | Every push |
| Hebrew and cross-language | 45 | 128 (22 Hebrew, 6 mixed, the English ones) | yes | Every push |
| Photos | 60 English, 60 Hebrew | 58 public-domain photos | yes | Every push |
| Types and dates ("invoices from November 2024") | 32 | The test files, with fixed dates | yes | Every push |
| The developer's own files | 100, and 64 in Hebrew | Real documents | **no** | Decisions: real files are messier than made-up ones |
| Kol-Zchut, an Israeli rights website | 2,949 Hebrew | 24,486 paragraphs | yes | Volume, and comparing with published results |
| Crossmodal-3600 | 3,600 captions in each language | 3,600 photos | yes | Photo search at a realistic size |

The questions are of several types, scored apart, because an average hides a lot: exact words, codes, file
names, paraphrases, questions across languages, and questions with no answer.

**Grading the private set.** Nobody can check hundreds of files for each question. So each search method
gives its best results, they are merged into one list per question, and only those are graded
(*pooling*, `eval/pool.py`). Every method adds to the list, so none is punished for finding a file the
others missed.

## The scores

| Score | In plain words |
|---|---|
| **nDCG@10** | Are the best files at the top? It counts the grades and the order of the first ten. The main score |
| **Recall@10** | Of the files that answer the question, how many are in the first ten? |
| **MRR@10** | How far down is the first good result? First place is 1, second 0.5, fourth 0.25 |
| **p50, p95** | The usual time of a search, and that of a slow one |

All quality scores go from 0 to 1. Kol-Zchut's published results use the first 20, so NDCG@20 is given there.

## Is a change real?

With a few dozen questions, a change of 0.01 can be luck. So each comparison comes with a 95% range from a
*paired bootstrap* (`eval/compare.py`): the questions are drawn again 10,000 times, and the range shows how much
the change moves. If the range includes 0, the change may be noise, and it is reported that way.

Example: a lighter keyword weight for questions across languages gave **+0.065, range +0.015 to +0.123**. The
range stays above 0, so it was kept.

## The quality gate

Every push to GitHub indexes the test files, asks the questions and compares the scores with a saved
baseline. **If nDCG@10 or Recall@10 falls by more than 2 points (0.02), the check fails.**

| Baseline | nDCG@10 | Recall@10 |
|---|---|---|
| English documents and photos (`eval/baseline.json`) | 0.926 | 0.947 |
| Hebrew, across languages, and photos (`eval/baseline-he.json`) | 0.797 | 0.845 |
| Types and dates (`eval/baseline-filters.json`) | 0.959 | 0.953 |

- The gate runs on a **small text model** (multilingual-e5-small), about 10 times faster than the one the app
  uses. Its scores are there to notice a drop; they are not the app's scores. Across languages the small
  model is weak (0.246 on 8 questions), which pulls the Hebrew number down.
- A baseline changes only on purpose, in a commit of its own that states the old and new numbers.
- The two large public sets take too long for every push. Kol-Zchut runs before most releases; Crossmodal-3600
  runs every week.

## Results

The largest steps, each measured on the questions that existed at the time. **Rows can't be compared with
each other**: the question sets grew between versions. The [README](../README.md#measured-results) has the
full tables.

| Version | What changed | Questions | Before | After |
|---|---|---|---|---|
| v0.2.0 | A larger embedding model | Private, 45 | 0.790 | **0.888** |
| v0.3.0 | Words and names added to meaning | Private, 93 | 0.733 | **0.857** |
| v0.5.0 | Hebrew word rules, and backwards PDFs repaired | Hebrew test files, 28 | 0.834 | **0.890** |
| v0.7.0 | More weight on words when the query has a code | Queries with a code, 66 | 0.828 | **0.931** |
| v0.8.0 | Less weight on words across languages | Across languages, 28 | 0.692 | **0.757** |
| v0.10.0 | Photos found by what they show | English photo questions, 58 | 0.041 | **0.898** |
| v0.11.0 | Types and dates understood | With a type or date, 32 | 0.635 | **0.950** |

### Why hybrid

The clearest result of the project (v0.3.0, private set, nDCG@10). No single search is good at everything:

| | All | Paraphrases | Codes | File names | Across languages |
|---|---|---|---|---|---|
| Meaning only | 0.733 | **0.902** | 0.643 | 0.274 | **0.993** |
| Words only | 0.684 | 0.739 | **0.977** | 0.215 | 0.332 |
| **Both, with names** | **0.857** | 0.886 | 0.763 | 0.781 | 0.963 |

### On public sets

- **Kol-Zchut:** NDCG@20 **0.342** with hybrid search. Counting repeated paragraphs once, as the published
  results do, meaning search alone gets 0.344 and hybrid 0.346. [Published results](https://github.com/odedia/hebrew-embedding-benchmark) are 0.333 for
  nomic-embed-text-v2-moe, 0.371 for Qwen3-Embedding-8B and 0.465 for Nemotron-3-Embed-8B; the last two are
  far larger models. The score has stayed at 0.341-0.342 since v0.5.0: later work on speed, size
  and new features did not cost quality here.
- **Crossmodal-3600:** the right photo of 3,600 is in the first ten for 85% of the English captions and 94% of
  the Hebrew ones. Without translating the Hebrew first it was 16%.

## What was measured and not kept

| Idea | What happened | Record |
|---|---|---|
| A reranker | The small one gained 0.007 and added 0.65 s to a search. The large one gained 0.017 and took about 20 s | [ADR-009](adr/ADR-009-reranker.md) |
| Another embedding model (bge-m3) | A tie overall, at twice the index size | [ADR-005](adr/ADR-005-embedding-model.md) |
| A model for Hebrew base words | The same score as simple prefix rules, for 740 MB more | [ADR-007](adr/ADR-007-hebrew-keyword-analysis.md) |
| Smaller, faster embedding models | Only one of four kept the quality, and it gained the least speed | [ADR-026](adr/ADR-026-fast-indexing-model.md) |
| A boost for recent files | The same or worse on the private questions; only 6 of 333 questions ask for something recent | [ROADMAP](../ROADMAP.md), Phase 8 |

## Limits

- **The committed sets are small and mostly made up.** The documents are synthetic, and most of the questions
  were written by an AI assistant that had read them. Their high scores show that nothing broke, not that search is
  nearly perfect.
- **The private set is one person's files.** Its results can't be checked by others, and other people's files may
  behave differently.
- **Types and dates** were tested on questions by the same author as the rules, so 0.950 is optimistic.
- **Questions across languages** are few (28 in all the sets together) and still the weakest type.
- **"No results found"** catches 37% of the questions without an answer. When it appears, it is right 83% of the
  time.
- The test against Windows Search had one tester, the developer. It is a pilot, not a study.

## Run it yourself

```bash
# English, Hebrew and photo questions, on the committed test files
uv run python -m deepsearch eval --queries eval/queries/fixture-en.jsonl --corpus tests/fixtures/corpus/en
uv run python -m deepsearch eval --queries eval/queries/fixture-he.jsonl --corpus tests/fixtures/corpus
uv run python -m deepsearch eval --queries eval/queries/images-en.jsonl --corpus tests/fixtures/images/photos

# Compare two runs: every score, the change and its 95% range
uv run python -m deepsearch eval compare old.json new.json

# Another configuration, for example meaning only
uv run python -m deepsearch eval --queries eval/queries/fixture-en.jsonl --corpus tests/fixtures/corpus/en \
  --config eval/configs/ablation/semantic.yaml
```

Each run writes a report, as Markdown to read and as JSON to compare. To test your own files, write questions in
the same form as `eval/queries/fixture-en.jsonl`; the fields are described in `src/deepsearch/eval/queries.py`.
