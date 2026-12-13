# DeepSearch

[![CI](https://github.com/Reefk/DeepSearch/actions/workflows/ci.yml/badge.svg)](https://github.com/Reefk/DeepSearch/actions/workflows/ci.yml)

Local, bilingual (Hebrew + English) file search by **content and meaning**.

> 🚧 Early development. [v0.3.0](CHANGELOG.md) (Phase 3) searches documents (TXT, Markdown, Word,
> PDF) from the command line, entirely offline, by meaning, by exact words and by file name, and
> measures its own quality. Next: Phase 4, a desktop app. English first; Hebrew search arrives in
> Phase 5 ([ADR-001](docs/adr/ADR-001-english-first.md)). See [ROADMAP.md](ROADMAP.md).

## Goals
- **Hybrid search** — semantic (embeddings) + lexical (BM25). English first, then Hebrew and
  cross-lingual queries.
- **Image search by content** — a text query like "a dog running in a field" finds matching photos.
- **Measured** — every improvement is backed by numbers (nDCG@10, Recall@10, MRR) in an ablation table.
- **Private by design** — everything runs locally; no paid APIs; your files never leave your machine.

## Usage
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
```

`search` combines three searches by default: by meaning (the embedding model), by words (BM25,
so exact codes like `INV-2024-11` are found) and by file name (typos included, so `budgt` finds
`budget_2024.xlsx`, and photos or zips are found by name). It lists files best first, each with
the page or lines of its best passage, a snippet with your words marked, and which searches found
it. `--mode semantic` or `--mode lexical` runs one kind alone. While `deepsearch serve` runs on
the same index, `search` asks it instead of loading the model itself (about 2 s for the command
instead of 16 s); `--no-service` searches without it. `serve` also prints the link to the
**search page**: file-name matches appear as you type, the best matches follow with snippets,
and a preview shows the passage. Arrows select, Enter opens, Ctrl+Enter shows the file in its
folder, Esc clears. On Windows, `deepsearch app` runs it all as a desktop app: it waits in the
tray, and **Ctrl+Shift+Space** (`desktop.hotkey`) opens the search window from anywhere, in a
few milliseconds; Esc or a click elsewhere hides it again.
`index` again picks up only new, changed and deleted files; files OneDrive made online-only stay
searchable, and nothing is downloaded. The index and your `config.yaml` live in a per-user
folder (`%LOCALAPPDATA%\DeepSearch` on Windows, `~/.local/share/deepsearch` elsewhere), so every
command finds the same index wherever it runs. A `config.yaml` in the current folder comes first,
and `storage:` in it moves the index (see `config.yaml.example`). An index from before v0.4.0
(in `data/`) is moved with `deepsearch move-index`. Files that usually hold secrets (keys, certificates, password
databases, `.env` and credential files) are never indexed; the list is `index.sensitive`.
Copies of the same file are embedded once and listed together in the results. Build output of
code projects is skipped. A long file gets vectors for its first 200 chunks; the rest is kept for
keyword search. Chunk text is stored compressed.

## Measured (v0.2.0)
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

## Measured (v0.3.0: hybrid search)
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

## Evaluate
```bash
uv run python -m deepsearch eval --queries eval/queries/fixture-en.jsonl --corpus tests/fixtures/corpus/en
uv run python -m deepsearch eval compare old.json new.json      # the change in every metric
```

## Stack
Python 3.12 · uv · SQLite (WAL, FTS5) · exact vector search (HNSW optional) · ONNX Runtime ·
pytest · GitHub Actions (Ubuntu + Windows) · planned for the app: FastAPI + Jinja2 + HTMX, Playwright

## Development
Requires [uv](https://docs.astral.sh/uv/). Tools run through `python -m`, which also works on
Windows with Smart App Control on.

```bash
uv sync
uv run python -m deepsearch --version
uv run ruff check . && uv run ruff format --check . && uv run pyright
uv run python -m pytest -m "unit or integration or e2e or model"
```

Docs: [ROADMAP.md](ROADMAP.md) (plan and status) · [docs/adr/](docs/adr/) (decisions) ·
[docs/design/model-choices.md](docs/design/model-choices.md) (models and architecture) ·
[CHANGELOG.md](CHANGELOG.md)

## Credits
Inspired by [Mesa](https://github.com/biantsh/mesa) (MIT) — ideas such as hybrid search and per-category
score normalization. No Mesa code is used; DeepSearch is written from scratch.

Some plans also borrow ideas from [Kensaku](https://github.com/yjid/kensaku) (MIT), e.g. measuring
exact search against HNSW at desktop scale, never indexing files that hold secrets, a fast
file-name tier, and look-alike matching for OCR errors. No Kensaku code is used.

## License
[MIT](LICENSE). Third-party dependencies and their licenses are listed in [THIRD_PARTY.md](THIRD_PARTY.md).
