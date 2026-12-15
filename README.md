# DeepSearch

[![CI](https://github.com/Reefk/DeepSearch/actions/workflows/ci.yml/badge.svg)](https://github.com/Reefk/DeepSearch/actions/workflows/ci.yml)

Local, bilingual (Hebrew + English) file search by **content and meaning**. It runs on your own
computer, with no cloud and no paid APIs.

![DeepSearch search page: the query "budget" shows two files that match by name, then the best matches by meaning and by words, each with its folder and a snippet with the word marked. The preview pane on the right shows the passage of the selected PDF.](docs/images/search-light.png)

*The search page today, on the synthetic test corpus. File-name matches come first, then the
best matches by meaning and by words. The preview shows the passage.*

> 🚧 **Early development.** [v0.4.0](CHANGELOG.md) (Phase 4) searches documents (TXT, Markdown,
> Word, PDF) offline, by meaning, by exact words and by file name, from the desktop window shown
> here (Ctrl+Shift+Space or a Desktop icon), and measures its own quality. Phase 5, Hebrew and
> cross-language search, is in progress: most of it already works on `main` and will be released
> as v0.5.0. See [what works today](#feature-status) and [ROADMAP.md](ROADMAP.md).

**Contents:** [What it does](#what-it-does-today) · [How it works](#how-it-works) ·
[Quick start](#quick-start) · [Measured](#measured-results) · [Roadmap](#roadmap-and-final-goal) ·
[Privacy](#privacy-and-security) · [Development](#development) · [Credits](#credits)

## Why DeepSearch
Most file search finds a file only if you remember its exact name or the exact words inside it.
But people remember what a file is *about*, not what it is called. DeepSearch is built for that:
a local search by meaning, fast, and not only by the exact name.

- **Type what you remember.** "The contract with the landlord" or "notes about the budget
  meeting" finds the file even when those words are not in its name. It understands meaning
  (embeddings), and it still matches exact names and words (hybrid search).
- **Everything stays on your PC.** The index, the model and the search all run locally. No cloud,
  no account, and no file leaves the computer. It works offline.
- **Fast.** Results appear as you type, a warm search takes about 60 ms, and
  **Ctrl+Shift+Space** opens the search window from anywhere.
- **Hebrew and English.** Built for English first ([ADR-001](docs/adr/ADR-001-english-first.md));
  Hebrew and cross-language search are being finished and measured now (Phase 5).

## Goals
- **Hybrid search**: semantic (embeddings) + lexical (BM25), in English, in Hebrew and across the
  two languages.
- **Image search by content** (planned, Phase 10): a text query like "a dog running in a field"
  finds matching photos.
- **Measured**: every improvement is backed by numbers (nDCG@10, Recall@10, MRR) in an ablation
  table.
- **Private by design**: everything runs locally; no paid APIs; your files never leave your
  machine.

## What it does today
- **Searches by meaning.** "washer stuck full of water" finds `washing-machine-error-codes.txt`,
  even though the file never says "washer".
- **Finds exact words and codes.** `INV-2024-11` finds the invoice with that number (BM25
  keyword search).
- **Finds files by name, typos included.** `budgt` finds `budget_2024.xlsx`. Photos, zips and
  other files without text are found by name too.
- **Shows why a file matched:** the page or lines of the best passage, a snippet with your words
  marked, and which searches found it (`meaning`, `words` or both).
- **Searches in Hebrew** (on `main`, in v0.5.0). "בית" also finds "ובבית", with or without niqqud;
  Hebrew that a PDF stored backwards is repaired; and a question in one language can find a file
  in the other.
- **Search page and desktop app.** Names appear as you type and the best matches follow. A
  preview shows the passage. On Windows, **Ctrl+Shift+Space** opens the search window from
  anywhere.
- **Keeps the index small and up to date.** A new `index` run only reads new, changed and deleted
  files. Copies of a file are stored once, and chunk text is compressed.

| Light theme: a code and a file name | Dark theme: search by meaning | File-type filter (PDFs only) |
|---|---|---|
| ![The query "invoice INV-2024-11": three invoice files match by name, the right one is first, and the preview marks the invoice number.](docs/images/search-code.png) | ![Dark theme. The query "washer stuck full of water" finds the washing machine error codes file first.](docs/images/search-dark.png) | ![The query "neural network training" with the PDF filter on: lecture PDFs, with the selected lecture's passage in the preview.](docs/images/search-filter.png) |

The page has a warm cream design, with a matching dark theme that follows the system setting.

### Feature status
| Feature | Status |
|---|---|
| Search by meaning, by words and by file name, combined | ✅ done (v0.3.0) |
| Desktop window, search page, settings, `doctor` and `purge` (app: Windows only) | ✅ done (v0.4.0) |
| Hebrew: keyword search, backwards PDFs, right-to-left display | 🚧 works on `main`, release v0.5.0 |
| Cross-language search (Hebrew ↔ English) | 🚧 works on `main`, release v0.5.0; weakest query type, improved in Phase 7 |
| Keeping the index up to date | 🚧 partial: when you run an update; by itself in Phase 6 |
| "No results found" when nothing matches | ⬜ planned (Phase 7) |
| An installer that needs no Python | ⬜ planned (Phase 9) |
| Photos by what they show; text inside scans | ⬜ planned (Phases 10 and 12); photos are found by name today |

## How it works

```mermaid
flowchart TB
    files[("Your folders<br>TXT · MD · DOCX · PDF")]

    subgraph indexing["1 · Indexing (deepsearch index)"]
        direction LR
        scan["Scan<br>ingest/scanner.py"] --> extract["Extract text<br>ingest/extract/"]
        extract --> chunk["Chunk ~400 tokens<br>text/chunker.py"]
        chunk --> embed["Embed (meaning)<br>models/onnx.py"]
        chunk --> words["Normalize words, en + he<br>text/normalize.py"]
        scan --> names["Clean file names<br>text/names.py"]
    end

    subgraph store["2 · Index (per-user folder)"]
        direction LR
        vec[("Vector index<br>store/exact.py")]
        db[("SQLite: files, chunks (zlib),<br>FTS5 keyword + name indexes")]
    end

    subgraph search["3 · Hybrid search"]
        direction LR
        sem["Meaning<br>search/semantic.py"] --> fuse["Fusion, min-max<br>search/fusion.py"]
        lex["Words, BM25<br>search/lexical.py"] --> fuse
        byname["Names, typo-tolerant<br>search/by_name.py"] --> fuse
    end

    subgraph apps["4 · Ways to search"]
        direction LR
        service["Local service<br>FastAPI on 127.0.0.1 + token<br>api/"] --> page["Search page<br>Jinja2 + HTMX, ui/"]
        page --> window["Desktop window + tray<br>Ctrl+Shift+Space, desktop/"]
        service --> cli["CLI<br>cli/"]
    end

    files --> indexing
    embed --> vec
    words --> db
    names --> db
    vec --> sem
    db --> lex
    db --> byname
    fuse --> service
```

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
- **One index, one copy.** Vectors live only in their own file
  ([ADR-003](docs/adr/ADR-003-vector-index.md)), copies of a file share one set
  ([ADR-016](docs/adr/ADR-016-shared-duplicates.md)), and chunk text is stored compressed
  ([ADR-018](docs/adr/ADR-018-chunk-text-storage.md)).
- **Local only.** The service, the page and the window all run on your computer
  ([ADR-019](docs/adr/ADR-019-local-service-security.md),
  [ADR-015](docs/adr/ADR-015-desktop-window.md)).

## Quick start
Requires [uv](https://docs.astral.sh/uv/) and Python 3.12. Commands run as `uv run python -m ...`,
which also works on Windows with Smart App Control on (it blocks the unsigned launcher `.exe`s).

```bash
uv sync
uv run python -m deepsearch models download          # once: the embedding model (~0.6 GB)
uv run python -m deepsearch index "C:\Users\me\Documents"
uv run python -m deepsearch search "the lease for the apartment on Elm Avenue"
uv run python -m deepsearch search "INV-2024-11" --mode lexical   # words and names only, no model
uv run python -m deepsearch stats                    # files, chunks, sizes on disk, model
uv run python -m deepsearch compact                  # give freed space back to the disk
uv run python -m deepsearch serve                    # keep the model loaded: searches take ~60 ms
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
milliseconds; Esc or a click elsewhere minimizes it to its taskbar button (Settings can make it a
tray-only app instead). Two buttons at the top right minimize the window and switch it to full
screen and back (also **F11**). The taskbar shows DeepSearch's own logo. `deepsearch desktop-icon` puts an icon on
the Desktop and in the Start menu that starts it with no console window; clicking it while the
app runs opens the window, and a notification says when it has started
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

**Indexing.**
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

### Phase 5: Hebrew and cross-language search (on `main`, release v0.5.0)
Three Hebrew question sets, each answering a different question: committed test files (anyone can
re-run them), the owner's own files (real documents, private), and a public benchmark (volume,
and comparable with published results). Changes carry a 95% range from a paired bootstrap, and
"may be noise" when the range includes 0.

| Set (hybrid search, arctic) | Questions | nDCG@10 | Recall@10 | Across languages |
|---|---|---|---|---|
| Hebrew test files | 28 (8 across languages) | **0.890** (start of phase: 0.834) | 1.000 | 0.729 (0.594) |
| Owner's files, Hebrew questions | 64 (16 across languages) | 0.730 | 0.849 | 0.656 |
| Kol-Zchut (NDCG@20) | 2,949 | 0.340 | 0.477 | — |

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
  weak spot (bge-m3 +0.14 on both sets that have them): next in Phase 7. Vectors of 1,024 numbers
  gain +0.004 on Kol-Zchut for twice the size, 256 lose 2-3 points on the owner's files: 512 stays.
- **CI** checks the Hebrew test questions on every push, like the English ones.

### Evaluate it yourself
```bash
uv run python -m deepsearch eval --queries eval/queries/fixture-en.jsonl --corpus tests/fixtures/corpus/en
uv run python -m deepsearch eval --queries eval/queries/fixture-he.jsonl --corpus tests/fixtures/corpus
uv run python -m deepsearch eval compare old.json new.json      # the change in every metric
```

## Roadmap and final goal

```mermaid
flowchart LR
    subgraph done["✅ Done"]
        direction TB
        P0["0 · Infrastructure"] --> P1["1 · Meaning search"] --> P2["2 · Evaluation"] --> P3["3 · Hybrid search"] --> P4["4 · Desktop app<br>+ local service"]
    end
    subgraph now["🚧 In progress"]
        P5["5 · Hebrew +<br>cross-lingual"]
    end
    subgraph next["⬜ Next"]
        direction TB
        P6["6 · Incremental indexing<br>+ reliability"] --> P7["7 · Trust &<br>query routing"] --> P8["8 · Reranker<br>(measure first)"] --> P9["9 · Install, speed<br>+ usability"]
    end
    subgraph later["⬜ Later"]
        direction TB
        P10["10 · Image search"] --> P11["11 · Query<br>understanding"] --> P12["12 · OCR"] --> P13["13 · Storage<br>profiles"] --> P14["14 · Polish,<br>v1.0"]
    end
    done --> now --> next --> later
```

| # | Phase | What it adds | Status |
|---|---|---|---|
| 0 | Infrastructure | repo, CI on Ubuntu + Windows, English test corpus | ✅ [v0.0.1](https://github.com/Reefk/DeepSearch/releases/tag/v0.0.1) |
| 1 | Semantic core | `index` + `search` by meaning | ✅ [v0.1.0](https://github.com/Reefk/DeepSearch/releases/tag/v0.1.0) |
| 2 | Evaluation harness | `eval` + quality gate in CI | ✅ [v0.2.0](https://github.com/Reefk/DeepSearch/releases/tag/v0.2.0) |
| 3 | Hybrid search | BM25 + file names + fusion | ✅ [v0.3.0](https://github.com/Reefk/DeepSearch/releases/tag/v0.3.0) |
| 4 | Desktop app | local service, search page, Ctrl+Shift+Space window, Playwright | ✅ [v0.4.0](https://github.com/Reefk/DeepSearch/releases/tag/v0.4.0) |
| 5 | Hebrew + cross-lingual | Hebrew normalization, Hebrew/mixed corpus, RTL, cross-lingual eval | 🚧 |
| 6 | Incremental indexing + reliability | a watcher keeps the index up to date by itself; crash-safe | ⬜ |
| 7 | Trust & query routing | "No results found" when nothing matches; codes lean on keyword search | ⬜ |
| 8 | Reranker (measure first) | a second model re-orders the top results, only if it measurably helps | ⬜ |
| 9 | Distribution, speed profile + usability | a portable Windows build, a fast-indexing choice, a usability test | ⬜ |
| 10 | Image search + unified results | a text query finds photos, in the same result list | ⬜ |
| 11 | Query understanding | "PDFs from last summer about budgets" becomes filters + text | ⬜ |
| 12 | OCR (optional) | text from scanned PDFs and images | ⬜ |
| 13 | Storage profiles | Economy / Balanced / Accurate, with size and accuracy estimates | ⬜ |
| 14 | Polish & release | demo, performance, v1.0 | ⬜ |

**Where it is going.** The final product is one search box for all your files: a question in
Hebrew or English finds documents in either language, and photos by what they show. Each step is
measured before it becomes the default.

![Concept, not a working feature: a Hebrew query for a rental contract finds a Hebrew PDF by name, an English lease summary by meaning, a Hebrew meeting summary with marked words, and a photo. A striped banner reads "CONCEPT — planned for Phase 5+ (not working yet)".](docs/images/concept-phase5.png)

*⚠️ **Concept image, not a screenshot:** a mock page made from the real page's styles before Phase 5
began, with invented names and text. A Hebrew query that finds Hebrew and English files already
works on `main`; finding a photo by what it shows is planned for Phase 10.*

## Privacy and security
- **Local only.** No cloud and no paid APIs. The model is downloaded once; after that,
  `index` and `search` never use the network.
- **The service listens on 127.0.0.1 only**, never on the network. A new secret token is made at
  every start and every request needs it. `Host` and `Origin` checks stop other websites and DNS
  rebinding ([ADR-019](docs/adr/ADR-019-local-service-security.md)).
- **Files are opened only inside the indexed folders.** Requests name files by id, never by path.
  Previews come from the stored text, so a preview never opens the file (and never downloads an
  online-only OneDrive file).
- **No file contents or query text in logs.** Request lines aren't logged, since a URL can hold a
  query.
- **Secret files are never indexed** (keys, certificates, password databases, `.env` files).

## Stack
Python 3.12 · uv · SQLite (WAL, FTS5) · exact vector search (HNSW optional) · ONNX Runtime ·
FastAPI + uvicorn · Jinja2 + HTMX (no JavaScript build) · pywebview (desktop window) · pytest ·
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

Docs: [ROADMAP.md](ROADMAP.md) (plan and status) · [docs/adr/](docs/adr/) (decisions) ·
[docs/design/model-choices.md](docs/design/model-choices.md) (models and architecture) ·
[CHANGELOG.md](CHANGELOG.md)

Key decisions: [ADR-001](docs/adr/ADR-001-english-first.md) English first ·
[ADR-003](docs/adr/ADR-003-vector-index.md) vector index ·
[ADR-004](docs/adr/ADR-004-chunking.md) chunking ·
[ADR-005](docs/adr/ADR-005-embedding-model.md) embedding model ·
[ADR-006](docs/adr/ADR-006-search-mode.md) hybrid search ·
[ADR-007](docs/adr/ADR-007-hebrew-keyword-analysis.md) Hebrew keyword search ·
[ADR-015](docs/adr/ADR-015-desktop-window.md) desktop window ·
[ADR-019](docs/adr/ADR-019-local-service-security.md) local service security

## Credits
Inspired by [Mesa](https://github.com/biantsh/mesa) (MIT) — ideas such as hybrid search and per-category
score normalization. No Mesa code is used; DeepSearch is written from scratch.

Some plans also borrow ideas from [Kensaku](https://github.com/yjid/kensaku) (MIT), e.g. measuring
exact search against HNSW at desktop scale, never indexing files that hold secrets, a fast
file-name tier, and look-alike matching for OCR errors. No Kensaku code is used.

Screenshots use the synthetic test corpus in `tests/fixtures/corpus/` (made-up content).

## License
[MIT](LICENSE). Third-party dependencies and their licenses are listed in [THIRD_PARTY.md](THIRD_PARTY.md).
