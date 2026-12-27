# Claude alone and Claude with DeepSearch

Does DeepSearch save an AI assistant time and tokens when it looks for a file? The same Claude searched for the
same files twice: **alone**, with its own tools (Bash, Grep, Glob, Read), and **with the same tools plus
DeepSearch** ([how to connect it](ai-assistants.md)). Measured on 2026-12-27.

## Results

| 25 searches in each folder | Claude alone | Claude with DeepSearch | Difference |
|---|---|---|---|
| **A real folder, 26,702 files** | | | |
| Files found | 15 of 25 | **21 of 25** | +6 |
| Stopped after 60 seconds | 5 | **0** | |
| Time, all searches | 830 s | **310 s** | **63% less** (51 to 72%) |
| Tokens, all searches | 2.70 million | **1.30 million** | **52% less** (37 to 63%) |
| **A small folder, 1,859 files** (public and made-up) | | | |
| Files found | 25 of 25 | 25 of 25 | same |
| Time, all searches | 250 s | **158 s** | **37% less** (24 to 47%) |
| Tokens, all searches | 1.18 million | **0.85 million** | **28% less** (14 to 40%) |

In brackets: where the true saving probably is (95% interval, from resampling the 25 questions). Tokens are all
tokens Claude processed, those read from its cache included. Without the cached ones the saving is 36% in the real
folder and 21% in the small one.

## By kind of search
Average for one search, alone → with DeepSearch.

| Kind | Real folder: found | Real folder: time | Small folder: time |
|---|---|---|---|
| Exact words, or the file's name | 3 → 4 of 5 | 27 → 11 s | 5 → 4 s |
| By meaning, or in Hebrew | 5 → 7 of 7 | 32 → 9 s | 11 → 7 s |
| A question in the other language | 2 → 2 of 2 | 25 → 10 s | 15 → 4 s |
| Photos, by what they show or the text in them | 2 → 3 of 6 | 45 → 17 s | 13 → 8 s |
| A type and a date | 1 → 2 of 2 | 33 → 5 s | 6 → 4 s |
| What a piece of code does | 2 → 2 of 2 | **13 → 19 s** | **6 → 7 s** |
| A file that doesn't exist | 0 → 1 of 1 | 60 → 23 s | 19 → 13 s |

**Where DeepSearch doesn't help:** code, because it finds code by name and folder only. Photos in a large album
stay hard: of four described by what they show, one was found, with DeepSearch and without it.

## How it was done
- **The only difference is DeepSearch.** Same model (Claude Sonnet 5.6, in Claude Code), same question, same tools, a
  fresh session each time, without personal settings. Claude wasn't told to use DeepSearch, or that this was a test. In the real
  folder both were told to skip program folders (`node_modules` and the like), which aren't indexed.
- **Files were picked at random** by a script. In the real folder it left out private papers.
- **The questions were written by another Claude**, which saw the files and wasn't told what the test was for.
- **One run at a time, in random order.** After 60 seconds a run was stopped and counted as not found.
- **A script graded the answers.** Questions and rules were fixed before the first run. When a run named another
  file, a separate Claude judged whether it fits too, without knowing whose answer it was.
- That changed two results in the real folder: one more for Claude alone (it had found the right file, but its name is
  garbled on the disk) and one more for DeepSearch (another file that also fits). Before that it was 14 and 20.

## Limits
- One run for each question, 25 questions, one model, one computer. Another day gives somewhat other numbers.
- The kinds of search are those DeepSearch is made for.
- The small folder holds files that were used while developing DeepSearch, all but the code.
- **Indexing isn't counted.** It took 30 minutes for the small folder, once. The real folder was indexed before.
- The real folder is private, so its questions and files aren't published.
- **One miss led to a fix after the test**, and the numbers here are from before it. Claude searched for "photo of …",
  so only photos were searched, but the words were in a text file. Such files are now named too when they have the
  words exactly, and Claude found that file in 3 of 3 new tries.
