# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow the
phase scheme in [ROADMAP.md](ROADMAP.md) (`v0.<phase>.x` until v1.0.0).

## [Unreleased]

## [1.2.1] - 2026-12-29

Cleaner settings, and a dark theme you can choose. Search works as in v1.2.0, and nothing is indexed again.

### Added
- **Appearance**, in Settings, General: a theme (same as Windows, light or dark), four text sizes and four accent
  colors. Versions up to v1.2.0 don't start with a config file that has these; choosing the defaults takes them out.

### Changed
- **Settings are split into five short pages** with a menu beside them: Folders, AI assistants, General, Storage and
  About. The page you are on stays open after each change.
- AI assistants: Claude Desktop now comes before Claude Code, and the page says that they connect through MCP.
- **Programs and scripts in the results aren't started.** Enter or Open on an `.exe` or `.bat`, or on a script that
  would run, shows it in its folder. A script that opens in your editor still does.

### Security
- Searches from the terminal and from Claude never go through a network proxy. On a computer set up with one, they
  did, together with the app's secret token.

## [1.2.0] - 2026-12-28

DeepSearch is now Unbury. Open **Unbury Installer.exe** from the zip: it takes the place of DeepSearch and keeps your
index, so nothing is indexed again. Search works as in v1.1.0.

### Added
- **About and licenses**, at the end of Settings: the version, who made the models Unbury runs on, and every
  library in the app with its license. The Windows zip's `licenses` folder has the full list too.

### Changed
- **DeepSearch is now called Unbury**, with a new icon: a page coming out of the ground. The Python package and the
  terminal command are still `deepsearch`.
- **The Unbury installer takes the place of an installed DeepSearch** (ADR-032): it keeps your index, folders and
  settings, so nothing is indexed again, and removes the old program and its icons at the end. If you connected
  Claude, connect it again.
- The app's messages no longer tell you to run terminal commands: they point to Settings.
- The local service uses port 47625 (it was 47615), so Unbury and an older DeepSearch can run at the same time.

## [1.1.0] - 2026-12-27

Claude can search the folders you share with it. In the app, search works as in v1.0.0, and nothing is indexed again.

### Added
- **Claude Code and Claude Desktop can search your files** (`deepsearch mcp`, ADR-031,
  [guide](docs/ai-assistants.md)): ask a question, and Claude searches, reads around the match and says which file
  the answer is in. Off until you turn it on in Settings → AI assistants, and only in the folders you choose there.
  The text it finds is sent to Claude. It can only search and read.
- **Add to Claude Desktop** in one click: the button in Settings opens Claude, and you confirm there. No settings
  file to edit.
- **Tested: Claude alone against Claude with DeepSearch** ([results](docs/ai-assistants-test.md)). In a real folder of
  26,702 files, 25 searches took 63% less time and 52% fewer tokens, and found 21 files instead of 15.
- When a search asks for a type ("photo of …") and the words are in another file exactly as written, Claude is told
  of that file too.
- An update ends the program that Claude keeps running, so it doesn't stand in the way. Start Claude again after it.

## [1.0.0] - 2026-12-26

The first full release: everything planned for v1.0 is done. The app searches as v0.15.1 does, and nothing is
indexed again.

### Added
- **Speed targets, measured on the released app:** `docs/performance.md`, and `scripts/bench_app.py` to repeat
  the measurement. The install guide now recommends 16 GB of memory.
- **The installer says when there is nothing to update:** you already have this version, or a newer one. Before,
  it just opened the app.

## [0.15.1] - 2026-12-26

### Changed
- **Files are a grid of large cards** in the All and Documents tabs, and the preview beside them is a third of
  its former width, so about 80% of the window is results. Left and Right move between files; with Ctrl
  they move in the search box.

## [0.15.0] - 2026-12-25

### Added
- **Sort by** newest, largest or name. Only good matches are sorted, so a new file about something
  else doesn't jump to the top, and each file shows its date or size.
- **Folder and Date menus** next to the type menu: search in one folder, or only in files changed
  today, in the last 7 or 30 days, this year or last year.
- **The preview shows the real page of a PDF,** with the search words marked, and the text found under
  it. Nothing extra is stored. A PDF that is only in the cloud isn't downloaded for it: its text is
  shown, as for other kinds of files.

### Changed
- After 10 minutes without a search, the app frees about 0.6 GB of memory (the photo model). The next
  search takes one to two seconds longer. `images.unload_minutes` changes the time; 0 keeps it loaded.
- **The app is about 35 MB smaller** (the download 13 MB), with 2,100 fewer files: the large `transformers` library
  is out (ADR-025). Searches give exactly the same results, and nothing is indexed again.
- **A cleaner search page:** white and light grey with one blue, the search box in the middle, and
  All, Documents and Images tabs. Files are a list again instead of cards, next to a preview that takes
  more than half the window. Where and how a file was found is under its "Details".
- **The Images tab is a full grid:** square photos fill the window, up to 96 instead of 48. The name shows on
  the photo you point at, a small sign says how it was found, and a button brings the preview back.
- The app's icon and its installer are blue, like the page.
- The window opens larger (1100 x 700, before 880 x 560), and smaller on a small screen.

### Fixed
- **Full screen:** after the window came back from the taskbar, it could not be minimized again, and an
  opened photo or file stayed behind it.
- The taskbar shows the new blue icon after an update, instead of the old one.
- On a display scaled to 125% or more, the window opened to the side of the middle.

### Security
- A small Word file that unpacks to gigabytes is refused instead of filling the memory, as Excel
  and PowerPoint files already were.
- A photo is read only if its content is a common picture format. Before, a file named `.jpg` could
  hold any of about 40 old formats, one of which starts another program (Ghostscript).

## [0.14.0] - 2026-12-24

### Added
- **DeepSearch installs itself** (ADR-030): open `DeepSearch Installer.exe` from the extracted zip and choose
  Install. No administrator is needed, and a tick box puts a shortcut on the Desktop. "Just try
  it without installing" runs it from the extracted folder, as before.
- **Updating:** open a newer version from its zip and it replaces the installed one. The index and
  settings stay, and if something goes wrong the old version is put back. Quit version 0.13.2 or
  older from its icon by the clock first.
- **Uninstalling** from Windows' Settings → Apps. The index, settings and search models are deleted
  only if you tick the box.
- **Excel (.xlsx, .xlsm), CSV and PowerPoint (.pptx) files are searched by what is in them**
  (ADR-029), with the sheet or slide in the result. Of a table, the first 200 rows of each sheet
  are read (`index.table_rows`), so large tables don't fill the index. Files already known by name
  are read at the next check; nothing needs to be indexed again.
- A table with a password column, such as passwords exported from a browser, is never read: it is
  found by its name only.

### Changed
- The extracted zip shows only `DeepSearch Installer.exe`, `Read me.txt` and one `app` folder, instead of
  about 45 loose files. Files that DeepSearch never uses are gone.
- **Esc closes the window** at once, also with text in the search box, and a new ✕ button does the
  same. DeepSearch keeps running by the clock: the shortcut or its icon there opens the window again,
  with the last search selected. A click elsewhere still minimizes it.

### Fixed
- The number of files left, at the bottom of the window, counts down file by file. It stood still for
  up to ten minutes, until the finished files were saved.
- Searches no longer slow down several times over when DeepSearch's window isn't in front: Windows
  could run the app in its power-saving mode.
- Photo searches are faster with many photos: the folder names are read once per folder, not once
  per photo.

## [0.13.2] - 2026-12-24

### Changed
- **Python 3.14** (ADR-025), in the Windows zip and in development. The zip gets Python's security
  fixes again.

### Added
- The loading screen has a green bar that fills to 100% as DeepSearch starts.

### Fixed
- The Windows zip has a newer SQLite. The one that came with Python has a rare bug that could damage
  the index when the app and the indexing wrote at the same moment.
- The first start of the zip no longer compiles about half of Python's files again.
- The loading screen no longer flashes white while DeepSearch starts, and the app's window opens with
  its page ready instead of as an empty white box.
- The window no longer hides in the middle of a search when another window takes the focus. A slow
  search looked like a crash.

## [0.13.1] - 2026-12-24

