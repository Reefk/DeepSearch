# DeepSearch

Local, bilingual (Hebrew + English) file search by **content and meaning**.

> 🚧 Early development — Phase 0 (infrastructure). English first; Hebrew and cross-lingual search
> arrive in Phase 5 ([ADR-001](docs/adr/ADR-001-english-first.md)). See [ROADMAP.md](ROADMAP.md).

## Goals
- **Hybrid search** — semantic (embeddings) + lexical (BM25). English first, then Hebrew and
  cross-lingual queries.
- **Search inside recordings** by what was said, jumping to the exact second.
- **Measured** — every improvement is backed by numbers (nDCG@10, Recall@10, MRR) in an ablation table.
- **Private by design** — everything runs locally; no paid APIs; your files never leave your machine.

## Planned stack
Python 3.12 · uv · SQLite (WAL, FTS5) · numpy · sentence-transformers · faster-whisper ·
FastAPI + Jinja2 + HTMX · pytest + Playwright · GitHub Actions (Ubuntu + Windows)

## Credits
Inspired by [Mesa](https://github.com/biantsh/mesa) (MIT) — ideas such as hybrid search and per-category
score normalization. No Mesa code is used; DeepSearch is written from scratch.

## License
[MIT](LICENSE). Third-party dependencies and their licenses are listed in [THIRD_PARTY.md](THIRD_PARTY.md).
