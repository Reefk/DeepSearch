# DeepSearch

[![CI](https://github.com/Reefk/DeepSearch/actions/workflows/ci.yml/badge.svg)](https://github.com/Reefk/DeepSearch/actions/workflows/ci.yml)

## One search box for all your files: documents, pictures and code

> **Main goal:** find any file on your computer by describing it in your own words, the way you
> remember it, not by its exact name or the folder it is in. Documents, pictures and code, in
> Hebrew or English, in one private search that runs on your own PC.

People don't remember what a file is called; they remember what it is about. DeepSearch
understands the meaning of a question and matches it with what each file holds:

- 📄 **Documents**, found by what they say.
- 🖼️ **Pictures**, found by what they show.
- 💻 **Code**, found by its name and its project.
- 🌍 **Across languages**: a question in Hebrew finds a file in English, and the other way round.

Everything comes back in **one ranked list**, with a preview that shows *why* each file matched.
It all runs locally: no cloud, no account, and your files never leave the computer, unless you choose to let an
[AI assistant](docs/ai-assistants.md) search some of them.

![A 21-second demo of three searches. "How much does the apartment cost each month" finds the lease and shows the rent. "A dog running in a field" finds photos of dogs. A question in Hebrew about what to do before moving finds an English moving checklist.](docs/images/demo.webp)

| 🖼️ Photos, by what they show | 💻 Code, by name and project |
|---|---|
| ![The query "food on a plate" in the Images tab: square photos fill the window, a salad, a plate of falafel and slices of bread first, each with a small sign that says it was found by what it shows.](docs/images/search-photos.png) | ![The query "budget" with the Code filter on: a Python script, a JavaScript file, a TOML file and a SQL file of a budget-tracker project.](docs/images/search-code.png) |
| **📄 Documents, by what they say** | **🌍 Works in Hebrew and English: one search finds files in both** |
| ![The query "how much does the apartment cost each month" in the Documents tab: an apartment lease summary in Word comes first, and the preview shows its monthly rent.](docs/images/search-documents.png) | ![The Hebrew query for an apartment rental contract finds the Hebrew contract PDF first, with the search words marked on its page in the preview, then an English lease summary by meaning.](docs/images/search-hebrew.png) |

*All pictures here are from a demo index of made-up files and public photos.*

## Architecture
Everything here runs on your computer, except Claude itself, which is optional. Purple boxes use an AI model.

```mermaid
%%{init: {"flowchart": {"rankSpacing": 26, "nodeSpacing": 28, "wrappingWidth": 420, "padding": 9}}}%%
flowchart TB
    files["📁 <b>Your files</b>: documents, tables, photos, code<br>watchdog notices every change"]

    files --> read["<b>Read documents</b><br>pypdfium2 · python-docx<br>openpyxl · python-pptx"]
    files --> ocr["<b>Read scans and text in photos</b><br>PaddleOCR models (ONNX)<br>Hebrew + English"]
    read --> chunk["<b>Cut and clean the text</b><br>400-token chunks that overlap by 50<br>Hebrew prefixes and niqqud handled"]
    ocr --> chunk

    files -- "names and folders" --> fts
    chunk --> fts[("<b>Words and names</b><br>SQLite FTS5 · BM25<br>typo matching")]
    chunk --> vec[("<b>Meaning</b><br>Snowflake Arctic Embed L v2<br>ONNX int8 · 512-number vectors<br>exact vector search")]
    files -- "photos" --> pvec[("<b>What photos show</b><br>SigLIP 2 Large (ONNX)<br>1024-number vectors<br>opus-mt for Hebrew searches")]

    fts --> fuse["<b>Hybrid search: one ranked list</b><br>type and date filters · weighted score fusion<br>weights chosen per query · photos join by rank<br>“No results found” when nothing fits"]
    vec --> fuse
    pvec --> fuse

    fuse --> api["<b>Local service</b> · FastAPI + uvicorn, only on 127.0.0.1"]
    api --> win["<b>Desktop app</b><br>pywebview · HTMX · Jinja2"]
    api --> cli["<b>Command line</b><br>Typer · Rich"]
    api --> mcp["<b>Claude</b><br>MCP server · shared folders only"]

    classDef model fill:#ede9fe,stroke:#7c3aed,color:#1f2937
    classDef data fill:#dcfce7,stroke:#16a34a,color:#1f2937
    classDef step fill:#dbeafe,stroke:#2563eb,color:#1f2937
    class ocr,vec,pvec model
    class files,fts data
    class read,chunk,fuse,api,win,cli,mcp step
```

| Model | What it does | How it runs |
|---|---|---|
| [Snowflake Arctic Embed L v2](docs/adr/ADR-005-embedding-model.md) | Turns text and searches into vectors, so they match by meaning, also between Hebrew and English | ONNX Runtime, int8, on the CPU |
| [SigLIP 2 Large](docs/adr/ADR-008-image-model.md) | Puts photos and words in one space, so words find photos | ONNX Runtime, on the CPU |
| [PaddleOCR models](docs/adr/ADR-012-ocr-engine.md) | Read the text in scanned pages, photos and screenshots | ONNX Runtime, on the CPU |
| [opus-mt](docs/adr/ADR-008-image-model.md) | Translates a Hebrew photo search to English | ONNX Runtime, int8, on the CPU |

Each choice was measured first ([results](#measured-results)). [How it works](#how-it-works) explains the steps, and
[docs/architecture.md](docs/architecture.md) has the details.

### Where it is today
DeepSearch is built in phases, and each one is measured before it becomes the default
([ROADMAP.md](ROADMAP.md)).

| Kind of file | Works today | Coming |
|---|---|---|
| 📄 Documents (TXT, MD, DOCX, PDF, PPTX) | ✅ by meaning, by words and by name, in Hebrew and English, scanned PDFs included; types and dates in the search are filters ("PDFs from last week") | — |
| 📊 Tables (XLSX, CSV) | ✅ by meaning, by words and by name: the first 200 rows of each sheet | — |
| 🖼️ Pictures | ✅ by what they show, by the text in them (screenshots, photos of a page), in English or Hebrew, and by name and folder; an Images filter with thumbnails | — |
| 💻 Code | ✅ by name and folder, with a Code filter | — |
| 🗂️ Anything else (old .doc and .xls files, zips, videos…) | ✅ by name and folder | — |

> ✅ **[v1.0.0](CHANGELOG.md) is out**, the first full release. New lately: a **cleaner search
> page** with a grid of large cards, a full grid of photos and the real page of a PDF in the preview; **sorting**, and search in
> one **folder or date range**; and DeepSearch **installs, updates and uninstalls** like any other
> program. See [what works today](#feature-status).

**Contents:** [Architecture](#architecture) · [Why](#why-deepsearch) · [What it does](#what-it-does-today) ·
[How it works](#how-it-works) · [Quick start](#quick-start) · [With Claude](#use-it-with-claude-mcp) · [Measured](#measured-results) ·
[Roadmap](#roadmap-and-final-goal) · [Privacy](#privacy-and-security) ·
[Development](#development) · [Credits](#credits)

## Why DeepSearch
Most file search finds a file only if you remember its exact name or the exact words inside it.
But people remember what a file is *about*, not what it is called. DeepSearch is built for that:
a local search by meaning, fast, and not only by the exact name.

- **Type what you remember.** "The contract with the landlord" or "notes about the budget
  meeting" finds the file even when those words are not in its name. It understands meaning
  (embeddings), and it still matches exact names and words (hybrid search).
- **Everything stays on your PC.** The index, the model and the search all run locally. No cloud,
  no account, and no file leaves the computer. It works offline. (Search from
  [AI assistants](docs/ai-assistants.md) sends them what they find; it is off until you turn it on.)
- **Fast.** Results appear as you type, a warm search takes about 0.2 seconds (0.1 without photo search), and
  **Ctrl+Shift+Space** opens the search window from anywhere.
- **Hebrew and English.** Built for English first ([ADR-001](docs/adr/ADR-001-english-first.md));
  Hebrew and cross-language search added and measured in Phase 5 (v0.5.0).

## Goals
- **Hybrid search**: semantic (embeddings) + lexical (BM25), in English, in Hebrew and across the
  two languages.
- **Every kind of file in one list**: documents by content, photos by what they show, code and
  everything else by name.
- **Measured**: every improvement is backed by numbers (nDCG@10, Recall@10, MRR) in an ablation
  table.
- **Private by design**: everything runs locally; no paid APIs; your files never leave your
  machine unless you say so.

## What it does today
- **Searches by meaning.** "washer stuck full of water" finds `washing-machine-error-codes.txt`,
  even though the file never says "washer".
- **Finds exact words and codes.** `INV-2024-11` finds the invoice with that number (BM25
  keyword search). A search with a code in it (an invoice number, error code, version or
  command flag) gives exact words more weight (v0.7.0).
- **Says "No results found"** (v0.7.0) when no word of the search is in your files and nothing
  is close in meaning, instead of showing the least-bad file. The closest matches are one click
  away.
- **Finds photos by what they show** (v0.10.0). "a dog running in a field" finds the dog photo
  named `IMG_2034.jpg`, and so does the same search in Hebrew: a small local model translates the
  photo part of a Hebrew search to English, and the page shows the English words it used. Photos
  join the one result list only when they match well, and documents that clearly match keep the
  first places. Photos show as a large grid of pictures, and iPhone photos (HEIC) are
  read too ([ADR-028](docs/adr/ADR-028-heic-photos.md)).
- **Reads scanned PDFs** (v0.12.0). Pages that are only a picture are read by a small local model,
  in Hebrew and English, after everything else is indexed (about 5 seconds a page). A result says
  "page 3 (scan)", and pages it can't read well are left out
  ([ADR-012](docs/adr/ADR-012-ocr-engine.md)).
- **Finds the text inside photos and screenshots** (v0.12.3), in Hebrew and English: a chat, a
  receipt, a photo of a page. The photo shows the matching line, marked "text in photo". Reading them
  takes 15 to 45 minutes per 1,000 photos, in the background, after everything else.
- **Searches inside Excel, CSV and PowerPoint files.** "Phone number of the locksmith" finds the
  spreadsheet it is in, with its sheet. The first 200 rows of each sheet are read, and a table with a
  password column is left out ([ADR-029](docs/adr/ADR-029-tables-and-slides.md)).
- **Finds files by name, typos included.** `budgt` finds `budget_2024.xlsx`. Photos, code,
  zips and other files whose text isn't read are found by name and folder, and the
  type filter shows only Images, Code, PDFs and more.
- **Understands types and dates** (v0.11.0). "PDFs from last week about taxes" searches only last
  week's PDFs, in English and Hebrew, and a search that starts with "photo" or "document" shows only
  those (v0.12.0). The page shows each filter it read, with an ✕ to remove it. Good matches
  that a filter leaves out are listed under it, so a wrong guess never hides a file
  ([ADR-027](docs/adr/ADR-027-filters-in-the-query.md)).
- **Shows why a file matched:** the page or lines of the best passage, a snippet with your words
  marked, and which searches found it (`meaning`, `words` or both).
- **Searches in Hebrew** (v0.5.0). "בית" also finds "ובבית", with or without niqqud;
  Hebrew that a PDF stored backwards is repaired; and a question in one language can find a file
  in the other. When the best match is in the other language, exact words count less, since
  they can't match (v0.8.0).
- **Search page and desktop app.** Names appear as you type and the best matches follow, as a grid of
  large cards. Beside it, a preview shows the real page of a PDF, the text of other files, or the photo. Tabs show
  only documents or images, menus narrow the search to a type, folder or date, and results can be
  sorted by newest, largest or name. On Windows, **Ctrl+Shift+Space** opens the search window from
  anywhere.
- **Keeps the index up to date by itself** (v0.6.0). The app watches your folders: a
  file you save, add, rename or delete is searchable again in a few seconds. Indexing runs in its
  own process, so search stays quick, and a small green bar shows how many files are done. Copies
  of a file are stored once, and chunk text is compressed.

| One search, every kind of file | Exact codes: "invoice INV-2024-11" | Dark theme: search by meaning |
|---|---|---|
| ![DeepSearch search page: the query "budget" finds a spreadsheet, a Python script, a JavaScript file, a PDF and a Word file by name, then the best matches by meaning and by words, among them a project README. The files are large cards in a grid; on the right, a narrow preview shows the page of the selected PDF with the search word marked.](docs/images/search-light.png) | ![The query "invoice INV-2024-11": three invoice files match by name, the right one is first, and the preview marks the invoice number.](docs/images/search-invoice.png) | ![Dark theme. The query "washer stuck full of water" finds the washing machine error codes file first, though it never says "washer".](docs/images/search-dark.png) |

| A scanned letter, found by the text in the picture | A photo search in Hebrew |
|---|---|
| ![The query "letter about the stolen bicycle" finds a scanned PDF first, with the scanned page in the preview.](docs/images/search-scan.png) | ![The Hebrew query for "a dog running in a field" in the Images tab: the line "Photos searched as: A dog running in the field" and dog photos first.](docs/images/search-photos-he.png) |

The page is white and light grey with one blue, with a matching dark theme that follows the system setting.
Screenshots come from a demo index of made-up files (the test corpus, plus made-up photos and a
small made-up code project and a made-up scanned letter); the photo searches use the public-domain test photos.

### Feature status
| Feature | Status |
|---|---|
| Search by meaning, by words and by file name, combined | ✅ done (v0.3.0) |
| Desktop window, search page, settings, `doctor` and `purge` (app: Windows only) | ✅ done (v0.4.0) |
| Hebrew: keyword search, backwards PDFs, right-to-left display | ✅ done (v0.5.0) |
| Cross-language search (Hebrew ↔ English) | ✅ done (v0.5.0); better in v0.8.0, still the weakest query type |
| A reranker (a second model re-reads the top results) | measured, left off (v0.8.0, [ADR-009](docs/adr/ADR-009-reranker.md)) |
| Photos, code and other files by name and folder, with a type filter | ✅ done (v0.3.0, filter v0.4.0) |
| Keeping the index up to date by itself (folder watcher, start-up check, unplugged drives) | ✅ done (v0.6.0) |
| "No results found" when nothing matches; codes lean on exact words | ✅ done (v0.7.0) |
| A portable Windows zip that needs no Python; the model downloads on first start | ✅ done (v0.9.0, [ADR-025](docs/adr/ADR-025-portable-build.md)) |
| A smaller model for a faster first index | measured, not offered (v0.9.0, [ADR-026](docs/adr/ADR-026-fast-indexing-model.md)) |
| Editing a file re-embeds only the changed part; indexing pauses on battery | ✅ done (v0.9.0) |
| Photos by what they show, in English and Hebrew, in the same result list | ✅ done (v0.10.0, [ADR-008](docs/adr/ADR-008-image-model.md)) |
| Types and dates in the search as filters, in English and Hebrew | ✅ done (v0.11.0, [ADR-027](docs/adr/ADR-027-filters-in-the-query.md)) |
| Text inside scanned PDFs (OCR), Hebrew and English | ✅ done (v0.12.0, [ADR-012](docs/adr/ADR-012-ocr-engine.md)) |
| Files as a large grid; a "starting" window; start with Windows; an indexed bar | ✅ done (v0.12.1) |
| Text inside photos and screenshots, Hebrew and English | ✅ done (v0.12.3, [ADR-012](docs/adr/ADR-012-ocr-engine.md)) |
| Disk use in Settings: sizes, clean up the index, remove old models | ✅ done (v0.13.0) |
| Claude Code and Claude Desktop can search the folders you share, off by default ([guide](docs/ai-assistants.md)) | 🚧 next (v1.1.0, [ADR-031](docs/adr/ADR-031-search-from-ai-assistants.md)) |

## Use it with Claude (MCP)
Claude can search your files with DeepSearch and answer from them: *"when does my lease end?"* DeepSearch is an
**MCP server**, the open way to give an AI assistant tools. It works with **Claude Desktop** (one button in Settings)
and **Claude Code** (one command). The [guide](docs/ai-assistants.md) shows how. New in v1.1.0, the next release.

**Is it better than Claude alone?** The same Claude looked for the same 25 files in a real folder of 26,702 files,
once with only its own tools and once with DeepSearch too:

| 25 searches, 60 seconds at most for each | Claude alone | Claude with DeepSearch | |
|---|---|---|---|
| ⏱️ Time | 830 s | **310 s** | **63% less** |
| 🪙 Tokens | 2.70 million | **1.30 million** | **52% less** |
| 🎯 Files found | 15 of 25 | **21 of 25** | +6 |

In a small folder (1,859 files) both found all 25, and DeepSearch saved 37% of the time and 28% of the tokens. It
doesn't help with what is inside code files, and indexing comes first (30 minutes for the small folder, once). One run
for each question, with Claude Sonnet 5.6: [how it was tested, and its limits](docs/ai-assistants-test.md).

**You choose what Claude sees.** It is off until you turn it on, and Claude gets only the folders you share. The text it
finds there is sent to Claude, in the cloud. It can search and read, but not change anything.

## How it works
The steps of the [architecture graph](#architecture) in words; [docs/architecture.md](docs/architecture.md) has the
whole of it.

- **Meaning search.** Each chunk of text becomes a vector (a list of numbers) with a multilingual
  embedding model ([ADR-005](docs/adr/ADR-005-embedding-model.md): snowflake-arctic-embed-l-v2.0,
  ONNX Runtime, int8, 512 numbers). A query finds the chunks with the closest vectors. It finds
  paraphrases, and an English question can find a Hebrew file.
- **Keyword search (BM25).** The same words, ranked by how rare they are. Codes such as
  `INV-2024-11` are indexed whole and in parts. Hebrew words are also indexed without their
  prefixes ([ADR-007](docs/adr/ADR-007-hebrew-keyword-analysis.md)). SQLite FTS5.
- **File-name search.** Names and folders by word, plus 3-letter pieces for typos. An exact name
  match gets a bonus.
- **Fusion.** The three lists are scaled to 0-1 (min-max) and added with weights, so a file found
  by several searches rises ([ADR-006](docs/adr/ADR-006-search-mode.md)).
- **Photos by what they show.** A second model, SigLIP 2 (ONNX, 1024 numbers a photo), puts
  photos and short texts in one space, so a search's text finds the photos closest to it. It reads
  English, so a Hebrew search is first translated by opus-mt (a small local translator, loaded at
  the first Hebrew photo search). The two models' scores can't be compared, so photos join the
  list by rank, and only when they are close; documents that clearly match keep the first three
  places ([ADR-008](docs/adr/ADR-008-image-model.md)).
- **One index, one copy.** Vectors live only in their own file
  ([ADR-003](docs/adr/ADR-003-vector-index.md)), copies of a file share one set
  ([ADR-016](docs/adr/ADR-016-shared-duplicates.md)), and chunk text is stored compressed
  ([ADR-018](docs/adr/ADR-018-chunk-text-storage.md)).
- **Up to date by itself.** A folder watcher and a check at start-up queue the files that
  changed. A background worker reads them for keyword search first and adds their vectors after,
  so a new file is findable by its words at once. A save appends only the changed vectors to a
  small file beside the index ([ADR-023](docs/adr/ADR-023-incremental-indexing.md)).
- **Local only.** The service, the page and the window all run on your computer
  ([ADR-019](docs/adr/ADR-019-local-service-security.md),
  [ADR-015](docs/adr/ADR-015-desktop-window.md)).

## Install
- **Windows, no tools needed**: download the zip from the
  [latest release](https://github.com/Reefk/DeepSearch/releases/latest), extract it,
  double-click `DeepSearch Installer.exe` and choose Install. The search model downloads on the first start, with progress.
  It runs with Smart App Control on: every program in it is signed by the Python Software
  Foundation or Microsoft ([ADR-025](docs/adr/ADR-025-portable-build.md)).
- **Developers:** `uv tool install git+https://github.com/Reefk/DeepSearch`, then `deepsearch app`.

The [install guide](docs/INSTALL.md) has the details: the first start, where things are kept,
updating and uninstalling.

## Quick start
From the source. Requires [uv](https://docs.astral.sh/uv/) and Python 3.14. Commands run as `uv run python -m ...`,
which also works on Windows with Smart App Control on (it blocks the unsigned launcher `.exe`s).
`uv sync` also installs the dev tools and the optional PyTorch engine; a user's install has only
the default ONNX engine (`pip install .`), and `[torch]` adds PyTorch
([ADR-025](docs/adr/ADR-025-portable-build.md)).

```bash
uv sync
uv run python -m deepsearch models download          # once: the embedding model (~0.6 GB); the app does it itself
uv run python -m deepsearch index "C:\Users\me\Documents"
uv run python -m deepsearch search "the lease for the apartment on Elm Avenue"
uv run python -m deepsearch search "INV-2024-11" --mode lexical   # words and names only, no model
uv run python -m deepsearch stats                    # files, chunks, sizes on disk, model
uv run python -m deepsearch compact                  # give freed space back to the disk
uv run python -m deepsearch serve                    # keep the model loaded: quick searches
uv run python -m deepsearch app                      # desktop app: Ctrl+Shift+Space opens the search window
uv run python -m deepsearch desktop-icon             # Windows: a DeepSearch icon on the Desktop and in Start
uv run python -m deepsearch doctor                   # check the setup: settings, model, index, disk space
uv run python -m deepsearch purge                    # delete the index to start again (asks first)
```

**Search.** `search` combines three searches by default: by meaning (the embedding model), by
words (BM25, so exact codes like `INV-2024-11` are found) and by file name (typos included, so
`budgt` finds `budget_2024.xlsx`, and photos or zips are found by name). It lists files best
first, each with the page or lines of its best passage, a snippet with your words marked, and
which searches found it. `--mode semantic` or `--mode lexical` runs one kind alone.

**Service and search page.** While `deepsearch serve` runs on the same index, `search` asks it
instead of loading the model itself (about 2 s for the command instead of 16 s); `--no-service`
searches without it. `serve` also prints the link to the **search page**: file-name matches
appear as you type, the best matches follow with snippets, and a preview shows the passage.
Arrows select, Enter opens, Ctrl+Enter shows the file in its folder, Esc clears.

**Desktop app.** On Windows, `deepsearch app` runs it all as a desktop app: it waits in the tray,
and **Ctrl+Shift+Space** (`desktop.hotkey`) opens the search window from anywhere, in a few
milliseconds. **Esc** or the ✕ closes the window and DeepSearch keeps running in the tray; a click
elsewhere minimizes it to its taskbar button (Settings can make it a tray-only app instead). Two more
buttons at the top right minimize the window and switch it to full screen and back (also **F11**). The taskbar shows DeepSearch's own logo. `deepsearch desktop-icon` puts an icon on
the Desktop and in the Start menu that starts it with no console window; clicking it while the
app runs opens the window, and a notification says when it has started. Settings has a **Start with
Windows** switch (off by default)
([ADR-022](docs/adr/ADR-022-desktop-app-start.md)).

**Looking after it.** `deepsearch doctor` checks the settings, the model, the database's health,
that the index's parts agree, and free disk space, and says how to fix what it finds.
`deepsearch purge` deletes the index (and with `--models` DeepSearch's models) to start from zero;
your files and `config.yaml` stay. The app and the service keep a `crash.log` that records where
something broke, never what you searched or a file's name
([ADR-021](docs/adr/ADR-021-crash-log-and-purge.md)).

**Settings.** The gear at the bottom right of the window (or the page) chooses the folders to
search and the folders inside them to skip, updates or stops the index, and deletes it. Indexing
runs in the background while you keep searching. On a first run the settings open by themselves,
so `deepsearch app` is all it takes to start: no `deepsearch index` needed.

**Disk use.** Settings shows what each part of the index and each downloaded model takes. **Clean up
the index** gives unused space back to the disk, and **Remove old models** deletes models that
DeepSearch downloaded and no longer uses, after showing the list. Other programs' models are never
touched.

**Indexing.**
- The app watches your folders: a file you save, add, rename or delete is searchable again in a
  few seconds, and a check at start-up finds what changed while it was closed. A renamed or moved
  file keeps its stored text and vectors. Files on an unplugged drive stay in the results, marked
  "Drive not connected".
- Indexing runs in its own background process at low priority, so search keeps working; your
  Documents and Desktop are indexed first.
- `index` again picks up only new, changed and deleted files. Files OneDrive made online-only
  stay searchable, and nothing is downloaded.
- The index and your `config.yaml` live in a per-user folder (`%LOCALAPPDATA%\DeepSearch` on
  Windows, `~/.local/share/deepsearch` elsewhere), so every command finds the same index wherever
  it runs ([ADR-020](docs/adr/ADR-020-index-location.md)). A `config.yaml` in the current folder
  comes first, and `storage:` in it moves the index (see `config.yaml.example`). An index from
  before v0.4.0 (in `data/`) is moved with `deepsearch move-index`.
- Files that usually hold secrets (keys, certificates, password databases, `.env` and credential
  files) are never indexed; the list is `index.sensitive`.
- Copies of the same file are embedded once and listed together in the results. Build output of
  code projects is skipped.
- A long file gets vectors for its first 200 chunks; the rest is kept for keyword search. Chunk
  text is stored compressed.

## Measured results
How these are measured, and their limits: [docs/evaluation.md](docs/evaluation.md). How fast the app
is, with targets: [docs/performance.md](docs/performance.md).

### v0.2.0: the embedding model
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
with an index of 57 MB for 640 MB of files. Details: [ROADMAP.md](ROADMAP.md) Phase 2 and
[docs/adr/](docs/adr/).

### v0.3.0: hybrid search
The private set grew to 100 questions (exact words, codes, file names, paraphrases, questions
with no answer), and ten ways of searching were compared on one index
([ADR-006](docs/adr/ADR-006-search-mode.md)). nDCG@10:

| Private set (93 scored) | All | Paraphrase | Codes | File names | Cross-lingual | Query p95 |
|---|---|---|---|---|---|---|
| Meaning only (v0.2.0) | 0.733 | **0.902** | 0.643 | 0.274 | **0.993** | 26 ms |
| Words only (BM25) | 0.684 | 0.739 | **0.977** | 0.215 | 0.332 | 5 ms |
| Hybrid, reciprocal rank fusion | 0.850 | 0.853 | 0.859 | **0.835** | 0.582 | 61 ms |
| **Hybrid, min-max fusion (default)** | **0.857** | 0.886 | 0.763 | 0.781 | 0.963 | 59 ms |

Storing chunk text compressed shrank the owner's index from 22.8 to 14.9 MB with no change in
snippet speed ([ADR-018](docs/adr/ADR-018-chunk-text-storage.md)).

### Phase 4 (v0.4.0)
- Warm search through the local service, end to end over localhost: **p50 60.5 ms, p95 94.6 ms**
  (target p50 ≤ 100 ms).
- From Ctrl+Shift+Space to a visible, focused window: **2.6-10.8 ms** (target < 300 ms).
- A fusion fix raised the private set's nDCG@10 from 0.857 to 0.874 ([CHANGELOG.md](CHANGELOG.md)).

### v0.5.0: Hebrew and cross-language search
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
  light rules are the default ([ADR-007](docs/adr/ADR-007-hebrew-keyword-analysis.md)).
- **Backwards Hebrew in PDFs**: 273 of 2,033 Hebrew pages in the owner's PDFs were stored
  backwards; repairing them raised the test files' score from 0.862 to 0.890.
- **Kol-Zchut**, a public Hebrew benchmark (24,486 paragraphs): NDCG@20 **0.340**, or **0.345**
  counting repeated paragraphs once, as the
  [published results](https://github.com/odedia/hebrew-embedding-benchmark) do. Those are 0.333
  for nomic-embed-text-v2-moe, 0.371 for Qwen3-Embedding-8B and 0.465 for Nemotron-3-Embed-8B;
  the last two are far larger models.
- **Model and vector size re-checked on Hebrew:** bge-m3 ties arctic on Kol-Zchut and is within
  noise on the owner's files (0.753 vs 0.730) at twice the indexing time and index size, so arctic
  stays ([ADR-005](docs/adr/ADR-005-embedding-model.md)). Questions across languages are arctic's
  weak spot (bge-m3 +0.14 on both sets that have them): re-checked in v0.7.0. Vectors of 1,024 numbers
  gain +0.004 on Kol-Zchut for twice the size, 256 lose 2-3 points on the owner's files: 512 stays.
- **CI** checks the Hebrew test questions on every push, like the English ones.

### v0.6.0: an index that keeps itself up to date
The owner's files (519 files, 360 MB), arctic int8, on a 16-thread laptop
([ADR-023](docs/adr/ADR-023-incremental-indexing.md)):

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

### v0.7.0: trust and query routing
Four question sets: the test files and the owner's files, each in English and Hebrew; nDCG@10,
with the paired bootstrap's 95% range ([ADR-024](docs/adr/ADR-024-no-answer-rule.md),
[ADR-006](docs/adr/ADR-006-search-mode.md)).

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
  (Phase 8) tries first ([ADR-005](docs/adr/ADR-005-embedding-model.md)).

### v0.8.0: the reranker, measured first
The same four question sets, nDCG@10 with the paired bootstrap's 95% range
([ADR-009](docs/adr/ADR-009-reranker.md), [ADR-006](docs/adr/ADR-006-search-mode.md)).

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

### v0.9.0: a first usability pilot against Windows Search
Twenty "find the file that…" tasks on a made-up demo folder of 128 English and Hebrew files,
each task done in one tool only, two minutes a task (`scripts/usability_kit.py`,
[guide](docs/usability-test.md)). **A pilot with one tester, the developer**, so it leans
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
([ADR-026](docs/adr/ADR-026-fast-indexing-model.md)). Overlapping extraction with embedding was
measured and not built: embedding is 98.9% of indexing time.

### v0.10.0: photos by what they show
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
([workflow](.github/workflows/crossmodal.yml)).

Documents didn't lose ground: photos join the list only when they match well, and documents
that clearly match keep the first three places. Before that rule, a photo came first on every
document question once 3,658 photos were indexed. Document questions stay at 0.980 English and
0.872 Hebrew; on the developer's private files, 0.892 (−0.003). A new install's photo search is
also tested every night from the portable zip, which has no PyTorch.

### v0.11.0: types and dates in a search
32 questions such as "invoices from November 2024" and "סיכום פגישה מהשבוע שעבר" (a meeting summary
from last week), on the test files with fixed dates (nDCG@10):

| Filters off | Filters on |
|---|---|
| 0.635 | **0.950** (+0.315, 95% range +0.147 to +0.484) |

This is optimistic: the questions and the rules have the same author, and two bugs were found and
fixed on these questions. A harder check is 2,949 real Hebrew questions (Kol-Zchut), which should
get no filter: 17 did at first, 2 after a fix. Searches without a type or a date score the same as
in v0.10.0 ([ADR-027](docs/adr/ADR-027-filters-in-the-query.md)).

### Evaluate it yourself
```bash
uv run python -m deepsearch eval --queries eval/queries/fixture-en.jsonl --corpus tests/fixtures/corpus/en
uv run python -m deepsearch eval --queries eval/queries/fixture-he.jsonl --corpus tests/fixtures/corpus
uv run python -m deepsearch eval --queries eval/queries/images-en.jsonl --corpus tests/fixtures/images/photos
uv run python scripts/crossmodal.py                 # Crossmodal-3600: downloads 333 MB, 1-2 hours
uv run python -m deepsearch eval compare old.json new.json      # the change in every metric
```

## Roadmap and final goal

| # | Phase | What it adds | Status |
|---|---|---|---|
| 0 | Infrastructure | repo, CI on Ubuntu + Windows, English test corpus | ✅ [v0.0.1](https://github.com/Reefk/DeepSearch/releases/tag/v0.0.1) |
| 1 | Semantic core | `index` + `search` by meaning | ✅ [v0.1.0](https://github.com/Reefk/DeepSearch/releases/tag/v0.1.0) |
| 2 | Evaluation harness | `eval` + quality gate in CI | ✅ [v0.2.0](https://github.com/Reefk/DeepSearch/releases/tag/v0.2.0) |
| 3 | Hybrid search | BM25 + file names + fusion | ✅ [v0.3.0](https://github.com/Reefk/DeepSearch/releases/tag/v0.3.0) |
| 4 | Desktop app | local service, search page, Ctrl+Shift+Space window, Playwright | ✅ [v0.4.0](https://github.com/Reefk/DeepSearch/releases/tag/v0.4.0) |
| 5 | Hebrew + cross-lingual | Hebrew normalization, Hebrew/mixed corpus, RTL, cross-lingual eval | ✅ [v0.5.0](https://github.com/Reefk/DeepSearch/releases/tag/v0.5.0) |
| 6 | Incremental indexing + reliability | a watcher keeps the index up to date by itself; crash-safe | ✅ [v0.6.0](https://github.com/Reefk/DeepSearch/releases/tag/v0.6.0) |
| 7 | Trust & query routing | "No results found" when nothing matches; codes lean on keyword search | ✅ [v0.7.0](https://github.com/Reefk/DeepSearch/releases/tag/v0.7.0) |
| 8 | Reranker (measure first) | measured and left off (too slow for its gain); cross-language searches weigh keywords less | ✅ [v0.8.0](https://github.com/Reefk/DeepSearch/releases/tag/v0.8.0) |
| 9 | Distribution, speed profile + usability | a portable Windows zip; a faster model measured, not offered; a usability pilot against Windows Search | ✅ [v0.9.0](https://github.com/Reefk/DeepSearch/releases/tag/v0.9.0) |
| 10 | Image search + unified results | photos found by what they show, in English and Hebrew, in the same result list | ✅ [v0.10.0](https://github.com/Reefk/DeepSearch/releases/tag/v0.10.0) |
| 11 | Query understanding | types and dates in a search become filters, in English and Hebrew; nothing is hidden silently | ✅ [v0.11.0](https://github.com/Reefk/DeepSearch/releases/tag/v0.11.0) |
| 12 | OCR (optional) | text from scanned PDFs and from photos and screenshots | ✅ [v0.12.0](https://github.com/Reefk/DeepSearch/releases/tag/v0.12.0), [v0.12.2](https://github.com/Reefk/DeepSearch/releases/tag/v0.12.2), [v0.12.3](https://github.com/Reefk/DeepSearch/releases/tag/v0.12.3) |
| 13 | Disk use | see what takes up space, clean up, remove old models | ✅ [v0.13.0](https://github.com/Reefk/DeepSearch/releases/tag/v0.13.0) |
| 14 | Polish & release | install, uninstall and update from the zip; demo, performance, v1.0 | ✅ [v1.0.0](https://github.com/Reefk/DeepSearch/releases/tag/v1.0.0) |

**Where it is going.** The final product is [one search box for all your files](#one-search-box-for-all-your-files-documents-pictures-and-code):
a question in Hebrew or English finds documents in either language, photos by what they show, and
code and everything else by name, all in one result list. Each step is measured before it becomes
the default.

## Privacy and security
- **Local only.** No cloud and no paid APIs. The models are downloaded once (the photo model
  and the translator only if you have photos, the text reader only if you have photos or scanned PDFs); after that, `index` and `search` never use the
  network.
- **The one exception is yours to turn on:** AI assistants such as Claude can search the folders you share, and
  the text they find is sent to them ([guide](docs/ai-assistants.md)). It is off by default, read-only, and the app
  checks the folders on every request.
- **The service listens on 127.0.0.1 only**, never on the network. A new secret token is made at
  every start and every request needs it. `Host` and `Origin` checks stop other websites and DNS
  rebinding ([ADR-019](docs/adr/ADR-019-local-service-security.md)).
- **Files are opened only inside the indexed folders.** Requests name files by id, never by path.
  Previews come from the stored text; only a PDF is read again, to draw its page. A preview never
  downloads an online-only OneDrive file.
- **No file contents or query text in logs.** Request lines aren't logged, since a URL can hold a
  query.
- **Secret files are never indexed** (keys, certificates, password databases, `.env` files).

## Stack
Python 3.14 · uv · SQLite (WAL, FTS5) · exact vector search (HNSW optional) · ONNX Runtime ·
SigLIP 2 (photos) + opus-mt (Hebrew → English for photo searches) ·
PaddleOCR models (scanned pages, text in photos) · Pillow ·
FastAPI + uvicorn · Jinja2 + HTMX (no JavaScript build) · pywebview (desktop window) ·
watchdog (folder watcher) · pytest ·
Playwright (UI tests) · GitHub Actions (Ubuntu + Windows)

## Development
Requires [uv](https://docs.astral.sh/uv/). Tools run through `python -m`, which also works on
Windows with Smart App Control on.

```bash
uv sync
uv run python -m deepsearch --version
uv run ruff check . && uv run ruff format --check . && uv run python -m pyright
uv run python -m pytest -m "unit or integration or e2e or model"  # `slow` ones get the 544 MB shipped model
uv run python -m pytest -m e2e_ui                    # the search page in a real browser (Playwright)
```

Docs: [docs/architecture.md](docs/architecture.md) (how it works) ·
[docs/evaluation.md](docs/evaluation.md) (how search quality is measured) ·
[docs/performance.md](docs/performance.md) (speed: targets and results) ·
[ROADMAP.md](ROADMAP.md) (plan and status) · [docs/adr/](docs/adr/) (decisions) ·
[docs/design/model-choices.md](docs/design/model-choices.md) (models and architecture) ·
[CHANGELOG.md](CHANGELOG.md)

Key decisions: [ADR-001](docs/adr/ADR-001-english-first.md) English first ·
[ADR-003](docs/adr/ADR-003-vector-index.md) vector index ·
[ADR-004](docs/adr/ADR-004-chunking.md) chunking ·
[ADR-005](docs/adr/ADR-005-embedding-model.md) embedding model ·
[ADR-006](docs/adr/ADR-006-search-mode.md) hybrid search ·
[ADR-007](docs/adr/ADR-007-hebrew-keyword-analysis.md) Hebrew keyword search ·
[ADR-008](docs/adr/ADR-008-image-model.md) photo search ·
[ADR-015](docs/adr/ADR-015-desktop-window.md) desktop window ·
[ADR-019](docs/adr/ADR-019-local-service-security.md) local service security

## Credits
Inspired by [Mesa](https://github.com/biantsh/mesa) (MIT) — ideas such as hybrid search and per-category
score normalization. No Mesa code is used; DeepSearch is written from scratch.

Some plans also borrow ideas from [Kensaku](https://github.com/yjid/kensaku) (MIT), e.g. measuring
exact search against HNSW at desktop scale, never indexing files that hold secrets, a fast
file-name tier, and look-alike matching for OCR errors. No Kensaku code is used.

Screenshots use the synthetic test corpus in `tests/fixtures/corpus/` plus made-up photos and a
made-up code project (all invented content). The test photos are public domain (CC0 and public
domain, from Wikimedia Commons; each one's source is in `tests/fixtures/images/sources.json`).
Photo search uses Google's SigLIP 2 (Apache 2.0) and the opus-mt-tc-big-he-en translator by
Helsinki-NLP (CC BY 4.0); Crossmodal-3600 is by Thapliyal et al., EMNLP 2022 (CC BY 4.0). Full
list: [THIRD_PARTY.md](THIRD_PARTY.md).

## License
[MIT](LICENSE). Third-party dependencies and their licenses are listed in [THIRD_PARTY.md](THIRD_PARTY.md).