### Changed
- The text in photos is read faster on a PC with 8 or more logical cores: about 1.4 times on usual
  photos and 1.1 times on photos full of text (1.6 and 1.3 times while other programs are busy).
  Several photos are open at once, and each core reads words of its own. The text is the same, and
  photos already read aren't read again. It takes about 0.4 GB more memory while it runs.

## [0.13.0] - 2026-12-24

### Added
- **Settings → Disk use** (Phase 13): what each part of the index takes, and each downloaded model.
- **Clean up the index**, a button that gives space no longer in use back to the disk, as
  `deepsearch compact` does. Search keeps working; it waits for indexing to end.
- **Remove old models**, a button for the models DeepSearch downloaded and no longer uses, after a
  confirmation that lists them. Other programs' models in the same folder are never listed.

### Changed
- The storage profiles planned for Phase 13 aren't built: on a real index the smallest would save
  about a tenth ([ADR-011](docs/adr/ADR-011-storage-profiles.md)).

### Fixed
- `deepsearch purge --models` also deletes the photo, translation and scan-reading models. It left
  more than 1 GB behind.

## [0.12.3] - 2026-12-23

### Added
- **Text inside photos and screenshots is searchable**, in Hebrew and English (Phase 12, ADR-012).
  A photo found by its text shows the matching line and says "text in photo". Every photo is looked
  at once, last of all and the likeliest to hold text first: about 20 minutes per 1,000 photos, in
  the background, and it can be stopped and go on later. The green bar drops at first, as these
  photos count as waiting. Text of fewer than 5 words isn't kept (`ocr.min_photo_words`);
  `ocr.photos: false` turns it off. The text reader (~80 MB) is now downloaded for photos too.

## [0.12.2] - 2026-12-23

### Changed
- The Windows zip holds 5,800 files instead of 13,000, so unpacking is much quicker, and the
  search model loads sooner: code that can never run in it is left out, and small libraries are
  packed into one file.

### Fixed
- While scanned pages are read, the note at the bottom says so and counts the pages. It showed a
  number of files that stood still, as if indexing were stuck. The green bar counts the last files
  left ("99% · 30 left"), which are too few to see it move.

## [0.12.1] - 2026-12-23

### Added
- A small "DeepSearch is starting" window shows at once after a double-click, until the app's own
  window is ready. Loading takes from about 10 seconds to a minute, with nothing on the screen before.
- **Start with Windows** (Settings → Window, off by default): DeepSearch starts when you sign in,
  without opening its window.
- A small green bar at the bottom shows how many of your files are fully indexed, in percent.
- If the app can't start, a message says why, instead of nothing happening.

### Changed
- Files show as a large grid of cards, like photos: each card has the text that matched. The details
  of the selected file are a narrow strip on the side.

## [0.12.0] - 2026-12-23

### Added
- **Text in scanned PDFs is searchable**, in Hebrew and English (Phase 12, ADR-012). Pages that are
  only a picture are read after everything else is indexed, about 5 seconds each; results say
  "page 3 (scan)". The model (~80 MB) downloads when the first scan is found. Pages it can't read
  well are left out. `ocr.enabled: false` turns it off.
- A search that starts with "photo", "picture", "image", "document" or "video" (or the Hebrew words)
  shows that type: "photo dog", "document insurance". Photos open in the large grid.

### Fixed
- A photo with several copies is read from another one when the first was moved or deleted since the
  last check of the folders. Until now it waited for the next run.

## [0.11.3] - 2026-12-22

### Fixed
- **Indexing in the background is no longer slowed down by Windows' efficiency mode.** Windows 11
  could run it at a fraction of its speed (measured on one PC: 3.5 s a photo instead of 0.16 s for
  the image model). It still runs at low priority, so other programs go first. On a laptop,
  Settings → Index → "Pause indexing on battery" saves the battery.

## [0.11.2] - 2026-12-22

### Added
- **A folder's name and what to see in it, in one search**: "שוויץ שלג" shows the photos of the
  folder "שוויץ" that show snow, best first. Until now that folder's photos came in file-name
  order. It works for photos whose picture has been read; the others follow, by name.

### Changed
- **Photos take almost all of the window** when they come first in the results: a larger grid, and
  a narrow panel with the selected photo's details. Documents keep the wide preview.

### Fixed
- **After an update, the new version takes over indexing.** Indexing left to finish in the
  background by the older version kept the new one waiting, so new kinds of files weren't read and
  photos got no thumbnails. The app now asks it to save and stop, and goes on from there.
- A stop request left over from an earlier indexing process no longer ends the next one.

## [0.11.1] - 2026-12-22

### Added
- **HEIC photos** (what iPhones save) are opened, get a thumbnail and are found by what they show.
  Until now they were found only by name. The next start reads them, by itself. New dependency:
  pi-heif, whose bundled libraries are under the LGPL (an approved exception, ADR-028).
- **Photos are shown as a grid of pictures in every search**, not only with the Images filter: up to
  12, above the other results when the best match is a photo. "Show all photos" switches to the
  Images filter, whose grid now shows up to 48 photos instead of 10.

### Changed
- **Thumbnails are made before the slow part of indexing.** With thousands of new photos, none had a
  picture until every new file was embedded.

### Fixed
- **Hebrew words match file and folder names with or without a prefix**: "שלג בשוויץ" found nothing
  by name although a folder was called "שוויץ 2023". The name index is rebuilt once, by itself, at
  the next start.

## [0.11.0] - 2026-12-22

### Added
- **Types and dates in a search are filters** (Phase 11), in English and Hebrew: "PDFs from last
  week about taxes" searches only last week's PDFs. The app shows each filter it read, with an ✕ to
  remove it and a + to put it back. Related types (Word files, for a PDF) come after the type asked
  for, and up to 3 good matches the filters leave out are listed under "Outside this filter". A
  search that is only filters lists the newest files first.
- A date is a filter only next to a clear sign that it is about the file: "errors in March" is still
  searched as words, and so is a date inside a question. `search.understand: false` switches filters
  off; `--no-filters` in the CLI.
- **32 filter questions** (English and Hebrew) with fixed file dates, in the evaluation and the CI
  quality gate: nDCG@10 0.95 with filters, 0.64 without (ADR-027). `deepsearch eval --today`.

### Fixed
- "No results found" no longer hides files whose name has every word of the search: "recipe" found
  nothing although `recipe-tomato-soup.md` was there (since v0.7.0).
- **Stop and Delete index no longer turn off automatic updates** until the app is restarted. After
  Stop, changes wait for the next scheduled check or Update; after Delete index, for the user.
- **A file that crashes the indexer no longer blocks the files after it**: after two runs died
  while reading it, it is recorded as failed and skipped until it changes.
- **Indexing no longer loops without end** when a locked file's folder is removed, or its drive
  unplugged, before the file's retry.
- **A damaged PNG no longer fails every indexing run**: it is recorded and the other photos go on.
- **Search keeps working when the image model can't be loaded**: it answers without photos found
  by what they show, and tries the model again after 10 minutes.

## [0.10.0] - 2026-12-21

### Added
- **Photos are indexed** (Phase 10): jpg, jpeg, png and webp are now in `index.extensions` by
  default. Each photo gets one short chunk, "Photo taken on 3 April 2025" (from EXIF) or "Photo",
  embedded with its cleaned name and folder, so `Trips/2025-04 Dead Sea/IMG_5121.jpg` is found by
  "Dead Sea". Results show it as "photo".
- **Photos are found by what they show** (Phase 10, ADR-008): "a dog running in a field" finds the
  photo of a dog in a field. Indexing gives each photo a vector from the SigLIP 2 image model
  (downloaded the first time photos are found, ~0.9 GB; about 0.2 s a photo), kept in a vector
  file of its own. Photos join the one result list by rank. Hebrew searches are translated to
  English for the photos (opus-mt, downloaded at the first Hebrew photo search, ~365 MB). New
  settings: `images.search`, `images.model`, `images.translate_hebrew`, `images.min_similarity`.
- **Crossmodal-3600 on GitHub** (Phase 10): the public photo benchmark (3,600 photos, human
  captions in English and Hebrew) runs weekly at night, by hand and before a release
  (`scripts/crossmodal.py`, `.github/workflows/crossmodal.yml`), through the product's own photo
  decoding, int8 photo vectors and Hebrew translator; it saves its work, so a stopped run goes on.
