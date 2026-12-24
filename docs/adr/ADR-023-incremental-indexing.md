# ADR-023 — Incremental indexing: a job queue, two passes, a worker process

- **Status:** accepted
- **Date:** 2026-12-15
- **Phase:** 6
- **Decided by:** the owner (worker process and watchdog at the phase start; this design and the
  Python switch, 2026-12-15)

## Context
Until Phase 5, indexing is one long loop (`ingest/pipeline.py`): list the folders, then for each
file hash, read, chunk, embed, and every few minutes save the vector file and mark the files done.
The app runs that loop on a thread of the search service, with the service's model.

Phase 6 needs the index to follow the files by itself (a watcher, a check scan at start) and
search to work during indexing. The "before" bench (`scripts/bench_indexing.py`, `5c17ff2`) showed
what the loop costs:

- Search is blank during the first indexing: a file is searchable only after the vector file is
  saved (0% of searches had results on the test files, 18% on the owner's files).
- Search p95 is 2.5x slower while indexing (goal ≤ 2x): indexing and search share one process.
- The service holds 3.3 GB during indexing and doesn't give it back when indexing ends.

Already decided at the phase start: the worker is a **separate process** (Windows background mode
then covers ONNX Runtime's threads, and an indexing crash can't take search down), and the watcher
is **watchdog 7.x**.

## Options considered
**What a job is**
1. **"Look at this path"** (chosen): the job holds only the path. The worker compares the disk with
   the database and does what is needed (skip, update the time, link a copy, read, keep by name,
   remove). Running it twice is harmless, so two events on one path merge into one job.
2. **Explicit actions** (add, change, delete): the watcher must decide, and a lost or reordered
   event leaves a wrong action in the queue.

**The state "text stored, waiting for a vector"**
1. **Keep `pending` with a new meaning** (chosen): "keyword-searchable, waiting for a vector"
   (until now it meant "vectors in memory, not saved yet"). No table copy; old indexes work as
   they are; after a crash only the embedding is redone, not the reading.
2. **A new state** (`awaiting_vector`): a clearer name, but a table copy to change the `CHECK`.

**Where the embedding queue lives**
1. **The files table** (chosen): files with `status = 'pending'` are the queue. One source of
   truth, so the queue and the files can't disagree.
2. **Embed jobs in the `jobs` table:** their own priority, but two records of the same fact.

**Who runs the check scan**
1. **The worker, at its start** (chosen): the service stays light, and a slow scan can't slow
   down search. A change made while the app was closed is seen a few seconds after the start.
2. **The service:** the scan would compete with search in the same process.

**Two processes writing one database**
The service (adding jobs) and the worker (writing files) both write. SQLite's WAL mode handles it,
but Python 3.12.8 from python.org bundles SQLite 3.45.3, which has the 2026 WAL-reset bug (a rare
race between a checkpoint and another connection's write can drop pages; fixed in 3.51.3).
1. **Switch to uv's Python 3.12.16**, which bundles SQLite 3.54.1 (chosen). Same 3.12, so no code
   change; the venv is rebuilt once.
2. **Stay on 3.12.8** and let only the worker write: the service would hand jobs over another way
   (more code), and the bug stays for every other write.

## Decision
- **Two functions:** `index_file(path)` is the keyword pass: it brings one path up to date without
  a model; a read file's chunks are stored and its text goes into the keyword index with status
  `pending`, so keyword search finds it at once. `embed_pending()` is the embedding pass: it embeds
  the stored chunks of `pending` files in batches (it never reads a file again), saves, and marks
  them `indexed`.
- **Keyword search includes `pending` files.** Semantic search only ever sees saved vectors.
- **A `jobs` table** (schema version 7):
  `jobs(id, path UNIQUE, action, from_path, priority, size, attempts, not_before, last_error,
  revision, created_at)`. `action` is `check`, or `read` to read a file again that looks unchanged
  (a cap on stored text changed); the column leaves room for Phase 12's OCR queue. `revision`
  grows at each merged event, so a job queued again while it ran isn't removed when the run ends. `from_path` is the old path of a move the watcher saw. `priority`: 0 the watcher
  (just saved), 1 changed in the last 30 days, 2 the rest; then smallest first. A locked file is
  retried after 3 s, 30 s and 5 min (`attempts`, `not_before`); then it is `failed`.
- **The service** runs search and the watcher (3 s debounce, temp files ignored). A settled event
  adds a job and starts the worker if it isn't running.
- **The worker** (`python -m deepsearch.worker`, background priority): check scan at the start,
  then the keyword pass over the jobs, then the embedding pass, checking for new jobs between
  batches; it exits when there is nothing left, which frees its model.
- **`deepsearch index`** runs the same worker code in the foreground.
- **Progress** needs no messages between processes: `/api/status` counts jobs left and `pending`
  files.
- **Python 3.12.16 from uv** (`.python-version`); `deepsearch doctor` warns on an SQLite with the
  WAL-reset bug.

## Evidence
- Before numbers: Phase 6 note and `Metrics.md` (bench of 2026-12-15, `5c17ff2`).
- uv's Python 3.12.16 reports SQLite 3.54.1 (checked on the owner's PC, 2026-12-15); the compiled
  dependencies load and the full test suite passes on it.
- The after numbers (search during the first indexing, p95, memory) are measured again at the end
  of the phase with the same bench script.

## Consequences
- Keyword search works minutes into the first indexing, long before the embedding is done.
- A second copy of the model sits in memory while the worker runs; none when it is idle.
- A crash during embedding costs only the embedding of the unsaved files, not their reading.
- Other PCs with an older SQLite still work; `doctor` tells them how to get a fixed one.
- The vector file is still rewritten at every save. The delta file (later in Phase 6) fixes that.

## Amendment (2026-12-15): how the app runs the worker

Decided by the owner when step 3 was planned. Four changes to the Decision above:

- **Progress goes through a pipe, not only through counts** (owner's choice). The worker writes one
  JSON line per message to its standard output: progress (files checked, read, embedded, failed,
  and the current file's name), then `done` with a summary, `stopped` or `failed`. The app writes
  `stop` or `detach` to its standard input. Messages are ASCII-only JSON, so no code page can
  garble a Hebrew file name. File names travel only between the two processes; they're never
  logged. Counts from the database are still used for a worker that this app didn't start.
- **Quit asks** (owner's choice, over "always stop" and "always finish"). Quitting the app during
  a run asks whether to let indexing finish in the background or stop it now. Closing the window
  only hides it, so this is about Quit alone. If the user lets it finish, the app sends `detach`:
  the worker stops writing and goes on alone, then ends when the queue is empty. If the app goes
  away without `detach` (a crash), the worker's input ends and it stops after the current file.
- **A worker that no app follows is still visible and stoppable.**
  - The worker holds a second lock, `<db>.worker`, for its whole life, including the wait for a
    locked file's next try. An app started later sees that lock, or the run lock of a
    `deepsearch index`. The Settings page then says "Indexing runs in the background: N files
    left" (jobs plus pending files).
  - Stop creates the stop file `<db>.stop`. Every run checks it after each file, in whichever
    process the run is.
  - If folders change meanwhile, the app runs once more after that run ends.
  - Taking a lock retries for up to 0.5 s, because checking whether a lock is held takes it for a
    moment.
- **Priority: below normal, not background mode.**
  - Measured on the owner's PC, 2026-12-15, with e5-small: in background mode
    (`PROCESS_MODE_BACKGROUND_BEGIN`) the worker hadn't loaded the model after 200 s. At normal
    priority the load took 18 s, and at below normal 20 s. Background mode lowers disk and memory
    priority to "very low" too.
  - So only the CPU priority is lowered: `BELOW_NORMAL_PRIORITY_CLASS` on Windows, `nice +10`
    elsewhere. If the system refuses, indexing runs at normal priority.

Also:
- The worker is `python -m deepsearch.ingest.worker`. The app starts it with its own Python, the
  console `python.exe` even when the app runs on `pythonw.exe`, with no window.
- It reads the same config file the app saves to.
- If a stop takes longer than 60 s, the app ends the whole process tree: a virtual environment's
  `python.exe` starts the real Python as its child, so both have to go. Each file is saved in one
  step, and the next run repairs the rest.
- Tests run the same worker code on a thread with a fake model (`WorkerThread`).

## Amendment (2026-12-15): the watcher (step 5)

Approved by the owner with the step 5 plan, including the worker's wait between runs.

- **A run is asked for by a command.** The worker starts, loads the tokenizer and waits. `check`
  runs the two passes over every folder (as before); `jobs` does only the queued jobs. Each run
  ends with `done`, `stopped` or `failed`.
- **The watcher queues, the worker checks.** The app's watcher (`api/watcher.py`, watchdog) hands
  on a file once it has been quiet for `index.settle_seconds` (3). The app queues it as a job with
  the watcher's priority and asks for a `jobs` run. A job the scan didn't list is checked on its
  own with the scan's rules (`scanner.check_file`: the file and every folder on its way), so a
  file the scan leaves out (secret, hidden, excluded) is never read through the watcher. A test
  checks that `check_file` gives the scan's answer for every file of a tree.
- **What the watcher can't follow file by file starts a full check:** a folder created, deleted or
  renamed (a folder moved in reports no event for its files), dropped events (watchdog 7's
  `EventsLostEvent`, on a buffer overflow), and a folder that can be watched again (a drive that
  is back). Temporary files, hidden and excluded names, and the index's own files are left out
  before anything is queued.
- **The worker waits between runs** (owner's choice: 2 minutes, `index.worker_idle_minutes`, 0 to
  end at once). A file saved again soon after is done in about a second instead of reloading the
  model (~20 s with the default model). The cost: the model's memory stays in use up to 2 minutes
  after the last run. The waiting worker holds the worker lock but not the run lock; the app that
  owns it doesn't count it as another program's run. It reads the settings again before each run
  and ends if the model setting changed.
- **A move is one job.** The new path is done first (it shares the stored content, so nothing is
  read again), then the old path leaves the index if nothing is there.
- Measured (e2e, fake model, default 3 s settle): a new file is found by search **4.3 s** after it
  is saved; the acceptance bound is 10 s.

## Amendment (2026-12-15): renames and moves (step 6)

Owner's choice, over re-embedding a renamed file whole: the database records which file's name
the first chunk's vector carries.

- **Schema 8:** `contents.title_path`. The first chunk is embedded with its file's name and folder
  as a title (ADR-016 and the title prefix); `title_path` is that file's path, recorded once the
  vector is saved. The migration fills it for an existing index with the first indexed file of
  each content (the one the embedding pass used); a content not embedded yet stays NULL.
- **The name pass:** at the end of the embedding pass, each content whose `title_path` file no
  longer holds it, while another indexed file does, gets only its first chunk embedded again with
  that file's name. This covers a rename, a move to another folder, and the deletion of a copy's
  original. About one passage, whatever the file's size.
- **Renames while the app was closed:** the check scan now removes the files it didn't find after
  the keyword pass, not before. A file found under a new name is hashed (not read as text), finds
  its stored content by the hash and shares it before the old path's record goes.
- Tested with the recording fake model: a rename, with the watcher or after the app was closed,
  reads 0 files and embeds exactly 1 passage, whose title carries the new name.

## Amendment (2026-12-15): a model change (step 9)

Before: after the model changed in `config.yaml`, the app's every search failed (`SearchError`,
keyword search too) until a run recorded the new model in `meta`; with the start-up check off,
for good. Owner's choice (2026-12-15): meaning search covers the files embedded again as they are
done, as on a first install (ROADMAP), not words only until the end.

- **Search never fails on a model change.** The service opens search with `strict=False`: while
  `meta` names another model, the meaning part finds nothing and fusion runs on words and names.
  `deepsearch search` without the service and the evaluation stay strict (an error that says to
  index again): a score computed without meaning search would mislead.
- **Old and new vectors never meet.** The stored model is checked before every search, not only
  when search opens, so a model changed by another process mid-way is caught too. The indexer
  deletes the old vector files before it records the new model, so once `meta` names the
  configured model, every vector on disk is that model's; meaning search then reads them as they
  are saved, and only `indexed` files count.
- **The rebuild is marked** in `meta` (`vectors_rebuild` = `model` or `chunks`), in the same
  transaction as the new settings, and removed at the end of the run that leaves no file waiting
  for a vector. A run stopped or killed mid-way keeps it. `/api/status` and the search page show
  "meaning search covers X of Y files" (indexed of indexed + pending).
- **The app starts the rebuild at once** when it opens and the model changed or a rebuild was cut
  short, also with `index.check_on_start` off; the usual check still follows.
- Tested (`tests/integration/test_model_change.py`) with the fake model under two names (same
  vector size, other vectors, so mixing would run and give wrong scores): right after the change
  search answers by words and names only; mid-rebuild, meaning results are only redone files,
  with exactly a clean new-model index's scores; at the end, results equal that clean index; a
  run killed mid-rebuild is finished by the next, `doctor` clean.

## Amendment (2026-12-15): the vector changes file (step 7)

The watcher's runs no longer rewrite the whole vector index at each save: they append the changes
to a small file beside it, and the whole file is written only when the changes pass 5% of it or
are a day old (owner's choice). Design, crash handling and the measured daily writes (72x less at
1 GB of text) are in ADR-003, amendment of 2026-12-15.

## Amendment (2026-12-16): the user's folders first; merges at the end of a run

**Order** (owner approved, 2026-12-16; ROADMAP "Initial indexing"). The queue had two levels for
the check scan, files changed in the last 30 days and the rest. A third level sits between them:
files in the user's **Documents** and **Desktop** (`ingest/user_folders.py`). On Windows the
folders are asked of the system (`SHGetKnownFolderPath`, through `desktop/shelllink.py`), because
OneDrive often moves them; elsewhere `~/Documents` and `~/Desktop`. Pictures waits for image search
(Phase 10). The **embedding pass now follows the same order** (it was smallest first only), so a
recent or own file gets its vector early too. Schema version 9 renumbers queued jobs ("the rest"
2 → 3), so a job queued before the upgrade keeps its place.

**Merges at the end of a run.** The merge rule (5% of the index, or a day) was checked before each
append. A run could end with its changes far past 5% (37% seen in a benchmark folder after the
first indexing), and the next save, often a one-line edit, paid for the whole rewrite: the
benchmark measured 2.8 MB written for one edited 0.3 KB file, the same before and after step 7.
Now the run's last save merges when its own changes made a merge due. Merges don't become more
frequent; they move to the run that caused them. A stopped run (Quit) still only appends, so
stopping stays quick. Measured after the change: one edited file writes 0.2 MB (was 2.8 MB).

**The model's threads** (owner's choice, 2026-12-16). While the app indexes, two models run at
once: search's in the app and the worker's. By default each now gets half the computer's logical
cores (`models.threads`; before: ONNX Runtime's choice, about one per physical core). Private
files, 519 files / 360 MB, arctic int8, i7-13620H (10 cores: 6 fast + 4 efficient; 16 logical):

| Search + worker threads | First indexing | Search p95, 2nd half of indexing | Idle p95 | Ratio |
|---|---|---|---|---|
| library's choice (~10 + ~10) | 32.6 min | 251 ms | 104 ms | 2.43x |
| 8 + 8 (half each, set by hand) | 33.3 min | 215 ms | 104 ms | 2.06x |
| 8 + 8 (half each, the new default) | 33.9 min | 228 ms | 100 ms | 2.29x |
| 4 + 4 | 48.9 min | 204 ms | 111 ms | 1.84x |
| ~10 + 8 (half in the worker only) | 45.6 min | 320 ms | 111 ms | 2.89x |

What counts is the total: more threads than logical cores slows both models (a model's step waits
for its slowest thread, and some threads land on the efficient cores). Half each fits the cores
with no loss in indexing or idle search; its two runs differ by 6% under load (215 and 228 ms),
about one run's noise on this PC. A quarter each meets the 2x goal mostly because idle
search got slower, and costs 47% more indexing time. The first build gave half to the worker only
(the "8" run had set both): it measured worse than before and was corrected the same day. The
2x goal is met on paper by none of the fast settings (2.06-2.29x at half each); the owner accepted
~2x in practice (search stays under 0.25 s while indexing). A share of the cores, not
a number, so it fits other PCs.

## Amendment (2026-12-22): an older version's worker is replaced
A worker let go at Quit may still be at work when an updated app starts. It holds the locks, so the
new version did nothing until it ended, and then not before the next scheduled check.

- A worker writes its version next to its lock (`deepsearch.db.worker-version`). No version there
  means v0.11.1 or earlier.
- An app that finds an older worker asks it to stop with the stop file, waits until it has finished
  the file it is at, and does its own run. The work so far is kept.
- A worker of the same version, or a newer one, is left to finish, as before. So is a
  `deepsearch index` in a terminal: it holds no worker lock.
- A new worker clears a stop file left by the last one.
- Cost: the model is loaded once more.

## Amendment (2026-12-22): no efficiency mode for the worker
Windows 11 can run a process without a visible window in *efficiency mode* (EcoQoS): slow clock,
efficiency cores only. It chose so for the worker, and a real run took about 1.8 s a photo (0.23 s after).

**Decision (owner, 2026-12-22).** The worker turns that off for itself (`SetProcessInformation`,
power throttling: execution speed), and keeps its below-normal priority, so other programs still go
first (`core/priority.py`). If Windows refuses, indexing goes on.

**Measured** (i7-13620H, 16 logical cores):

| | Windows chooses / efficiency mode | Full speed |
|---|---|---|
| Image model alone, seconds a photo | 3.47 (efficiency mode asked for) | 0.16 |
| A real worker at work, cores used | 1.8 and 2.4 | 4.9 and 5.1 |
| Search while it works, median / p95 | 363-408 / 423-434 ms | 600-613 / 719-752 ms |

**Cost.** Search is slower while indexing runs, more heat and fan noise, and more battery use:
`index.pause_on_battery` is the setting for that.

## Amendment (2026-12-24): no efficiency mode for the app either
The app's window is often behind others or closed, and Windows can then run it in efficiency mode.

**Decision (owner, 2026-12-24).** The app and `deepsearch serve` turn it off for themselves
(`full_speed` in `core/priority.py`), at normal priority.

**Measured** on a copy of the owner's index (18,700 files), one search for photos, the same process
switched back and forth: 0.7 s at full speed, 3.6-4.1 s in efficiency mode.
Reading the folder names of 17,690 photos once per folder instead of once per photo
(`photo_folders.split`, same answers on 122 queries) took it from 0.66 to 0.49 s.

**Cost.** A little more battery while it searches; waiting for a search, it uses hardly any CPU.

**Amended 2026-12-24:** the project is on Python 3.14, and the portable zip carries a fixed SQLite of its
own ([ADR-025](ADR-025-portable-build.md), last amendment).
