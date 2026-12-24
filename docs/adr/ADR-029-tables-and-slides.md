# ADR-029 — Excel, CSV and PowerPoint files: a table's first rows, not all of it

- **Status:** accepted (in the Phase 14 plan the owner approved, 2026-12-24)
- **Date:** 2026-12-24
- **Phase:** 14

## Context
Spreadsheets, CSV files and presentations were found by name only. Presentations are ordinary text.
Tables aren't: one data file can hold a million numbers, which would fill the index, take hours to
embed, and could push documents down in the results.

## Options considered
**How much of a table to read**
| | Finds | Cost |
|---|---|---|
| Sheet and column names only | what the table is about, not a person or an item in it | smallest |
| **The first 200 rows of each sheet, with a limit on the text of a file** | that, and the content of most everyday tables | a few chunks a file |
| Everything | every value | no upper limit |

**Which reader for Excel:** python-calamine is faster, but Smart App Control blocks it on Windows.
openpyxl (MIT, pure Python) stops after the rows it is asked for: 1.2 s for a file of two sheets
with 60,000 rows each.

## Decision
- **Excel and CSV:** the first `index.table_rows` (200) rows of each sheet, 50 columns at most, cut
  into blocks of 20 rows. Every block starts with the sheet's name and its first row, usually the
  column names, so a value is found together with what it means.
- **30,000 characters a file.** After that, later sheets give only their name and first row.
- **CSV:** the encoding is detected as for text files, and the separator (comma, semicolon, tab or
  `|`) is the one the first line has most of.
- **PowerPoint:** one piece per slide, with its tables, grouped shapes and speaker notes.
- **A table with a password column isn't read.** Browsers and password managers export passwords as
  CSV, and the index isn't encrypted. The file is still found by its name.
- An Office file that unpacks to more than 500 MB isn't read.
- The readers are loaded when the first such file is read, not when the app starts (0.5 s).

## Evidence
`scripts/bench_tables.py`: the test corpus (128 documents) with 72 made-up tables and presentations
on the same topics added, the hardest case, and 12 questions answered in a file of their own. The
same files, known by name only (before) and read (after); nDCG@10:

| Questions | Default model | multilingual-e5-small |
|---|---|---|
| Answered in a table or presentation (12) | 0.000 -> **1.000** | 0.000 -> 1.000 |
| English documents (70) | 0.967 -> 0.963 | 0.970 -> 0.961 |
| Hebrew and cross-language documents (31) | 0.852 -> 0.829 | 0.773 -> 0.726 |

The documents' losses with the default model come from 7 questions, most of them passed by a table
on their own topic: "how much is the rent" still gives the lease first, but family budget tables
now come before the family budget document. One answer left the first ten (it was 9th). A rule that
moves tables down would undo the point of reading them, so there is none.

The 84 added files made 300 chunks, about 4 each.

## Consequences
- Files already in an index as names only are read at the next check, by themselves.
- A value after row 200 isn't found. `index.table_rows` raises the limit for files read after that.
- Old `.xls`, `.ppt` and `.doc` files, and OpenDocument files, stay name only.
- The quality baselines don't change: the test corpus has no such files.