- **Photo search checked on a clean install** (Phase 10): the nightly install test unpacks the
  portable zip (no PyTorch) and indexes three test photos, so the picture model and the
  translator download as on a new user's first run; a photo must then be found by what it shows,
  in English and in Hebrew. The real image model test runs nightly too. The install guide lists
  the photo downloads (~1.3 GB, only with photos), where they are kept and how to remove them.
- **Why a photo matched** (Phase 10): for a Hebrew search, the results say what the photos were
  searched for in English ("Photos searched as: "a dog running in the field""), so a wrong
  translation is visible. A photo found by what it shows is labelled "picture" only, with hover
  text, not also "meaning" (that came from its file name, not from the picture).
- **Photos no longer push documents down** (Phase 10): a photo joins the results only when it
  matches well (`images.list_min_similarity`, 0.11), and when the documents clearly match, the
  first three results stay documents (`images.keep_documents`). The Images filter still shows
  every photo found. On the private sets this brings nDCG@10 back from 0.776 to 0.892 (English;
  0.894 without photo search). The quality gate now indexes the test photos with the documents.
- **Photo thumbnails and an Images grid** (Phase 10): photos show a thumbnail in the results and
  a larger one in the preview; choosing "Images" shows the results as a grid of thumbnails, moved
  through with the arrow keys. Thumbnails (256 px WebP, ~6 KB) are made while indexing and kept
  in the index, all under `images.thumbnails_mb` (500 MB). The first photo search no longer
  waits for the image model: the app loads it in the background at start.
- **A memory limit for opening photos**, `images.decode_budget_mb` (400): JPEGs are decoded at a
  reduced size; a larger image is skipped with an error instead of filling the memory.

## [0.9.0] - 2026-12-20
Phase 9: DeepSearch can be installed on an ordinary Windows PC without Python: a portable zip on
the PSF-signed embeddable Python, so Smart App Control lets it run (ADR-025); a clean-install test
on a fresh runner reaches its first search in 31 s. A first usability pilot against Windows Search
(one tester, the developer, 20 tasks on a made-up folder): DeepSearch found 9 of 10 files, median
4 s; Windows Search 4 of 10, median 12 s, and none of the 4 Hebrew tasks. Four smaller embedding
models were measured for a faster first index and none is offered (ADR-026); overlapping
extraction with embedding was measured (embedding is 98.9% of the time) and not built.

### Added
- **Portable Windows zip** (Phase 9, ADR-025): each GitHub release carries a zip (127 MB, 357 MB
  unpacked) built by `scripts/build_portable.py` on python.org's embeddable Python, whose programs
  are signed by the Python Software Foundation, so Smart App Control lets it run; there is no
  `.exe` of our own to sign. Unzip, double-click, search. Guide: `docs/INSTALL.md`, and a
  `Read me.txt` in the zip.
- **The model downloads on first start** in the app (Phase 9), with progress, a retry over plain
  HTTP when the download stalls, and "Try again". It is not in the zip.
- **Clean-install test** (Phase 9): a nightly workflow unpacks the zip on a fresh Windows runner,
  into a folder with a Hebrew name and with no model cached, then indexes and searches in English
  and Hebrew with the zip's own Python. First run: 31 s, 15 s of it the model download.
- **Indexing pauses on battery** (Phase 9): on by default, a switch in Settings -> Index. The run
  stops after the current file, the page says "paused", and it starts again when the laptop is
  plugged in. `deepsearch index`, started by hand, never pauses.
- **Usability test kit** (Phase 9): `scripts/usability_kit.py` prepares a made-up demo folder, a
  DeepSearch profile that searches only it, task cards, a facilitator sheet and a results table,
  for testing DeepSearch against Windows Search; `summarize` turns the results into success rates
  and times. Guide: `docs/usability-test.md`, now with how to check that Windows has indexed the
  demo folder, and how to fix it when its indexer stops seeing new files (a rebuild did it).

### Changed
- **PyTorch is optional** (Phase 9): the `torch` extra adds it (`docs/INSTALL.md`). The default ONNX
  engine doesn't need it, and leaving out torch and its companions saves ~700 MB. It is needed
  only for `models.backend: torch`, the reranker and the `model` Hebrew lemma mode.
- **Editing a file re-embeds only what changed** (Phase 9, ADR-017): chunks whose text didn't
  change keep their vectors, so saving a long document costs seconds of background work instead
  of a minute. A lower cap on chunks or stored text now embeds nothing. `deepsearch index` shows
  how many chunks kept their vectors. No extra disk space.

## [0.8.0] - 2026-12-18
Phase 8: a reranker was measured first and left off (ADR-009). Six models were timed on a laptop
CPU; only 5 files fit the 1-second budget, every model lost points on its own, and blended with
the fast score the small one gained +0.007 nDCG@10 (bge-reranker-v2-m3 +0.017 at ~20 s a search),
almost all on questions in one language for files in the other. A cheaper fix for those
questions ships instead: they weigh keywords less, 0.692 -> 0.757 nDCG@10 on 28 such questions,
at no extra time. bge-m3, a boost for recent files and a penalty for deep folders were measured
on top and not kept.

### Added
- **Recall@50 in `eval`**: how often the right file is among the top 50, the list a reranker
  would re-order (Phase 8). If the answer isn't there, no reranker can move it up. `eval` now keeps
  the top 50 files per search (was 20); `eval compare` shows the change with its 95% range, and
  it is not part of the quality gate.
- **Cross-language searches weigh keywords less** (Phase 8, ADR-006 amendment): when a Hebrew
  query's best match by meaning is English, or the other way round, its words can't match the
  file's, so keywords weigh 0.15 instead of 0.3 (`search.cross_lexical_weight`). On the four
  test sets cross-language questions go from 0.692 to 0.757 nDCG@10; nothing else changes.
- **A reranker step, off by default** (Phase 8; measured and not used for now, ADR-009): a
  second model can re-read the top 20 results with the search and re-order them
  (`search/rerank.py`). Each file is scored by its best passage; files found only by their name
  keep their place. Six candidate models are
  registered with pinned versions and licenses (`models/reranker.py`, `THIRD_PARTY.md`). New
  `rerank:` settings (`enabled`, `model`, `candidates`, `per_file`, `passage_chars`,
  `max_tokens`, `weight`); `eval` reports name the reranker and time it with the search.
  `weight` blends the reranker's score with the fast search's (both scaled to 0..1), and a
  score cache skips (query, passage) pairs already scored.
- **Reranker measuring tools**: `scripts/bench_rerank.py` (speed of each candidate on this PC,
  by number of files and passage length) and `scripts/rerank_sweep.py` (quality on the four
  test sets at several blend weights, with bootstrap ranges against the fast order).

### Measured, not changed
- **bge-m3 again, on top of the cross-language rule** (ADR-005 amendment): a tie over all 268
  test searches (0.886 vs 0.887), +0.086 on the 28 across languages. The rule closed part of
  the gap (arctic 0.721 -> 0.786 there, with the no-answer rule off) and bge-m3 costs every user
  2x the index, so arctic stays.
- **A boost for recent files and a penalty for deep folders** (Phase 8 signals): flat or worse
  at every setting (recency at best +0.0001; depth −0.022 at the larger setting). Only 6 of 333
  test searches ask for something recent, and date filters (Phase 11) serve those. Often-opened
  files and query translation moved to Future additions in ROADMAP.

## [0.7.0] - 2026-12-17

### Added
- **"No results found"** (ADR-024): when nothing in your files seems to answer a search, the app
  says so, and the closest matches are one click away ("Show closest matches"). It fires when a
  word of the search is in none of your files and the best meaning match is weak (cosine below
  0.33 for the default model). On 294 test searches it catches 37% of those without an answer and
  is right 89% of the time; answerable searches lose 0.0035 nDCG@10 (at the release check, with
  39 more code searches: right 83% of the time, −0.008). The API answer has a new
  `no_answer` field; `deepsearch search` prints the message above the closest matches; `eval`
  reports the rule's precision and recall. Turn it off with `search.no_answer: false`.
