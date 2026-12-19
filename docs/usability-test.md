# Usability test: DeepSearch against Windows Search

ROADMAP Phase 9. Three to five people each try ten "find the file that..." tasks, half in
DeepSearch and half in Windows Search, on the same made-up files. We write down whether they found
the right file and how long it took.

Everything the testers see is made up: the demo folder is the synthetic test corpus
(`tests/fixtures/corpus`, English and Hebrew). The testers' own files are never used, and the
results hold no names: testers are T1, T2, ...

The kit is `scripts/usability_kit.py`. It runs on the facilitator's PC (Windows), from the
repository folder. To get a terminal there without typing its path (a pasted Hebrew path can
come out reversed in the Windows terminal): open the folder in File Explorer, click the address
bar, type `cmd` and press Enter.

## Once, before the first tester

1. **Prepare the kit** (about 5 minutes, most of it indexing):

   ```
   uv run python scripts/usability_kit.py prepare
   ```

   It makes:
   - `Documents\DeepSearch test files`: the demo folder, 128 made-up files in ordinary folders
     (home, work, travel, ...), English and Hebrew side by side.
   - `%LOCALAPPDATA%\DeepSearch usability kit`: a DeepSearch profile of its own that indexes
     only the demo folder, and the sheets: `tasks-for-testers.md` (print it),
     `facilitator-sheet.md` (the plan and the answers: keep it away from the tester) and
     `results.csv` (one row per tester and task, to fill in).

   Your own DeepSearch index and settings are not touched. Running `prepare` again copies the
   demo folder fresh and keeps `results.csv`.

2. **Let Windows index the demo folder.** Windows Search finds file contents only in indexed
   places; Documents is one by default. Open Settings → Privacy & security → Searching Windows
   and wait until it says indexing is complete (a few minutes for 128 files).

3. **Check that Windows can search inside the files.** In File Explorer, open the demo folder,
   type `descaling` in the search box at the top right and wait. `espresso-machine-manual.pdf`
   should appear: that word is only inside the PDF.

   If no file of the demo folder appears at all, even by name, Windows has not indexed the folder
   yet. Its indexer can stop picking up new files while still saying "Indexing complete" (seen on
   the dev laptop). Restart the PC and wait 15 minutes; if the files are still missing, open
   Indexing Options (Win+R, `control srchadmin.dll`), then Advanced → Rebuild (admin; search is
   slow for an hour or two while it rebuilds).

   If the files appear by name but `descaling` finds nothing, Windows on this PC can't search inside
   PDFs; run the test anyway and write it down, since that is what a user of this PC would get.

## Before each tester

1. **Quit your own DeepSearch** (tray icon → Quit), so the shortcut opens the test one, and no
   result of yours can show.
2. Start DeepSearch on the test profile:

   ```
   uv run python scripts/usability_kit.py start
   ```

3. Open File Explorer on the demo folder (for the Windows half). Clear its earlier searches:
   click in the search box, then Search options → Clear search history.
4. Look up this tester's line in the plan (`facilitator-sheet.md`): which tool comes first and
   which set it gets. The order rotates, so that each tool gets each set and goes first equally
   often.

## With the tester

Say, in your own words:

> We are testing the search tools, not you. All the files are made up. Please search the way you
> normally would; you may think aloud. Say "found" when the right file is open, or "skip" to give
> up. Each task has two minutes.

For each half (tool):

1. Show how to start that tool, once:
   - **DeepSearch:** Ctrl+Shift+Space opens the search window; type, then open a result.
   - **Windows Search:** the search box at the top right of File Explorer, in the demo folder.
     Not the Start menu: it also searches your own files and the web.
2. The **practice task** for that tool (on the task sheet): not timed, not written down. Answer
   questions only here.
3. The **five tasks of the set**, one at a time. Start a stopwatch when the tester has read the
   task; stop it when the right file is open. Don't help or hint. At two minutes, stop and move
   on.
4. Write each task's row in `results.csv`:
   - `found`: `yes` if the right file was opened in time; `no` for a skip, the time running
     out, or a wrong file the tester was sure of.
   - `seconds`: the stopwatch; `120` for a `no`.
   - `notes`: what they typed, where they got stuck. No names or personal details.

After both halves, ask the three questions on the facilitator sheet and write the answers in the
`notes` of that tester's last row.

Between testers: close the files that were opened, clear both search boxes and Explorer's search
history.

## After the last tester

1. Summarize:

   ```
   uv run python scripts/usability_kit.py summarize
   ```

   It prints the success rate and the median time per tool (a task not found counts as the time
   limit in the second median), and the found tasks per kind of task.
2. Copy the tables into the vault's `Metrics.md`, with the date, the number of testers, and
   anything that bent the results (e.g. Windows couldn't read PDFs). Add what the testers said and
   what confused them: those are the next fixes.
3. Clean up: quit the test DeepSearch from its tray icon, then delete `Documents\DeepSearch test
   files` and `%LOCALAPPDATA%\DeepSearch usability kit` (keep `results.csv` somewhere private
   first if you want it).

## The tasks

Two sets of five, each with the same kinds of task, so neither tool gets the easier set:

| Kind | What it checks |
|---|---|
| Code inside a file | an exact code that is in the text, not the file name (both tools should manage) |
| Described in other words (two) | the need in the tester's words, not the document's |
| Hebrew | a Hebrew need for a Hebrew file |
| Hebrew need, English file | the need in Hebrew, the file in English |

The tasks never give the file's name. The answers are in `facilitator-sheet.md`; the task texts
and answers live in `TASKS` in `scripts/usability_kit.py`.

A trial run on the dev laptop (2026-12-19), with each task's own text typed into DeepSearch, put
the right file first for 10 of the 12 tasks (practice included) and within the top 3 for all.
Testers type their own, shorter words: that is what the test measures.
