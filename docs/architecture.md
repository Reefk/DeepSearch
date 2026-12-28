# Architecture

How Unbury works, from a file on the disk to a result on the screen. It is written for someone
who opens the code for the first time. The *why* behind each choice is in the
[decision records](adr/); how search quality is measured is in [evaluation.md](evaluation.md), and
speed in [performance.md](performance.md).

**Contents:** [Overview](#overview) · [Processes](#processes) · [Indexing](#indexing) ·
[What is stored](#what-is-stored) · [Search](#search) · [The app](#the-app) ·
[Security and privacy](#security-and-privacy) · [Models](#models) ·
[When something goes wrong](#when-something-goes-wrong) · [Where things are](#where-things-are)

## Overview

Unbury does two jobs that run side by side:

- **Indexing** reads the files and writes what search needs: words, vectors and names.
- **Search** reads only that index. It never reads the files themselves; only the preview does, to
  draw the page of a PDF.

```mermaid
flowchart LR
    files[("Your files")] --> worker["Indexing worker<br>(own process)"]
    worker --> db[("SQLite<br>files, text, words, names")]
    worker --> vec[("Vector files<br>text and photos")]
    db --> search["Search"]
    vec --> search
    search --> service["Local service<br>127.0.0.1"]
    service --> window["Desktop window"]
    service --> cli["Command line"]
```

Three ideas shape the rest:

1. **SQLite is the source of truth.** The vector files can be behind it, or be lost, and are repaired
   from it.
2. **One text, one treatment.** The index and the query go through the same word rules, so a word is
   found however it was typed.
3. **Every part sits behind a small interface** (`Embedder`, `VectorIndex`, `Fusion`, `Reranker`,
   `Normalizer`). Most can be swapped in `config.yaml`, which is what makes it possible to measure one
   choice against another.

## Processes

| Process | What it does | Why it is separate |
|---|---|---|
| **App** (`desktop/app.py`) | The window, the icon by the clock, the global shortcut, and the local service in a thread | Keeps the search model in memory, so a search doesn't wait for it to load |
| **Indexing worker** (`ingest/worker.py`) | Reads and embeds files, at background priority | A crash in a file reader can't take search down, and its memory is freed when it ends |
| **Command line** (`cli/`) | `index`, `search`, `eval`, `doctor`… | `search` asks the running app when there is one, else it searches by itself |
| **For AI assistants** (`mcp/`) | `deepsearch mcp`, started by Claude: passes its searches to the app ([ADR-031](adr/ADR-031-search-from-ai-assistants.md)) | An assistant starts its own programs; this one loads no model |

Only one indexing run writes an index at a time: `store/run_lock.py` holds an operating-system lock,
which is freed even after a crash.

## Indexing

A run (`ingest/pipeline.py`) starts when a watched file changes, when the app starts, once a day, or by
`deepsearch index`. Its steps are ordered so that files become findable as early as possible.

```mermaid
flowchart LR
    scan["1 · Scan<br>queue what<br>changed"] --> words["2-4 · Keyword pass<br>read, cut, store<br>the words"]
    words --> embed["5 · Embedding pass<br>a vector for each<br>piece of text"]
    embed --> photos["6 · Photo pass<br>a vector for<br>each photo"]
    photos --> pictures["7 · Text in pictures<br>scanned pages,<br>then photos"]
    words -.-> f1(["found by words<br>and name"])
    embed -.-> f2(["found by<br>meaning"])
    photos -.-> f3(["found by what<br>they show"])
    pictures -.-> f4(["found by the<br>text in them"])
```

1. **Scan** (`ingest/scanner.py`). A file whose size and date did not change is left alone. Files that
   usually hold keys or passwords, hidden files, system folders and build folders of code projects
   are skipped. Recently changed files go first, then Documents and Desktop, then the rest.
2. **Read** (`ingest/extract/`). One reader for each kind of file: text, Word, PDF, Excel and CSV,
   PowerPoint, images. Other files, code included, are kept by name only.
3. **Cut** (`text/chunker.py`). Text is cut into *chunks* of up to 400 tokens that overlap by 50, at
   paragraph and sentence ends where possible ([ADR-004](adr/ADR-004-chunking.md)). Each chunk remembers
   its page, paragraph or lines, so a result can say where it was found.
4. **Words** (`text/normalize.py`, `text/hebrew.py`). Lower case, no accents or niqqud, final Hebrew
   letters as normal ones, and Hebrew words also without their prefixes
   ([ADR-007](adr/ADR-007-hebrew-keyword-analysis.md)). PDFs that store Hebrew backwards are repaired
   first.
5. **Embed** (`models/onnx.py`). Each chunk becomes a vector. For documents this is almost all of the
   time: 98.9% when it was measured for v0.9.0. The first chunk of a file carries its cleaned name and
   folder.
6. **Photos** (`ingest/photos.py`). A second model gives each photo a vector of what it shows.
7. **Text in pictures** (`ingest/scans.py`, `ingest/photo_text.py`). Last, because a scanned page takes
   seconds ([ADR-012](adr/ADR-012-ocr-engine.md)).

Work is not repeated:

- Copies of a file share one set of chunks and vectors ([ADR-016](adr/ADR-016-shared-duplicates.md)).
- In an edited file, chunks whose text did not change keep their vectors
  ([ADR-017](adr/ADR-017-reuse-vectors-of-edited-files.md)).
- A save adds the changed vectors to a small file beside the index instead of rewriting it
  ([ADR-003](adr/ADR-003-vector-index.md)).

## What is stored

By default everything is in one folder of the user (`%LOCALAPPDATA%\Unbury` on Windows).

| Where | What |
|---|---|
| `deepsearch.db`: `files` | Path, type, size, date and state (`pending`, `indexed`, `empty`, `failed`…) |
| … `contents`, `chunks` | One row for each different content, and its pieces of text, compressed ([ADR-018](adr/ADR-018-chunk-text-storage.md)) |
| … `chunks_fts` | The keyword index (SQLite FTS5). It holds words, never a second copy of the text |
| … `names_words`, `names_tri` | File names by word, and by 3-letter pieces for typos |
| … `jobs` | Files waiting to be indexed |
| … `thumbnails`, `scans`, `scanned_pages` | Small photo pictures, and the text read from pictures |
| Text vector file, and its `.delta` | One vector of 512 numbers for each chunk, the only copy |
| `image-vectors.index` | One vector for each photo |
| `config.yaml` | The settings |

A file is marked `indexed` only after the file that holds its vectors is safely on the disk. That rule
is what makes a crash harmless: whatever was not marked is done again.

The vector index compares the query with **every** vector (`store/exact.py`). It always finds the true
closest ones and needs only numpy. Its time grows with the number of chunks, so an approximate index
(HNSW, `store/hnsw.py`) can be switched on for very large collections.

## Search

```mermaid
flowchart LR
    q["Query"] --> parse["Filters:<br>type, date"]
    parse --> meaning["Meaning"]
    parse --> words["Words (BM25)"]
    parse --> names["Names"]
    parse --> ptext["Photos: text<br>in them"]
    parse --> pics["Photos: what<br>they show"]
    meaning --> fuse["Fusion"]
    words --> fuse
    names --> fuse
    fuse --> join["Photos<br>join"]
    ptext --> join
    pics --> join
    join --> trust["Is any match<br>good enough?"]
    trust --> results["Results, or<br>No results found"]
```

1. **Filters** (`search/query_parser.py`). "PDFs from last week about taxes" becomes a type, dates and the
   word "taxes". These are plain rules, no language model
   ([ADR-010](adr/ADR-010-query-understanding-rules.md)). A filter never hides a file silently: good
   matches outside it are shown apart ([ADR-027](adr/ADR-027-filters-in-the-query.md)).
2. **Three searches over the documents**, each keeping its 50 best files. In the first two, a file scores as
   its best chunk.
   - *Meaning* finds paraphrases, also across Hebrew and English.
   - *Words* (BM25) finds exact words and codes.
   - *Names* finds files by name, typos included.
3. **Fusion** (`search/fusion.py`). The scores have different scales, so each list is first scaled to 0–1
   and then added with a weight ([ADR-006](adr/ADR-006-search-mode.md)). `search/routing.py` picks the
   weights for each query:

   | Query | Words | Meaning |
   |---|---|---|
   | Usual | 0.3 | 0.7 |
   | Has a code (`INV-2024-11`, `--dry-run`) | 0.7 | 0.3 |
   | Best match by meaning is in the other language | 0.15 | 0.85 |

   Name matches are added on top with a weight of 0.3.
4. **Photos join** by their rank, because the scores of two different models can't be compared
   ([ADR-008](adr/ADR-008-image-model.md)). Only photos that are close enough join, and when documents
   clearly match, the first three stay first. A Hebrew query is translated to English for what photos
   show, and only for that.
5. **"No results found"** (`search/trust.py`) is shown when a word of the query is in none of the files
   *and* the best match by meaning is weak ([ADR-024](adr/ADR-024-no-answer-rule.md)). The closest
   matches stay one click away.
6. **Snippet** (`text/snippets.py`). The part of the chunk that matched, with the words marked by the same
   rules that found them.

A reranker, a slower model that reads the best results again, is built and measured but off: on a laptop
it takes too long for what it adds ([ADR-009](adr/ADR-009-reranker.md)).

## The app

- **Service** (`api/`). FastAPI on `127.0.0.1`. `api/service.py` keeps the model and the index open between
  searches, and `api/watcher.py` follows changes in the folders.
- **Page** (`ui/`). HTML made by the service (Jinja2) with HTMX and one small script. There is no build step,
  and nothing on the page is loaded from the internet.
- **Window** (`desktop/`). pywebview shows that page in a window of its own
  ([ADR-015](adr/ADR-015-desktop-window.md)). It is made once and then only shown and hidden, which is why
  the shortcut opens it quickly.
- **Installer** (`desktop/setup.py`). The download is a zip with a signed Python and the program. It copies
  itself into place, updates an older version and uninstalls itself
  ([ADR-025](adr/ADR-025-portable-build.md), [ADR-030](adr/ADR-030-install-from-the-zip.md),
  [ADR-032](adr/ADR-032-unbury-takes-over-from-deepsearch.md)).

## Security and privacy

- Your files and searches never leave the computer. The internet is used to download the models.
- One exception, off by default: an [AI assistant](ai-assistants.md) gets the text it finds in the folders the user
  shared. `api/assistant.py` checks the switch and the folders on every request, before ranking and again on
  each path.
- Listening on `127.0.0.1` is not enough, since any website can send requests to it. The service also checks
  the `Host` and `Origin` headers and a secret token that is new at every start
  ([ADR-019](adr/ADR-019-local-service-security.md)).
- The page asks for a file by its number in the index, and its path is checked against the indexed folders
  before it is opened.
- Logs don't hold the text of files or searches.
- The index is **not encrypted**. It holds the text of the indexed files, so it is as private as the
  Windows account it is in.

## Models

All run on the CPU with ONNX Runtime. Exact versions are pinned; licenses are in
[THIRD_PARTY.md](../THIRD_PARTY.md).

| Job | Model | Loaded |
|---|---|---|
| Text to vectors | snowflake-arctic-embed-l-v2.0, int8, 512 numbers ([ADR-005](adr/ADR-005-embedding-model.md)) | While the app runs, and for indexing |
| Photos and queries to vectors | SigLIP 2 large ([ADR-008](adr/ADR-008-image-model.md)) | The text half for searches, freed after 10 minutes without one; the photo half only for indexing |
| Hebrew to English, for photo search | OPUS-MT | At the first Hebrew photo search |
| Text in pictures | paddleocr-hebrew's models, run by our own code ([ADR-012](adr/ADR-012-ocr-engine.md)) | Only for indexing |

## When something goes wrong

| What happens | What Unbury does |
|---|---|
| A file can't be read | It is marked `failed` and the run goes on. It is tried again when it changes |
| A file is locked by another program | It is tried again later |
| The app or the PC stops during indexing | The next run does what was not marked done. Tests end the process at risky moments to check this |
| The same file ends the worker twice | It is skipped until it changes (`store/reading.py`) |
| A drive is unplugged | Its files stay in the index, shown as "Drive not connected" |
| The vector file is lost or damaged | It is made again from the text in SQLite, without reading the files |
| The model is changed | Everything is embedded again from the stored text. Search by words and names works meanwhile |

## Where things are

| Folder in `src/deepsearch/` | Holds |
|---|---|
| `core/` | Settings, paths, crash log, process priority |
| `ingest/` | Scanning, reading files, the indexing run and its worker |
| `text/` | Chunking, word rules for English and Hebrew, snippets |
| `models/` | Every model behind its interface, and the list of known models |
| `store/` | SQLite, the keyword and name indexes, the vector files |
| `search/` | The searches, fusion, filters and trust |
| `api/`, `ui/`, `desktop/`, `cli/` | The service, the page, the window and the command line |
| `mcp/` | Search from AI assistants: the protocol and the three tools |
| `eval/` | Measuring search quality ([evaluation.md](evaluation.md)) |
