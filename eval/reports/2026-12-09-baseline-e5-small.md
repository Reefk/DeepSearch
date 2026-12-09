# Evaluation: baseline-e5-small

- **When:** 2026-12-09T08:58:27+00:00
- **Model:** intfloat/multilingual-e5-small (version 614241f)
- **Vector index:** exact; chunks of 400 tokens, 50 overlap
- **Corpus:** `en`, 100 files, 144 chunks (100 embedded by this run, 9.29 s)
- **Queries:** `fixture-en.jsonl`, 56 (50 scored, 6 without an answer)

## Quality

|  | Queries | Recall@5 | Recall@10 | MRR@10 | nDCG@10 |
|---|---|---|---|---|---|
| All | 56 | 0.953 | 0.990 | 0.962 | 0.947 |

### By query type

| Type | Queries | Recall@5 | Recall@10 | MRR@10 | nDCG@10 |
|---|---|---|---|---|---|
| file_name | 6 | 1.000 | 1.000 | 1.000 | 0.958 |
| identifier | 7 | 0.857 | 1.000 | 0.873 | 0.900 |
| keyword | 12 | 0.958 | 1.000 | 1.000 | 0.978 |
| no_answer | 6 | - | - | - | - |
| paraphrase | 25 | 0.967 | 0.980 | 0.960 | 0.942 |

### By author

| Author | Queries | Recall@5 | Recall@10 | MRR@10 | nDCG@10 |
|---|---|---|---|---|---|
| claude | 48 | 0.964 | 0.988 | 0.967 | 0.959 |
| owner | 8 | 0.896 | 1.000 | 0.938 | 0.882 |

### By language

| Language | Queries | Recall@5 | Recall@10 | MRR@10 | nDCG@10 |
|---|---|---|---|---|---|
| en | 56 | 0.953 | 0.990 | 0.962 | 0.947 |

## Speed

Per query (embedding the query + searching): p50 10.57 ms, p95 12.15 ms.

## Score of the top result

| Queries | Lowest | Median | Highest |
|---|---|---|---|
| With an answer | 0.8013 | 0.8593 | 0.9146 |
| Without an answer | 0.8178 | 0.8344 | 0.8665 |

## Misses

Queries below nDCG@10 0.5, worst first (at most 10).

| Id | Type | nDCG@10 | Query | Expected | Found (top 3) |
|---|---|---|---|---|---|
| en-002 | identifier | 0.301 | OPS-2291 | work/meetings/meeting-notes-q3-planning.txt | work/meetings/meeting-notes-q4-planning.txt, tech/api-design-guidelines.docx, community/school-newsletter-october.docx |
