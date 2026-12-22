# ADR-027 — Types and dates in a query are filters, and a filter never hides a file silently

- **Status:** accepted
- **Date:** 2026-12-22
- **Phase:** 11

## Context
The rules of ADR-010 read a file type and a date out of a query: "PDFs from last week about taxes"
is the text "taxes", the type PDF and seven days. This ADR says what search does with them. The
risk is one-sided: a filter that is missed costs a few extra results, a wrong one hides the file.

## Decision (owner, 2026-12-22)
1. **A date is a filter only next to a clear sign that it is about the file**: "from", "saved",
   "last changed", a word for a file. "Electricity use in January" stays search text. So does a
   date in a question (a "?" anywhere, or a question word first), unless the query names a file type
   or says "I saved". In a query over 12 words, a loose word such as "documents" is no type either.
2. **Filter before ranking.** All four searches (meaning, words, names, photos) rank only the files
   asked for. Ranking first and filtering the top 50 afterwards would lose files that rank 51st.
3. **Related types follow.** "PDF" also shows Word and other text documents. They come after the
   PDFs that match well, but before PDFs that don't.
4. **Nothing is hidden silently.** Up to 3 good matches the filter leaves out are listed under
   "Outside this filter", and each filter has an ✕ that turns it back into words.
5. **A query that is only filters** ("PDFs from last week") lists the files newest first.
6. The type menu wins over a type in the query. `search.understand: false` switches it all off.

### A change to the "No results found" rule (ADR-024)
Once "from yesterday" is a filter, "recipe from yesterday" searches for one word. One word is always
weak by meaning, and "recipe" is only in the files' names, so the rule hid the very file asked for.
Searching for "recipe" alone had the same fault since v0.7.0. The rule now never hides when **a
file's name has every word of the query**.

## Options considered
- **Hide everything outside the filter**: simplest, but one wrong date and the file is gone.
- **Only raise matching files in the ranking**: never hides, but "PDFs from last week" would still
  show other files among them.
- **Never say "No results found" with a filter**: also fixes the recipe case, but "unicorn breeding
  from last month" would show whatever was saved last month.

## Evidence
32 questions with a type or a date, 23 English and 9 Hebrew (`eval/queries/filters.jsonl`), on the
test corpus with fixed file dates (`eval/filter-dates.yaml`), shipped model:

| | nDCG@10 | Recall@10 |
|---|---|---|
| Filters off | 0.635 | 0.734 |
| Filters on, first version | 0.824 | 0.859 |
| Filters on, after the two fixes | 0.950 | 0.953 |

- Off to on: +0.315 nDCG@10, 95% range +0.147 to +0.484.
- The two fixes are the change to ADR-024 and "before PDFs that don't" in point 3. Both were found
  on these same questions, and the questions, the dates and the rules have one author, so **0.950 is
  optimistic**. The fixes are general rules, with no number tuned to the questions.
- The changed rule hides as many unanswerable public questions as before (9 of 18 English, 4 of 14
  Hebrew), and no more answerable ones.
- One question scores 0 on purpose: "sourdough recipe from last month", for a file from 2024. It is
  the first file under "Outside this filter", which the score counts as after the list.
- **Questions from real people** (Kol-Zchut, 2,949 in Hebrew, not written by us): the first version
  made a filter for 17, nearly all wrong ("from the first day" read as today); 5 scored lower and 1
  higher. The two rules about questions and long queries came from this; 2 filters are left, and
  neither changed its question's score.
- Parser: 42/42 on the exam set, 27/27 on traps written before the date rule (12/27 before it).
- Speed on 6,000 made-up files: a PDF filter adds about 5 ms; one that keeps nearly every file, 32.

## Consequences
- The quality gate now answers questions as the app does, filters included, and the filter
  questions have a baseline of their own (`eval/baseline-filters.json`).
- Dates are the file's last change, so a copied or re-downloaded file has a new date.
- "Photos of the dog" finds photos but shows a list; the grid needs the Images filter.
- Phrasings outside the word lists stay search text (ADR-010).