- **Searches for a code weigh exact words more** (ADR-006, Phase 7 amendment): a search with an
  invoice number, error code, version or command flag in it (`INV-2024-11`, `E35`, `2.18.3`,
  `--dry-run`) gives keyword search 0.7 of the weight instead of 0.3. On 268 test searches:
  codes 0.81 -> 0.93 nDCG@10, all searches +0.031 [+0.012, +0.050]. `eval` reports list each
  search's route. Settings: `search.routing` and `search.code_lexical_weight`.
- **More test searches:** the public test sets have 32 searches without an answer (was 8) and 35
  code searches (was 10), so the two new rules are measured on more than a handful of examples.
  The quality gate's baselines were updated in their own commit (English 0.940 -> 0.971 nDCG@10,
  Hebrew 0.774 -> 0.782, with the CI model).

### Measured, not changed
- **bge-m3 against the default model, on top of the new routing** (ADR-005 amendment): a tie over
  all 268 test searches (+0.009, may be noise), but clearly better on searches in one language
  for files in the other (+0.110 on 28). It costs 2x the vector file and indexing time and 1.5x
  the search time, so the default stays; bge-m3 comes back if Phase 8 doesn't close that gap.

### Changed
- **A code inside a path or link is found by itself:** each part between slashes is also a word
  in the keyword index, so `f_login1004` finds `.../r/f_login1004/login_desktop`. The keyword index
  rebuilds itself once (seconds). Code searches on a real folder: nDCG@10 0.634 -> 0.686.

## [0.6.0] - 2026-12-16
Phase 6: the index keeps itself up to date and survives a crash. A file you save, add, rename or
delete is searchable again in about 4 seconds (a folder watcher, plus a check when the app starts
and once a day). Indexing runs in its own background process, keyword search first: during the
first indexing 98% of searches find something (was 18%), and the app holds 1.26 GB instead of
3.3 GB. A save appends only the changed vectors, so the disk sees 72x fewer writes (0.25 GB a day
instead of 18 GB at 1 GB of text). Kill tests end indexing at every risky moment and check that
the next run leaves the index whole. Search quality is unchanged (private English 0.876, Hebrew
0.730, Kol-Zchut NDCG@20 0.342). Search while indexing is 2.29x as slow as idle (goal 2x).

### Changed
- **Python 3.12.16 from uv** (ADR-023): it bundles SQLite 3.54.1, which fixes the 2026 WAL-reset
  bug of the SQLite in python.org's 3.12.8 (3.45.3). It matters once indexing runs in its own
  process next to search.

- **Indexing in two passes** (ADR-023): every new or changed file is read and stored first, and
  keyword and name search find it at once; the embedding follows from the stored text, so a file
  is never read twice. Before, search found nothing new until the first vector save.
- A file another program has locked is tried again after 3 s, 30 s and 5 min instead of failing at
  once; `deepsearch index` says how many files wait in the queue.
- **The app indexes in a separate process** (ADR-023): a worker at below-normal CPU priority, which
  loads its own model and exits when the work is done, so its memory is given back. If it crashes,
  search keeps running. Quitting the app during indexing asks whether to let it finish in the
  background or stop it. Settings shows files read and files embedded.
- The indexing worker loads the model's network only when there is something to embed: new files
  reach keyword search sooner, and a check that finds nothing new needs no model at all.

### Added
- The indexing queue: a `jobs` table (schema version 7) that keeps the files still to do across
  runs and crashes.
- `deepsearch doctor` warns when Python's SQLite has the WAL-reset bug, and says how to get a
  fixed one.
- **The app watches your folders:** a file you save, add, rename or delete is searchable again in
  a few seconds, without pressing Update (`index.watch`, `index.settle_seconds`). Temporary files
  are ignored. After a run the indexing worker keeps its model loaded for 2 minutes
  (`index.worker_idle_minutes`), so saving again soon after is quick.
- **Renamed and moved files aren't indexed again:** the file keeps its stored text and vectors; only
  the passage that carries its name is redone with the new name (about a second, even for a big
  PDF). Also when it was renamed while the app was closed. The index database goes to schema 8.
- **Saving the index writes only what changed:** a save appends the new vectors to a small changes
  file beside the index, and the whole index file is written only when the changes pass 5% of it
  or once a day (`vector_index.delta_merge_percent`, `vector_index.delta_merge_hours`). With the
  watcher saving through the day, that is about 72x fewer bytes written to the disk (0.25 GB a day
  instead of 18 GB at 1 GB of indexed text). Search picks up the changes without reloading the
  index.
- **A check of the folders when the app starts and once a day** (`index.check_on_start`,
  `index.check_every_hours`): files added, changed or deleted while the app was closed are found
  without pressing Update.
- **Drives that come and go:** files on an unplugged USB drive or an offline network folder stay
  in the index and in search, greyed out with "Drive not connected"; Settings marks the folder.
  They are back as soon as the drive is.
- Settings shows an indexing run of another process (a worker left to finish, or `deepsearch
  index`) with the files left, and its Stop button stops that run too.
- **Changing the model no longer breaks search:** the app starts embedding every file again as
  soon as it opens, and search keeps working the whole time. Words and file names find every
  file; meaning search covers the files done so far, and the search page says how many
  ("meaning search covers 120 of 900 files"). Vectors of the old and the new model are never
  searched together. `/api/status` has the same numbers (`rebuild`).
- **Your Documents and Desktop are indexed first** (after files changed in the last 30 days),
  also when OneDrive has moved them. Meaning search follows the same order, so the files you most
  likely look for are fully searchable first. The index database goes to schema 9.
