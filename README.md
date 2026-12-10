# DeepSearch

[![CI](https://github.com/Reefk/DeepSearch/actions/workflows/ci.yml/badge.svg)](https://github.com/Reefk/DeepSearch/actions/workflows/ci.yml)

Local, bilingual (Hebrew + English) file search by **content and meaning**.

> 🚧 Early development. [v0.1.0](CHANGELOG.md) (Phase 1) searches English documents (TXT,
> Markdown, Word, PDF) by meaning from the command line, entirely offline. Next: Phase 2, an
> evaluation harness that measures every later change. English first; Hebrew and cross-lingual
> search arrive in Phase 5 ([ADR-001](docs/adr/ADR-001-english-first.md)). See
> [ROADMAP.md](ROADMAP.md).

## Goals
- **Hybrid search** — semantic (embeddings) + lexical (BM25). English first, then Hebrew and
  cross-lingual queries.
- **Image search by content** — a text query like "a dog running in a field" finds matching photos.
- **Measured** — every improvement is backed by numbers (nDCG@10, Recall@10, MRR) in an ablation table.
- **Private by design** — everything runs locally; no paid APIs; your files never leave your machine.

## Usage (English semantic search, Phase 1)
```bash
uv sync
uv run python -m deepsearch models download          # once: the embedding model (~2.3 GB)
uv run python -m deepsearch index "C:\Users\me\Documents"
uv run python -m deepsearch search "the lease for the apartment on Elm Avenue"
uv run python -m deepsearch stats                    # files, chunks, sizes on disk, model
```

`search` lists files best first, each with the page or lines of its best passage and a snippet.
`index` again picks up only new, changed and deleted files; files OneDrive made online-only stay
searchable, and nothing is downloaded. The index lives in `data/` under the
folder you run the commands from; set `storage:` in `config.yaml` to keep it elsewhere
(see `config.yaml.example`). Files that usually hold secrets (keys, certificates, password
databases, `.env` and credential files) are never indexed; the list is `index.sensitive`.

## Planned stack
Python 3.12 · uv · SQLite (WAL, FTS5) · HNSW vector index · sentence-transformers ·
FastAPI + Jinja2 + HTMX · pytest + Playwright · GitHub Actions (Ubuntu + Windows)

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
