# Unbury

*Formerly DeepSearch: the same app with a new name and icon.*

[![CI](https://github.com/Reefk/Unbury/actions/workflows/ci.yml/badge.svg)](https://github.com/Reefk/Unbury/actions/workflows/ci.yml)

<a href="https://apps.microsoft.com/detail/9nnrh6lq55c1?cid=github-readme"><img src="https://get.microsoft.com/images/en-us%20dark.svg" width="200" alt="Get Unbury from the Microsoft Store"></a>

Free for Windows 10 and 11. Or [download the zip](https://github.com/Reefk/Unbury/releases/latest).

## One search box for all your files: documents, pictures and code

> **Main goal:** find any file on your computer by describing it in your own words, the way you
> remember it, not by its exact name or the folder it is in. Documents, pictures and code, in
> Hebrew or English, in one private search that runs on your own PC.

![A 21-second demo of three searches. "How much does the apartment cost each month" finds the lease and shows the rent. "A dog running in a field" finds photos of dogs. A question in Hebrew about what to do before moving finds an English moving checklist.](docs/images/demo.webp)

People don't remember what a file is called; they remember what it is about. Unbury
understands the meaning of a question and matches it with what each file holds:

- 📄 **Documents**, found by what they say.
- 🖼️ **Pictures**, found by what they show.
- 💻 **Code**, found by its name and its project.
- 🌍 **Across languages**: a question in Hebrew finds a file in English, and the other way round.

Everything comes back in **one ranked list**, with a preview that shows *why* each file matched.
It all runs locally: no cloud, no account, and your files never leave the computer, unless you choose to let an
[AI assistant](docs/ai-assistants.md) search some of them.

| 🖼️ Photos, by what they show | 💻 Code, by name and project |
|---|---|
| ![The query "food on a plate" in the Images tab: square photos fill the window, a salad, a plate of falafel and slices of bread first, each with a small sign that says it was found by what it shows.](docs/images/search-photos.png) | ![The query "budget" with the Code filter on: a Python script, a JavaScript file, a TOML file and a SQL file of a budget-tracker project.](docs/images/search-code.png) |
| **📄 Documents, by what they say** | **🌍 Works in Hebrew and English: one search finds files in both** |
| ![The query "how much does the apartment cost each month" in the Documents tab: an apartment lease summary in Word comes first, and the preview shows its monthly rent.](docs/images/search-documents.png) | ![The Hebrew query for an apartment rental contract finds the Hebrew contract PDF first, with the search words marked on its page in the preview, then an English lease summary by meaning.](docs/images/search-hebrew.png) |

*All pictures here are from a demo index of made-up files and public photos.*

## Install
- **The easy way, on Windows 10 or 11**: get it free from the
  [Microsoft Store](https://apps.microsoft.com/detail/9nnrh6lq55c1?cid=github-readme). Updates come through the Store.
- **Without the Store**: download the zip from the
  [latest release](https://github.com/Reefk/Unbury/releases/latest), extract it,
  double-click `Unbury Installer.exe` and choose Install. The search model downloads on the first start, with progress.
  It runs with Smart App Control on: every program in it is signed by the Python Software
  Foundation or Microsoft ([ADR-025](docs/adr/ADR-025-portable-build.md)).
- **Developers:** `uv tool install git+https://github.com/Reefk/Unbury`, then `deepsearch app`.

The [install guide](docs/INSTALL.md) has the details: the first start, where things are kept,
updating and uninstalling.

## Where it is today
Unbury is built in phases, and each one is measured before it becomes the default
([ROADMAP.md](ROADMAP.md)).

| Kind of file | Works today | Coming |
|---|---|---|
| 📄 Documents (TXT, MD, DOCX, PDF, PPTX) | ✅ by meaning, by words and by name, in Hebrew and English, scanned PDFs included; types and dates in the search are filters ("PDFs from last week") | — |
| 📊 Tables (XLSX, CSV) | ✅ by meaning, by words and by name: the first 200 rows of each sheet | — |
| 🖼️ Pictures | ✅ by what they show, by the text in them (screenshots, photos of a page), in English or Hebrew, and by name and folder; an Images filter with thumbnails | — |
| 💻 Code | ✅ by name and folder, with a Code filter | — |
| 🗂️ Anything else (old .doc and .xls files, zips, videos…) | ✅ by name and folder | — |

> ✅ **[v1.2.1](CHANGELOG.md) is out**, with cleaner settings, a **dark theme**, text sizes and accent colors. **DeepSearch
> is now Unbury:** its installer takes the place of an installed DeepSearch and keeps the index. New lately: **[Claude can search your files](#use-it-with-claude-mcp)**, only in the
> folders you share; a **cleaner search page** with a grid of large cards, a full grid of photos and the
> real page of a PDF in the preview; **sorting**, and search in one **folder or date range**; and Unbury
> **installs, updates and uninstalls** like any other program. See [what works today](#feature-status).

**Contents:** [Install](#install) · [With Claude](#use-it-with-claude-mcp) · [Why](#why-unbury) ·
[What it does](#what-it-does-today) · [Architecture](#architecture) · [How it works](#how-it-works) · [Quick start](#quick-start) · [Measured](#measured-results) ·
[Roadmap](#roadmap-and-final-goal) · [Privacy](#privacy-and-security) ·
[Development](#development) · [Credits](#credits)

## Use it with Claude (MCP)
Claude can search your files with Unbury and answer from them: *"when does my lease end?"* Unbury is an
**MCP server**, the open way to give an AI assistant tools. It works with **Claude Desktop** (one button in Settings)
and **Claude Code** (one command). The [guide](docs/ai-assistants.md) shows how. New in v1.1.0.

**Is it better than Claude alone?** The same Claude looked for the same 25 files in a real folder of 26,702 files,
once with only its own tools and once with Unbury too:

| 25 searches, 60 seconds at most for each | Claude alone | Claude with Unbury | |
|---|---|---|---|
| ⏱️ Time | 830 s | **310 s** | **63% less** |
| 🪙 Tokens | 2.70 million | **1.30 million** | **52% less** |
| 🎯 Files found | 15 of 25 | **21 of 25** | +6 |

In a small folder (1,859 files) both found all 25, and Unbury saved 37% of the time and 28% of the tokens. It
doesn't help with what is inside code files, and indexing comes first (30 minutes for the small folder, once). One run
for each question, with Claude Sonnet 5.6: [how it was tested, and its limits](docs/ai-assistants-test.md).

**You choose what Claude sees.** It is off until you turn it on, and Claude gets only the folders you share. The text it
finds there is sent to Claude, in the cloud. It can search and read, but not change anything.

## Why Unbury
Most file search finds a file only if you remember its exact name or the exact words inside it.
But people remember what a file is *about*, not what it is called. Unbury is built for that:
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
| ![Unbury search page: the query "budget" finds a spreadsheet, a Python script, a JavaScript file, a PDF and a Word file by name, then the best matches by meaning and by words, among them a project README. The files are large cards in a grid; on the right, a narrow preview shows the page of the selected PDF with the search word marked.](docs/images/search-light.png) | ![The query "invoice INV-2024-11": three invoice files match by name, the right one is first, and the preview marks the invoice number.](docs/images/search-invoice.png) | ![Dark theme. The query "washer stuck full of water" finds the washing machine error codes file first, though it never says "washer".](docs/images/search-dark.png) |

| A scanned letter, found by the text in the picture | A photo search in Hebrew |
|---|---|
| ![The query "letter about the stolen bicycle" finds a scanned PDF first, with the scanned page in the preview.](docs/images/search-scan.png) | ![The Hebrew query for "a dog running in a field" in the Images tab: the line "Photos searched as: A dog running in the field" and dog photos first.](docs/images/search-photos-he.png) |

The page is white and light grey with one blue, with a matching dark theme that follows the system setting.
Screenshots come from a demo index of made-up files (the test corpus, plus made-up photos and a
small made-up code project and a made-up scanned letter); the photo searches use the public-domain test photos.

## Feature status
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
| Light or dark theme, text size and accent color | ✅ done (v1.2.1) |
| Claude Code and Claude Desktop can search the folders you share, off by default ([guide](docs/ai-assistants.md)) | ✅ done (v1.1.0, [ADR-031](docs/adr/ADR-031-search-from-ai-assistants.md)) |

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
uv run python -m deepsearch desktop-icon             # Windows: a Unbury icon on the Desktop and in Start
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
milliseconds. **Esc** or the ✕ closes the window and Unbury keeps running in the tray; a click
elsewhere minimizes it to its taskbar button (Settings can make it a tray-only app instead). Two more
buttons at the top right minimize the window and switch it to full screen and back (also **F11**). The taskbar shows Unbury's own logo. `deepsearch desktop-icon` puts an icon on
the Desktop and in the Start menu that starts it with no console window; clicking it while the
app runs opens the window, and a notification says when it has started. Settings has a **Start with
Windows** switch (off by default)
([ADR-022](docs/adr/ADR-022-desktop-app-start.md)).

**Looking after it.** `deepsearch doctor` checks the settings, the model, the database's health,
that the index's parts agree, and free disk space, and says how to fix what it finds.
`deepsearch purge` deletes the index (and with `--models` Unbury's models) to start from zero;
your files and `config.yaml` stay. The app and the service keep a `crash.log` that records where
something broke, never what you searched or a file's name
([ADR-021](docs/adr/ADR-021-crash-log-and-purge.md)).

**Settings.** The gear at the bottom right of the window (or the page) chooses the folders to
search and the folders inside them to skip, updates or stops the index, and deletes it. Indexing
runs in the background while you keep searching. On a first run the settings open by themselves,
so `deepsearch app` is all it takes to start: no `deepsearch index` needed. A menu at the side leads to the
other pages: AI assistants, General (with a dark theme, text size and accent color), Storage and About.

**Disk use.** Settings, Storage shows what each part of the index and each downloaded model takes. **Clean up
the index** gives unused space back to the disk, and **Remove old models** deletes models that
Unbury downloaded and no longer uses, after showing the list. Other programs' models are never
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
- The index and your `config.yaml` live in a per-user folder (`%LOCALAPPDATA%\Unbury` on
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
Every step was measured before it became the default. Search quality is nDCG@10: 1 means the best files are always at
the top. Each row has its own questions, so rows can't be compared with each other.

| What was added | Tested on | Before | After |
|---|---|---|---|
| A stronger text model (v0.2.0) | 45 questions on real files | 0.790 | **0.888** |
| Words and names, next to meaning (v0.3.0) | 93 questions on real files | 0.733 | **0.857** |
| Hebrew word rules, repaired PDFs (v0.5.0) | 28 Hebrew questions | 0.834 | **0.890** |
| Codes lean on exact words (v0.7.0) | 66 searches with a code | 0.828 | **0.931** |
| Photos by what they show (v0.10.0) | English photo questions | 0.041 | **0.898** |
| Types and dates as filters (v0.11.0) | 32 questions | 0.635 | **0.950** |

- **Against Windows Search** (a pilot with one tester, the developer): Unbury found 9 of 10 files, Windows 4 of 10.
- **On a public Hebrew benchmark** (Kol-Zchut, 2,949 questions): NDCG@20 0.342.

More: [all results by version](docs/results-by-version.md) · [how it is measured, and the limits](docs/evaluation.md) ·
[speed, with targets](docs/performance.md)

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
| 0 | Infrastructure | repo, CI on Ubuntu + Windows, English test corpus | ✅ [v0.0.1](https://github.com/Reefk/Unbury/releases/tag/v0.0.1) |
| 1 | Semantic core | `index` + `search` by meaning | ✅ [v0.1.0](https://github.com/Reefk/Unbury/releases/tag/v0.1.0) |
| 2 | Evaluation harness | `eval` + quality gate in CI | ✅ [v0.2.0](https://github.com/Reefk/Unbury/releases/tag/v0.2.0) |
| 3 | Hybrid search | BM25 + file names + fusion | ✅ [v0.3.0](https://github.com/Reefk/Unbury/releases/tag/v0.3.0) |
| 4 | Desktop app | local service, search page, Ctrl+Shift+Space window, Playwright | ✅ [v0.4.0](https://github.com/Reefk/Unbury/releases/tag/v0.4.0) |
| 5 | Hebrew + cross-lingual | Hebrew normalization, Hebrew/mixed corpus, RTL, cross-lingual eval | ✅ [v0.5.0](https://github.com/Reefk/Unbury/releases/tag/v0.5.0) |
| 6 | Incremental indexing + reliability | a watcher keeps the index up to date by itself; crash-safe | ✅ [v0.6.0](https://github.com/Reefk/Unbury/releases/tag/v0.6.0) |
| 7 | Trust & query routing | "No results found" when nothing matches; codes lean on keyword search | ✅ [v0.7.0](https://github.com/Reefk/Unbury/releases/tag/v0.7.0) |
| 8 | Reranker (measure first) | measured and left off (too slow for its gain); cross-language searches weigh keywords less | ✅ [v0.8.0](https://github.com/Reefk/Unbury/releases/tag/v0.8.0) |
| 9 | Distribution, speed profile + usability | a portable Windows zip; a faster model measured, not offered; a usability pilot against Windows Search | ✅ [v0.9.0](https://github.com/Reefk/Unbury/releases/tag/v0.9.0) |
| 10 | Image search + unified results | photos found by what they show, in English and Hebrew, in the same result list | ✅ [v0.10.0](https://github.com/Reefk/Unbury/releases/tag/v0.10.0) |
| 11 | Query understanding | types and dates in a search become filters, in English and Hebrew; nothing is hidden silently | ✅ [v0.11.0](https://github.com/Reefk/Unbury/releases/tag/v0.11.0) |
| 12 | OCR (optional) | text from scanned PDFs and from photos and screenshots | ✅ [v0.12.0](https://github.com/Reefk/Unbury/releases/tag/v0.12.0), [v0.12.2](https://github.com/Reefk/Unbury/releases/tag/v0.12.2), [v0.12.3](https://github.com/Reefk/Unbury/releases/tag/v0.12.3) |
| 13 | Disk use | see what takes up space, clean up, remove old models | ✅ [v0.13.0](https://github.com/Reefk/Unbury/releases/tag/v0.13.0) |
| 14 | Polish & release | install, uninstall and update from the zip; demo, performance, v1.0 | ✅ [v1.0.0](https://github.com/Reefk/Unbury/releases/tag/v1.0.0) |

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
score normalization. No Mesa code is used; Unbury is written from scratch.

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