- **Search stays quicker while the app indexes:** the model uses half the computer's cores by
  default (`models.threads`; before, the library's choice, about one per physical core). While the
  app indexes, search and the indexing worker each run a model, and together they now fit the
  cores. On a 16-thread laptop, search while indexing went from 251 to 215-228 ms (p95, two runs),
  with the same indexing speed and the same idle search.

### Fixed
- A one-line edit could write the whole vector index (2.8 MB at 360 MB of files) when the run
  before it, often the first indexing, had left its changes past the merge limit. The run that
  passes the limit now merges before it ends.
- After the model changed in `config.yaml`, every search in the app failed (keyword search too)
  until the next indexing run had recorded the new model: seconds with the start-up check, for
  good with the check turned off.
- A crash or a kill while the whole vector index was being written left a temporary file as big
  as the index, which stayed for good; the next indexing run now deletes it. Found by the new kill
  tests, which kill indexing at every risky moment and check that the next run leaves the index
  whole.
- A search at the moment indexing removed a file (renamed or deleted a moment ago) answered
  "not found" instead of results. The file is now left out of that answer.

## [0.5.0] - 2026-12-15
Phase 5: Hebrew and cross-language search. Hebrew words are found with or without their
prefixes (ו ה ב כ ל מ ש) and niqqud, Hebrew that a PDF stored backwards is repaired, results read
right to left, and a question in one language can find a file in the other. Measured on three
Hebrew sets: test files nDCG@10 0.834 → 0.890; the owner's 64 Hebrew questions 0.730; the public
Kol-Zchut benchmark (2,949 questions) NDCG@20 0.342 on GitHub (0.347 counting repeated paragraphs
once; published: 0.333–0.465). English is unchanged (private set 0.874 → 0.876, noise).
Every change in `eval compare` now carries a 95% range.

### Added
- **Minimize and full screen buttons** in the desktop app (owner, 2026-12-14): the window has no
  title bar, so two buttons at the top right of the search bar minimize it (as Esc does) and
  switch it to full screen and back (also F11). Full screen covers the whole screen, taskbar
  included, and stays on when the window is hidden and shown again; the next start opens at the
  normal size. Only in the app, not in a browser tab.
- **A taskbar button** for the desktop app (owner, 2026-12-13; ADR-022): DeepSearch stays on the
  taskbar with the running apps, with its own icon. Esc or a click elsewhere minimizes the window
  instead of hiding it, and the button opens it again. `desktop.taskbar` (on by default) or the
  new switch in Settings turns it off, back to a tray-only app; the switch works at once.
- **DeepSearch's own logo and name on the taskbar**, not Python's: the app and its shortcuts
  share an app ID (AppUserModelID `DeepSearch.App`), so Windows shows it as an app of its own,
  and pinning it pins DeepSearch. Run `deepsearch desktop-icon` once to add the ID to existing
  shortcuts.
- **Hebrew and mixed test files** (Phase 5): 22 Hebrew files and 6 mixed Hebrew/English
  files in TXT, MD, DOCX and PDF (`tests/fixtures/corpus/he/`, `mixed/`), with niqqud, prefixes,
  final letters, geresh and gershayim, maqaf, numbers, one windows-1255 file and one PDF with
  reversed Hebrew. 28 questions with known answers (`eval/queries/fixture-he.jsonl`): 20 in
  Hebrew and 8 across languages.
- **Hebrew keyword search** (Phase 5): every word is handled by its script. Hebrew words lose
  their niqqud, final letters match normal ones, צה"ל and צה״ל agree, and maqaf joins like a
  hyphen. A word is also indexed without its prefixes (ו ה ב כ ל מ ש, up to 3 letters), so
  "בית" finds "ובבית"; `search.hebrew_prefixes: none` turns that off. The keyword index is
  rebuilt once, from the stored text (seconds, no re-embedding). On the Hebrew test questions
  nDCG@10 rose from 0.834 to 0.862; the English test sets are unchanged.
- **Is a change real? `deepsearch eval compare` shows a 95% range** for every change (paired
  bootstrap over the questions) and says "may be noise" when the range includes 0. nDCG@20 is
  compared too.
- **The Kol-Zchut Hebrew benchmark** (Phase 5): `scripts/kolzchut.py` downloads the public
  Kol-Zchut questions and paragraphs (evaluation only; never committed) and prepares them for
  `deepsearch eval`, so Hebrew search can be compared with published results. With `--unique` it
  scores a finished run as if repeated paragraphs were there once, as the published results do.
  The `kolzchut.yml` workflow runs the benchmark on GitHub, by hand and before each release.
- **nDCG@20 in `deepsearch eval`** next to the @10 numbers, the measure that public benchmarks
  such as Kol-Zchut publish.
- **Reversed Hebrew in PDFs is repaired** (Phase 5): some PDF makers store Hebrew lines
  backwards, so "שלום" came out as "םולש" and couldn't be found. The PDF reader now spots such
  lines by their final letters (ם ן ץ ף ך at the start of a word) and turns them back, keeping
  English words and numbers in order. On the Hebrew test questions nDCG@10 rose from 0.862 to
  0.890 (across languages 0.640 → 0.729). Already-indexed PDFs change only after a fresh index:
  `deepsearch purge`, then `deepsearch index`.
- **Language of each file and chunk** (Phase 5): `he`, `en` or `mixed`, from the share of Hebrew
  letters, instead of "en" for everything. Used for statistics and the per-language scores;
  search results don't change. Files get it when they are next indexed.
- **Option B for Hebrew keyword search, for measuring only**: `search.hebrew_prefixes: model`
  adds each Hebrew word's base form from the DictaBERT-lex model (CC BY 4.0, about 740 MB,
  downloaded on first use). The default stays `rules` (option A).
- **The quality gate covers Hebrew** (Phase 5): CI also scores the 28 Hebrew test questions and
  fails a drop of more than 2 points against their own baseline, `eval/baseline-he.json`.
- **End-to-end tests in Hebrew and across languages** (Phase 5): Hebrew questions find their file
  in the top 3 on every push; a Hebrew question finding an English file, and the reverse, is
  tested every night with the shipped model (`slow` tests, a new nightly job).

