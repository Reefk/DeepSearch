# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow the
phase scheme in [ROADMAP.md](ROADMAP.md) (`v0.<phase>.x`).

## [Unreleased]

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

[Unreleased]: https://github.com/Reefk/DeepSearch/compare/v0.0.1...HEAD
[0.0.1]: https://github.com/Reefk/DeepSearch/releases/tag/v0.0.1