### Changed
- **The embedding model and vector size re-checked on Hebrew** (Phase 5): arctic stays (bge-m3
  ties on Kol-Zchut and is within noise on the owner's files at twice the cost), and so do
  vectors of 512 numbers (1,024: +0.004 on Kol-Zchut for twice the size; 256: −2 to −3 points on
  the owner's files). ADR-005 and ADR-011 amended.
- **README, ROADMAP and CHANGELOG agree again:** the README has a feature status table (done,
  partial or planned) and says what already works in Hebrew.
- **Roadmap reordered after an external review** (Phases 0–5 keep their numbers): incremental
  indexing and reliability (Phase 6), trust and query routing (7, new: a "No results found"
  threshold and per-query-type weights), the reranker as a measured go/no-go (8), and distribution,
  a fast-indexing choice and a usability test (9, new) now come before image search (10). Query
  understanding, OCR, storage profiles and the release move to Phases 11–14.

### Fixed
- **Hebrew in the search window** (Phase 5): a Hebrew file name shows its extension last, as in
  File Explorer (`אישור-מילואים.docx`, not `docx.אישור-מילואים`); a snippet or passage reads in
  the direction of most of its letters, so Hebrew text that starts with an English word still
  reads right to left, and code with a Hebrew comment on top left to right.
- **"No files match"** no longer shows under a file that the Names section just found; the list
  says "No other files match." instead.
- **The desktop app could hang at start** (about 1 start in 35, no window, no output): it read
  the window's handle while pywebview was still creating it, and both threads waited for each
  other. It now waits until pywebview has built the window. Found by the Windows smoke test,
  which now prints every thread's stack if a start hangs.
- **Opening a new index from two places at once** (the app's indexing and a status request) failed
  1 time in 3 with "database is locked": SQLite refuses a second simultaneous switch to WAL
  without waiting. Opening retries that step for up to 5 s.

## [0.4.0] - 2026-12-13
Phase 4: desktop app and local service. A search window opens from anywhere with
Ctrl+Shift+Space (2.6-10.8 ms from the keys to the window) or from a Desktop icon, backed by a
local service that keeps the model loaded: a warm search takes p50 60.5 ms, p95 94.6 ms end to
end on the private test set. Settings and indexing work from the window; `doctor`, `purge` and a
crash log with no data in it look after the install.

### Changed
- **The index lives in a per-user folder** (ADR-020): `%LOCALAPPDATA%\DeepSearch` on Windows,
  `$XDG_DATA_HOME/deepsearch` or `~/.local/share/deepsearch` elsewhere (`$DEEPSEARCH_HOME`
  overrides it), instead of `data/` under the folder a command ran from. `config.yaml` is also
  looked for there, after the current folder. A relative `storage:` path in a config file now
  counts from that file's folder.
- An index from before v0.4.0 in `data/` is reported, and moved only by the new
  `deepsearch move-index` (it never overwrites an index).
- **The search page's look:** cream background, soft borders, a terracotta accent, and a serif
  for the text you read (snippets and passages); a warm dark theme to match. The preview's buttons
  come before the passage, so they don't scroll away.

### Added
- `deepsearch desktop-icon` (Windows, ADR-022): a DeepSearch icon on the Desktop and in the Start menu that
  starts the desktop app with no console window. Starting the app again (the icon, or
  `deepsearch app`) now opens the running app's window instead of only saying it already runs.
- **One desktop app per data folder** (ADR-022): the app's lock and its "open your window" message are
  named after the per-user folder, so an app on another folder (like the Windows smoke test)
  neither blocks nor opens yours.
- **`deepsearch purge`** (ADR-021): deletes the index, the crash log and a stale `service.json`, after
  listing them with their sizes and asking (`--yes` skips). Never the user's files;
  `config.yaml` and the desktop icon stay. `--models` also deletes DeepSearch's own models from
  the Hugging Face cache, never another program's. Refuses while DeepSearch or an indexing run
  uses the index.
- **`deepsearch doctor`**: checks the settings, that the model is downloaded, that SQLite has
  FTS5, the database's integrity, that the database and the vector index agree (read-only; the
  next run repairs a mismatch), free disk space and the crash log. Each line says ok, warning,
  problem or skipped, with how to fix it; the command fails if a check finds a problem.
- **Crash log** (ADR-021): the desktop app and `deepsearch serve` write crashes and logged errors to
  `crash.log` in the per-user folder (capped at 1 MB, one older copy). An entry holds only the
  time, the message template, the error's type and where in the code it happened: never the
  error's message or any value, which can hold a file name or a search (tested).
- **Start banner**: when the desktop app starts, a Windows notification says it runs and how to
  open it (the shortcut, or the tray icon); a click on it opens the window. `desktop.start_banner:
  false` turns it off.
- **Local service** (`deepsearch serve`, ADR-019): loads the model once and answers on
  127.0.0.1 only (`service.port`, default 47615). Endpoints: `/api/search` (with a file-type
  filter), `/api/files/{id}`, `/api/files/{id}/preview` (the whole passage from the stored text,
  words marked; the file is never opened), `/api/files/{id}/open`, `/api/status` and `/healthz`.
  Typed requests and answers (Pydantic), with an OpenAPI description at `/api/openapi.json`.
- **Local security:** a new secret token at every start on every `/api` request (header or
  cookie), `Host` and `Origin` checks against DNS rebinding and other websites, and files opened
  only inside the indexed folders. Request lines aren't logged (they can hold query text).
- A new index run is picked up by a running service at its next search.
- `deepsearch search` asks a running service on the same index instead of loading the model:
  1.9 s for the command instead of 16 s. It falls back to searching by itself when there is no
  service, it searches another index, or it fails; `--no-service` skips it. `/api/status` now
  says which index the service searches.
- **Search page** at `/` of the service (Jinja2 + HTMX 2.0.11, vendored: no JavaScript build,
  works offline). File-name matches appear at once in their own section while the full search
  runs; the best matches follow below, with snippets, the words marked, the place in the file and
  which searches found them. A preview pane shows the whole passage from the stored text (the file
  is never opened). A file-type filter; keyboard-first: arrows select, Enter opens, Esc clears.
  Light and dark themes follow the system. `dir="auto"` on all user text, and folder paths keep
  their order with Hebrew folder names. `deepsearch serve` prints the link to open it.
- Page security (ADR-019 amendment): every page needs the token (a cookie set once from
  `/?token=`), a strict Content-Security-Policy, and no caching of results.
- **Desktop app** (`deepsearch app`, Windows; ADR-015): the search page in a window of its own
  that **Ctrl+Shift+Space** (`desktop.hotkey`) or the tray icon opens, with the service and the
  model inside the same process. The window is made once and only shown and hidden: from the
  shortcut to a visible, focused window takes 3-11 ms. It hides on Esc (in an empty search box),
  when another window is clicked (`desktop.hide_on_blur`), and after a file opens. A tray icon
  (drawn in code) with Open and Quit; no taskbar button; rounded corners on Windows 11; only one
  app runs at a time. `--hidden` starts in the tray. Shortcut and tray use the Windows API
  directly, with no extra library.
- **Show in folder:** a folder button on every result and in the preview, and Ctrl+Enter, open
  the file's folder with the file selected (`POST /api/files/{id}/reveal`, `/ui/reveal/{id}`),
  with the same checks as opening.
- **Settings** in the app and on the search page (the gear, bottom right; it opens by itself
  when no folder is set yet): add and remove the **folders to search** (paste a path, or
  Browse... in the desktop app), **folders to skip** inside them with everything they hold
  (`index.exclude_folders`), **Update index now** and **Stop**, and **Delete index** (asks first;
  your files and the folder lists stay). The lists are saved to `config.yaml` (a `.bak` copy of
  the previous file is kept). Indexing runs in the background inside the app while search keeps
  working; the footer shows its progress, and a folder taken off the list leaves the index.
  JSON twins: `GET/POST /api/folders`, `/api/folders/remove|exclude|include`, `POST /api/index`,
  `/api/index/stop`, `DELETE /api/index`; `/api/status` reports the run.
- `deepsearch app` and `serve` start with nothing indexed (the first run adds a folder in
  Settings). Two index runs on one index never overlap: a second `deepsearch index` while the app
  indexes stops with a plain message.
- **check-private** pre-commit hook: nothing private reaches git (see CLAUDE.md).
- **Tests:** the search page in a real browser (Playwright's Chromium, 9 tests, CI job `e2e-ui`
  with screenshots and traces on failure); a Windows smoke test of the real desktop app (window,
  shortcut, service); every API flow over a real socket with httpx.

### Fixed
- **Fusion:** a file missing from a list where every value is equal (one result, say a name that
  matches one file) no longer gets the same credit as the files the list found. Private set
  nDCG@10 0.857 -> 0.874 (file names 0.781 -> 0.828, codes 0.763 -> 0.803); CI set unchanged.
- **Linux:** a port just released by a stopped service (TIME_WAIT) no longer looks taken, so the
  app can restart at once.

## [0.3.0] - 2026-12-12
Phase 3: hybrid search. Meaning, keyword and file-name search, combined. On the private test
set (100 questions) nDCG@10 went from 0.733 (v0.2.0, meaning only) to 0.857.

### Added
- **Name search** (schema version 5): every file's name, extension and closest folders are
  searchable by words, and its name by 3-letter pieces (FTS5 `trigram`), so `budgt` finds
  `budget_2024.xlsx`. An exact or starts-with name match gets a bonus. Lexical and hybrid search
  include a `name` list (`search.names`, `search.name_weight`).
- **Files kept by name only:** files of other types (images, zips, installers), files over the
  size limit and OneDrive online-only files are stored by name (status `name_only`, no text), so
  name search finds them. Files skipped as possibly secret, hidden or excluded still get no entry.
  A name-only file is read as soon as its type is supported.
- **Snippets with marked words:** each result shows the ~250 characters of its best chunk with
  the most query words, marked through the same normalizer as the keyword index. Hybrid results
  say which searches found them (`meaning`, `words` or `meaning + words`).
- **`deepsearch compact`:** merges the keyword index and rewrites the database without its free
  space (VACUUM); `index` suggests it when over 10 MB and a quarter of the file is free. On the
  owner's index (a copy), after the text cap: 69.4 MB -> 21.0 MB.
- **Search modes:** `search.mode` in config.yaml or `deepsearch search --mode` picks semantic,
  lexical (no model needed) or hybrid search (`search.fusion`: rrf, zscore or linear). Eval
  reports record the search, and
  `deepsearch eval pool` also pools keyword search, so files only it finds are graded.
- **Text cap per file** (`chunking.max_text_mb_per_file`, default 4 MB): only a file's first
  4 MB of text (about 1,000 pages) is stored for keyword search. On the owner's index one data
  dump held 80% of all stored text; the cap drops about 24.6 MB. Changing the cap re-reads only
  the files it affects. A file bigger than the cap is chunked only up to twice the cap (the
  tokenizer was 142 s of an 8-minute run for one 28 MB file); a property test checks the
  chunks are the same as chunking everything.
- **Indexing profile:** `deepsearch index --profile` shows seconds per stage. On the test corpus,
  embedding is 94-98% of indexing time. On the owner's real folders, from scratch: 33 min 23 s,
  with embedding 97.7% of it. `scripts/bench_engines.py --ort` compares ONNX Runtime graph
  optimization settings; none was measurably faster, so nothing changed.
- **Keyword index** (`store/keywords.py`, schema version 4): an SQLite FTS5 table with the
  normalized words of every chunk, including the long-file chunks kept without a vector. It is
  contentless (no second copy of the text), written and deleted in the same transaction as the
  chunks, and shared by copies of a file. An existing index is filled from its stored text when
  it is upgraded (no re-embedding; the owner's 25,504 chunks took 33 s), and rebuilt by itself
  if the word analyzer changes. Measured on the owner's index: 18.9 MB of keyword index for
  35.7 MB of text; a keyword query takes ~2.5 ms.
- **Keyword search** (`search/lexical.py`): BM25 over the 200 best-matching chunks, ranked per
  file by its best chunk. The ranking rule (best chunk per file, copies as one result, only
  indexed files, repeatable order) moved to `search/results.py` and is now shared with meaning
  search, so the two lists can be combined.
- **Fusion and hybrid search** (`search/fusion.py`, `search/hybrid.py`): three ways to combine
  meaning and keyword results behind one interface: reciprocal rank fusion (k = 60), weighted
  z-scores (per-list normalization, an idea from Mesa) and a weighted min-max sum. Each result
  keeps the chunk from the list where it ranked best and says which searches found it
  (`matched_by`). An ablation of ten variants chose the default (ADR-006).

### Changed
- **Chunk text is stored compressed** (zlib, schema version 6, ADR-018): the owner's index went
  from 22.8 to 14.9 MB, and snippets read just as fast. `storage.chunk_text: plain` stores it as
  is. The next `deepsearch index` repacks an existing index; `deepsearch compact` then gives the
  space back.
- **Hybrid search is the default** (ADR-006): meaning, keyword and name search, combined by
  min-max fusion with keywords and names weighted 0.3. On the private test set nDCG@10 is 0.857
  (meaning only: 0.733). `--mode semantic` keeps the old behaviour.

### Fixed
- Fusion no longer marks down a file without text in lists that can't hold it, so an exact name
  match on a photo or a zip now ranks first.

## [0.2.0] - 2026-12-12
Phase 2: evaluation harness. Every change is now measured, and the measurements chose the model,
the vector size, the search method and the indexing speedups. The owner's folders went from an
estimated ~37 hours of indexing to 47 minutes.

### Added
- **Long files: only the first 200 chunks are searched by meaning** (ADR-004 amendment,
  `chunking.max_chunks_per_file`, `null` for no cap). The rest of the file is stored for keyword
  search (Phase 3). In the owner's folders, two files (a dataset and a build log) held ~24,000 of
  ~35,000 chunks. Changing the cap embeds again only the files it affects. `deepsearch index` and
  `deepsearch stats` say how many chunks wait for keyword search. Schema version 3 (upgraded in
  place).
- Groundwork for keyword search (Phase 3): a per-language text normalizer (`text/normalize.py`,
  English in `text/english.py`). The same function cleans indexed text and queries: case,
  accents (café → cafe), full-width letters, and identifiers kept whole and in parts
  (`INV-2024-11` → `inv202411`, `inv`, `2024`, `11`). Not used by search yet.
- Build output of code projects is skipped: folders named `build`, `dist`, `out`, `target`,
  `bin` or `obj` right next to a project file (`package.json`, `build.gradle`, `Cargo.toml`,
  `*.csproj`…). A folder with such a name elsewhere is still indexed (`index.build_folders`,
  `index.project_files`). In the owner's folders this left out 378 build files, among them 210
  compressed files named `.txt` that couldn't be read.
- Indexing handles each folder's files smallest first, so most files are searchable at the first
  save and huge ones come last.
- **Copies share one set of chunks and vectors** (ADR-016): a file with the same bytes as a stored
  one is linked to its content instead of being read and embedded again, and is searchable at once.
  Search shows one result per content with every location (`also at ...`); `deepsearch index`
  counts the copies and `deepsearch stats` says how many files are copies. In the owner's folders,
  copies held 45,516 of 80,824 chunks. The index database moves to schema version 2, upgraded in
  place on first use without embedding anything. Evaluation still counts copies as separate files.
- Exact vector search (`ExactIndex`, numpy only): compares the query with every vector, so it
  always returns the true top results; 776 bytes per chunk on disk at 384 dimensions. Equal scores
  come back in chunk-id order. `vector_index.kind` (`auto` / `hnsw` / `exact`) picks the kind of a
  new index; a saved index opens as the kind its file holds.
- Repeatable results: files with equal scores are ordered by path, and a file's equal chunks by
  chunk id, so the same query gives the same results every run.
- `deepsearch.eval`: a checked loader for the evaluation queries (`queries.py`, mistakes named
  by line) and the metrics Recall@k, MRR@10, nDCG@10 (graded) and latency percentiles
  (`metrics.py`), tested against hand calculations.
- `deepsearch eval --queries <file> --corpus <folder> [--config] [--name] [--out]`: indexes the
  corpus (kept in `cache/<name>/` next to the queries' folder), runs every query, and writes a
  Markdown and a JSON report: averages overall and by type, author and language, latency p50/p95,
  top-result scores with and without an answer, and the worst misses. A private queries file
  gets private reports.
- `deepsearch eval compare A.json B.json [--max-drop 0.02]`: each metric in both runs and the
  change, overall and per query type; with `--max-drop`, exit code 1 if nDCG@10 or Recall@10 fell
  by more (the quality gate). Runs of different queries or grades are refused.
- Grading by pooling, for a new set of queries: `deepsearch eval pool --queries Q --corpus C
  --config A --config B` searches every query with each configuration and writes one Markdown
  grading sheet with each query's merged top files (who found them, at which rank, a snippet);
  `deepsearch eval grade SHEET --queries Q --corpus C` writes the grades into the queries file, and
  saves nothing while a query is left ungraded. Grades already given are kept when pooling again;
  in the sheet, each question shows its *Answer* (the files marked 2) at the top, and the marked
  files come first. `eval/configs/e5-small.yaml`, `arctic.yaml` and `bge-m3.yaml` select the model.
- Quality gate in CI: the `quality-gate` job evaluates the test corpus with the real model and
  fails if nDCG@10 or Recall@10 falls more than 2 points below `eval/baseline.json` (first
  baseline: nDCG@10 0.947, Recall@10 0.990 with e5-small).
- Nightly evaluation (`nightly.yml`): the test corpus on Ubuntu and Windows with each vector index
  kind (`eval/configs/exact.yaml`, `hnsw.yaml`), compared with the baseline, reports kept.
- `scripts/bench_models.py`: download size, load time, memory, indexing speed, query time and
  test-corpus quality per model, each in a fresh process. It compared eight candidates on the dev
  laptop; two go on to the private-corpus comparison and are in the registry (pinned, prompts from
  their model cards): bge-m3 and snowflake-arctic-embed-l-v2.0. A registry entry can allow a model's
  own code (`trust_remote_code`) only after that code was reviewed at the pinned version.
- On the CPU every model is loaded in 32-bit precision. Models stored in 16-bit were kept in 16-bit
  by transformers 5.x and ran up to 6× slower (Qwen3-Embedding-0.6B: 0.10 → 0.61 chunks/s).
- `scripts/bench_vectors.py` and the hand-started `bench.yml` workflow: time the exact and HNSW
  indexes as they grow (search p50/p95 idle and busy, recall@10, build, memory, file, save, load).
- `scripts/bench_vector_size.py`: index size against search quality on an index already built —
  shorter vectors (Matryoshka) × float16 / int8 / binary numbers; only the queries are embedded.

### Changed
- **The model runs on ONNX Runtime by default, from its int8 file** (ADR-005 amendment,
  `models.backend: onnx`; `torch` keeps PyTorch): arctic indexes 1.8-3.7x faster on the CPUs
  measured, with the same quality (private nDCG@10 0.888 against 0.891), and the download is
  0.6 GB instead of 2.3 GB. Each registry model names its ONNX file (`models.onnx_file` overrides
  it). Idle ONNX threads sleep instead of spinning, which made searches 3-6x slower on CPUs with
  fast and slow cores. onnxruntime (MIT) is now a required dependency. The engine is recorded with
  the index, so an index made with PyTorch is embedded again once. `deepsearch stats` names the
  engine.
- **Smaller vectors by default (ADR-011 amendment):** arctic's vectors are stored at 512 of their
  1024 numbers, each in 1 byte (int8, with one scale per vector): ~375 MB of vectors per GB of plain
  text instead of ~1,472, with no loss measured (nDCG@10 0.891 private, 0.981 test corpus). New
  settings `models.dims` and `vector_index.precision`. The exact index file is format 2 (format 1
  still opens); an index made at another size is embedded again on the next `deepsearch index`.
  HNSW keeps float16 (its int8 fails the ≥ 0.99 recall rule).
- **The default embedding model is snowflake-arctic-embed-l-v2.0** (ADR-005): best on the private
  corpus (nDCG@10 0.891 against e5-small's 0.790) and on English questions about Hebrew files
  (0.995 against 0.336), with Matryoshka for smaller indexes later. A 2.3 GB download, and indexing
  is ~8x slower on a CPU. An index made with e5-small has to be made again. Tests and CI keep
  multilingual-e5-small (`DEEPSEARCH_MODELS__EMBEDDER`).
- The grading sheet's snippets drop the file's own Markdown title marks (`#`).
- **Exact vector search is the default** (`vector_index.kind: exact`; ADR-003 amendment): on
  Windows it is faster than HNSW below ~250k chunks, needs no build time and never misses. HNSW
  is an option (`kind: hnsw`). The `auto` setting is removed.

### Fixed
- DeepSearch works when Windows Smart App Control blocks usearch (seen on the dev machine on
  2026-12-09): `auto` (the default) falls back to exact search, an HNSW index that can no longer be
  read is rebuilt with the reason in the report, and `deepsearch --version` / `stats` no longer
  import usearch at all.

## [0.1.0] - 2026-12-08

Phase 1 — Semantic core: index folders of English documents and search them by meaning from the
command line, entirely offline.

### Added
- `deepsearch index [folders]`, `deepsearch search "<query>" [--top N]`, `deepsearch stats` and
  `deepsearch models download`: live progress while indexing; results with the page or lines of
  the best passage, the path and a snippet; stats without loading the model; UTF-8 output to pipes.
- Scanner with Windows-aware skip rules: hidden and system files, excluded names, Python
  environments, system folders at a drive root, symlinks and junctions (never followed), OneDrive
  online-only files (never downloaded), a size limit, and paths longer than 260 characters.
- Files that usually hold secrets (keys, certificates, password databases, `.env` and credential
  files) are never indexed (`index.sensitive`).
- Extractors: TXT and Markdown with encoding detection (e.g. cp1252, cp1255), Word (paragraphs and
  tables), PDF (text per page, pypdfium2).
- Paragraph-first chunker: ~400 tokens with ~50 of overlap, counted with the model's tokenizer,
  each chunk with its page, Word block or line range ([ADR-004](docs/adr/ADR-004-chunking.md)).
- The file's cleaned name and folder are put in front of its first chunk when it is embedded.
- An `Embedder` interface, a `FakeEmbedder` for tests, and a model registry (pinned revision,
  prompts, Matryoshka sizes, license); multilingual-e5-small on CPU-only torch, loaded offline.
- HNSW vector index (usearch, float16, 512 candidates per search), the only copy of the vectors
  ([ADR-003](docs/adr/ADR-003-vector-index.md)).
- SQLite schema with migrations, and an indexing pipeline: change detection (size and time, then
  sha256), a transaction per file, safe saves (`pending` until the vector index is saved), repair
  after a crash, failed and empty files recorded, deleted files removed, unreachable folders kept,
  and a model change that embeds everything again.
- Semantic search that ranks files by their best chunk and points at its page or lines.
- English test corpus grown to 100 files in folders, and 56 evaluation queries (48 by Claude, 8 by
  the owner).
- CI: a real-model job on Ubuntu and Windows with the model cached (`model` marker).

### Changed
- Non-commercial model licenses are allowed: DeepSearch is a personal project
  ([ADR-014](docs/adr/ADR-014-non-commercial-models.md)); scipy's bundled GCC runtime libraries
  are an approved, checked exception ([ADR-013](docs/adr/ADR-013-scipy-gcc-runtime-exception.md)).
- Roadmap: storage profiles as Phase 11 ([ADR-011](docs/adr/ADR-011-storage-profiles.md),
  proposed), scanned PDFs in Phase 10, a desktop search window in Phase 4, the evaluation set
  started early, and ideas from a review of Kensaku placed in Phases 1–12 (e.g. measuring exact
  search against HNSW in Phase 2).

### Fixed
- Vectors are added on one thread: usearch's parallel add could leave a vector that no search
  reaches (usearch issue #735).
- On Windows, saving the vector index waits while a search is reading it.
- Files that OneDrive made online-only no longer drop out of the index.
- Models load when Windows Smart App Control blocks the `kernels` library, and hub kernels are
  turned off (`use_kernels=False`); a library that can't load gives a short error.

## [0.0.1] - 2026-12-05

Phase 0 — Infrastructure: project skeleton, CI on Ubuntu + Windows, English test corpus, roadmap.

### Added
- Project instructions, roadmap and Claude Code commands.
- The owner's design doc for models and architecture: `docs/design/model-choices.md`.
- Repository hygiene: MIT license, `.gitignore`, `.gitattributes`, README, changelog, third-party
  register, ADR template.
- Python package skeleton (`src/deepsearch`, uv, Python 3.12) and `deepsearch --version`.
- Settings: defaults < `config.yaml` < `DEEPSEARCH_<SECTION>__<KEY>` env vars, with clear errors
  for typos and invalid values (`config.yaml.example` documents every key).
- Automated check that SQLite FTS5 (with `unicode61 remove_diacritics 2`) is available.
- pre-commit hooks (run via `python -m`), CI on Ubuntu + Windows (ruff, pyright, tests,
  pre-commit, gitleaks history scan) and a GPL-family license check.
- Test layout with level markers applied from the folder (`unit`, `integration`, `e2e`, `e2e_ui`).
- Synthetic English test corpus: 24 documents (TXT, MD, DOCX, PDF) in `tests/fixtures/corpus/en/`,
  generated reproducibly by `tests/fixtures/generate_corpus.py`, with a test that the committed
  files are up to date.

### Changed
- Roadmap translated to English and reordered: English first, Hebrew + cross-lingual search as a
  dedicated Phase 5 ([ADR-001](docs/adr/ADR-001-english-first.md)).
- Roadmap updated after a design review of model and architecture choices: commercial-use-only
  model licenses, embedding model candidates (incl. Matryoshka sizes), query/document prompts,
  offline model loading, file-name search, score threshold, incremental-indexing details and a
  concrete image-search plan.
- Image search becomes a core phase (Phase 6) and search inside recordings moves to future additions
  ([ADR-002](docs/adr/ADR-002-images-core-audio-future.md)); incremental indexing is now Phase 7.
- Roadmap decisions from the design review: an HNSW vector index from the start, file names prepended
  to the first chunk, Qwen3-Reranker-0.6B as a second reranker candidate, and a model change rebuilds
  the index from scratch.
- Phase 5 adds the public Kol-Zchut Hebrew retrieval benchmark (evaluation only; the data is never
  committed).

[Unreleased]: https://github.com/Reefk/Unbury/compare/v1.2.0...HEAD
[1.2.1]: https://github.com/Reefk/Unbury/releases/tag/v1.2.1
[1.2.0]: https://github.com/Reefk/Unbury/releases/tag/v1.2.0
[1.1.0]: https://github.com/Reefk/Unbury/releases/tag/v1.1.0
[1.0.0]: https://github.com/Reefk/Unbury/releases/tag/v1.0.0
[0.15.1]: https://github.com/Reefk/Unbury/releases/tag/v0.15.1
[0.15.0]: https://github.com/Reefk/Unbury/releases/tag/v0.15.0
[0.14.0]: https://github.com/Reefk/Unbury/releases/tag/v0.14.0
[0.13.2]: https://github.com/Reefk/Unbury/releases/tag/v0.13.2
[0.13.1]: https://github.com/Reefk/Unbury/releases/tag/v0.13.1
[0.13.0]: https://github.com/Reefk/Unbury/releases/tag/v0.13.0
[0.12.3]: https://github.com/Reefk/Unbury/releases/tag/v0.12.3
[0.12.2]: https://github.com/Reefk/Unbury/releases/tag/v0.12.2
[0.12.1]: https://github.com/Reefk/Unbury/releases/tag/v0.12.1
[0.12.0]: https://github.com/Reefk/Unbury/releases/tag/v0.12.0
[0.11.3]: https://github.com/Reefk/Unbury/releases/tag/v0.11.3
[0.11.2]: https://github.com/Reefk/Unbury/releases/tag/v0.11.2
[0.11.1]: https://github.com/Reefk/Unbury/releases/tag/v0.11.1
[0.11.0]: https://github.com/Reefk/Unbury/releases/tag/v0.11.0
[0.10.0]: https://github.com/Reefk/Unbury/releases/tag/v0.10.0
[0.9.0]: https://github.com/Reefk/Unbury/releases/tag/v0.9.0
[0.8.0]: https://github.com/Reefk/Unbury/releases/tag/v0.8.0
[0.7.0]: https://github.com/Reefk/Unbury/releases/tag/v0.7.0
[0.6.0]: https://github.com/Reefk/Unbury/releases/tag/v0.6.0
[0.5.0]: https://github.com/Reefk/Unbury/releases/tag/v0.5.0
[0.4.0]: https://github.com/Reefk/Unbury/releases/tag/v0.4.0
[0.3.0]: https://github.com/Reefk/Unbury/releases/tag/v0.3.0
[0.2.0]: https://github.com/Reefk/Unbury/releases/tag/v0.2.0
[0.1.0]: https://github.com/Reefk/Unbury/releases/tag/v0.1.0
[0.0.1]: https://github.com/Reefk/Unbury/releases/tag/v0.0.1
