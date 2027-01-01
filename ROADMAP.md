# DeepSearch — Roadmap

> Local file search by content and meaning — English first, then Hebrew and cross-lingual search.
> Inspired by [Mesa](https://github.com/biantsh/mesa) (MIT) — ideas only. The code is written from scratch.

## Project goals
1. **Hybrid search** (meaning + words) that works really well — first in English, then in Hebrew and
   across the two languages (cross-lingual search).
2. **Image search by content:** a text query like "a dog running in a field" finds matching photos.
3. **Measurement:** every improvement is proven with numbers, in an ablation table in the README.
4. **Portfolio project:** clean code, tests, CI/CD, documentation and a demo.

Search inside recordings moved to [Future additions](#future-additions) ([ADR-002](docs/adr/ADR-002-images-core-audio-future.md)).

## Principles that don't change
- Everything runs locally: no paid APIs, and files never leave the machine.
- Keep the architecture light: no Elasticsearch, Redis, Kubernetes, cloud services or external
  LLM APIs unless a measured need justifies them (owner, 2026-12-14, from the external review).
- No code copied from Mesa or Kensaku, only ideas; if code is ever copied, its MIT notice goes into
  `THIRD_PARTY.md`. Credit in the README.
- No AGPL or GPL dependencies (e.g. no PyMuPDF). Every dependency is recorded in `THIRD_PARTY.md`.
- Models: any license that allows our use, recorded per model (source, license, commercial-use flag)
  in the model registry and `THIRD_PARTY.md`. DeepSearch is a personal, non-commercial project, so
  non-commercial licenses (CC BY-NC, e.g. the Jina models) are allowed (owner's decision, ADR-014). If
  it ever becomes commercial, every non-commercial model must be replaced, which means a full re-index.
- Personal files, model weights and `.env` files never go into git.
- **Runs on ordinary PCs** (owner, 2026-12-10: other people will use it): Windows, macOS and Linux,
  Intel, AMD and ARM, with or without a graphics card. Nothing requires a GPU or a special chip
  feature (AMX, BF16, AVX-512). Speedups that help every machine come first (a smaller model, int8
  on ONNX Runtime); hardware-specific ones (a GPU, OpenVINO) are optional extras that switch on by
  themselves when present. Defaults such as thread count and batch size are detected on each PC,
  not tuned for the dev laptop, and speed is measured on more than one kind of machine (the CI
  runners are the second one).
- A phase isn't done without green tests in CI and an updated Vault.

## Language strategy
**English first** (Phases 0–4) to get a complete, demo-able system quickly; **Hebrew and cross-lingual
search** get a dedicated phase (Phase 5), right after the UI. See
[ADR-001](docs/adr/ADR-001-english-first.md).

Guardrails kept from day one, so Hebrew is an addition and not a rewrite:
- **One multilingual setup**, not separate Hebrew and English pipelines: a multilingual embedding
  model from Phase 1, one vector space, and cross-lingual retrieval almost for free. (All top-3
  solutions of the MAFAT Hebrew semantic retrieval challenge were built on multilingual models.)
- A `lang` column in the schema from Phase 1.
- Text normalization behind a per-language `Normalizer` interface, applied **symmetrically** to
  indexed text and queries (Phase 3). Hebrew becomes a second implementation.
- No Latin/ASCII assumptions: encoding detection, UTF-8 everywhere, `dir="auto"` in the UI.

## Stack
| Area | Choice |
|---|---|
| Language & tooling | Python 3.12, `uv`, `ruff`, `pyright`, `pytest`, `hypothesis`, `pre-commit` |
| Storage | SQLite (WAL mode, FTS5) and a vector index: exact search by default, HNSW optional (ADR-003) |
| Extraction | `pypdfium2`, `python-docx`, `charset-normalizer` |
| Models | ONNX Runtime by default, `sentence-transformers` (PyTorch) optional (ADR-005); `no LLM for query understanding (rules only, ADR-010); weights pinned by revision, offline after the first download |
| Server & UI | FastAPI, Jinja2 + HTMX (no Node build), `pywebview` (desktop window) |
| E2E tests | Playwright (Python), httpx |
| CI/CD | GitHub Actions: Ubuntu + Windows, model cache, nightly eval, Kol-Zchut benchmark before a release |

## Phase map

| # | Phase | Main deliverable | Estimate (part-time) | Status |
|---|---|---|---|---|
| 0 | Infrastructure | repo, CI, structure, Vault, English test corpus | 3–5 days | ✅ [v0.0.1](https://github.com/Reefk/Unbury/releases/tag/v0.0.1) |
| 1 | Semantic core | `deepsearch index` + `deepsearch search` (English) | 1–2 weeks | ✅ [v0.1.0](https://github.com/Reefk/Unbury/releases/tag/v0.1.0) |
| 2 | Evaluation harness | `deepsearch eval` + quality gate in CI | 1 week | ✅ [v0.2.0](https://github.com/Reefk/Unbury/releases/tag/v0.2.0) |
| 3 | Hybrid search | BM25 + English normalization + fusion | 1–1.5 weeks | ✅ [v0.3.0](https://github.com/Reefk/Unbury/releases/tag/v0.3.0) |
| 4 | Desktop app | minimal search window (global shortcut) + local service + Playwright | 1.5–2 weeks | ✅ [v0.4.0](https://github.com/Reefk/Unbury/releases/tag/v0.4.0) |
| 5 | Hebrew + cross-lingual | Hebrew normalization, Hebrew/mixed corpus, RTL, cross-lingual eval | 1.5–2 weeks | ✅ [v0.5.0](https://github.com/Reefk/Unbury/releases/tag/v0.5.0) |
| 6 | Incremental indexing + reliability | watcher, reconciliation, deletions, crash safety | 1–1.5 weeks | ✅ [v0.6.0](https://github.com/Reefk/Unbury/releases/tag/v0.6.0) |
| 7 | Trust & query routing | a "no results" threshold, rule-based routing per query type | 1 week | ✅ [v0.7.0](https://github.com/Reefk/Unbury/releases/tag/v0.7.0) |
| 8 | Reranker (measure first) | a go/no-go measurement, then reranking | 1 week | ✅ [v0.8.0](https://github.com/Reefk/Unbury/releases/tag/v0.8.0) |
| 9 | Distribution, speed profile + usability | portable Windows build, fast-indexing choice (measured, not offered), usability test (pilot) | 1–1.5 weeks | ✅ [v0.9.0](https://github.com/Reefk/Unbury/releases/tag/v0.9.0) |
| 10 | Image search + unified results | text query → photos (English and Hebrew), in the same result list | 1–1.5 weeks | ✅ [v0.10.0](https://github.com/Reefk/Unbury/releases/tag/v0.10.0) |
| 11 | Query understanding | en/he rules to filters + text (no LLM, ADR-010) | 1–2 weeks | ✅ [v0.11.0](https://github.com/Reefk/Unbury/releases/tag/v0.11.0) |
| 12 | OCR (optional) | text from scanned PDFs and images | 1 week | ✅ [v0.12.3](https://github.com/Reefk/Unbury/releases/tag/v0.12.3) |
| 13 | Disk use | see what takes up space, a clean-up button, remove old models | 2–3 days | ✅ |
| 14 | Polish & release | README, demo, performance, v1.0 | 1 week | ✅ [v1.0.0](https://github.com/Reefk/Unbury/releases/tag/v1.0.0) |

Statuses: ⬜ not started · 🚧 in progress · ✅ done

Not scheduled: [Future additions](#future-additions) (search inside recordings, and items moved
out in the 2026-12-14 reorder).

> **Reorder (owner, 2026-12-14, from the external review):** incremental indexing, reliability,
> trust and installation come before image search: a desktop search that doesn't update itself,
> or that nobody else can install, fails before image search matters. Phases 6+ were renumbered
> (old 6 → 10, 7 → 6, 8 stays, 9 → 11, 10 → 12, 11 → 13, 12 → 14); `v0.<phase>.x` still holds.

> Estimates assume working alongside studies. The first "something to show" point comes after
> Phase 3 (English hybrid search), a strong demo after Phase 4, and the strongest portfolio point after
> Phase 5 (bilingual, measured).

---

## Phase 0 — Infrastructure
**Goal:** a project skeleton where every push goes through automated checks, and the Vault
documentation is ready.

**Deliverables**
- GitHub repo with `main`, a basic README, LICENSE (MIT) and `.gitignore`.
- Folder structure (see below), `pyproject.toml` with `uv`.
- First CI: lint, type-check and unit tests on Ubuntu and Windows.
- A small synthetic English test corpus.
- The project structure in the Obsidian Vault.

**Tasks**
- [x] `git init`, `gh repo create` (ask: public or private), first push.
- [x] `pyproject.toml`: Python 3.12, dev dependencies (ruff, pyright, pytest, pytest-cov, hypothesis, pre-commit).
- [x] Folder structure:
  ```
  src/deepsearch/{core,ingest,text,models,store,search,api,ui,cli}/
  tests/{unit,integration,e2e,fixtures/corpus}/
  eval/{queries,reports}/
  docs/adr/
  .github/workflows/
  ```
- [x] `config.yaml.example` + config loading (folders, exclusions, models, device, DB path).
- [x] `.gitignore`: `.env`, `data/`, `*.npy`, `*.gguf`, `*.safetensors`, `*.bin`, `models/cache/`, `eval/private/`.
- [x] `pre-commit`: ruff (lint + format), large-file check (over 1MB), secret detection.
- [x] Check that Python's `sqlite3` supports FTS5 on Windows and Ubuntu, as an automated test in CI.
- [x] Test corpus: 20–30 short synthetic **English** documents (TXT, MD, DOCX, PDF) in
  `tests/fixtures/corpus/en/`, covering distinct topics (so paraphrase queries have one right answer),
  exact identifiers (e.g. `INV-2024-11`) and numbers. All written from scratch so there are no licensing
  issues. Hebrew and mixed documents come in Phase 5.
- [x] `.github/workflows/ci.yml`: matrix of ubuntu-latest + windows-latest, `uv sync`, ruff, pyright, `pytest -m "unit"`.
- [x] `.github/workflows/license-check.yml`: `pip-licenses` that fails on GPL and AGPL.
- [x] `CHANGELOG.md`, `THIRD_PARTY.md`, `docs/adr/ADR-000-template.md`.
- [x] Vault: create `Projects/DeepSearch/` with Overview, Phases, Decisions, Learnings, Log, Metrics, Research Radar and Interview Prep.

**Tests**
- Unit: config loading, FTS5 availability.
- E2E: nothing yet, but `deepsearch --version` runs from the CLI (smoke test).

**Definition of Done:** CI green on both operating systems, tag `v0.0.1`, Vault ready.

**Risks:** Windows specifics (paths, encoding). Deal with them now, not later.

---

## Phase 1 — Semantic core
**Goal:** index a folder of English documents and search it by meaning from the CLI.

**Deliverables:** `deepsearch index <folder>`, `deepsearch search "<query>" [--top 10]`,
`deepsearch stats` and `deepsearch models download`.

**Approved plan (2026-12-06):** see the Phase 01 note in the vault. Dependencies: sentence-transformers
with the **CPU-only torch build** (from the PyTorch index, so Linux doesn't pull GBs of GPU libraries),
usearch, pypdfium2, python-docx, charset-normalizer, numpy.

**Tasks**
- [x] **DB schema** (`store/schema.sql`), including simple migrations based on `meta.schema_version`:
  `files(id, path, ext, category, size, mtime_ns, content_hash, lang, status, error, indexed_at, embed_model)`
  `chunks(id, file_id, ordinal, locator_kind, locator_start, locator_end, text, lang)`
  `meta(key, value)` — including the embedding model's name, pinned revision and vector size. When
  they differ from the config, `index` rebuilds the index from scratch and `search` refuses to mix
  old and new vectors (Phase 6 does the rebuild in the background).
  The `lang` columns exist from day one: every chunk stores its detected language, always `en` until
  Phase 5 adds language detection.
- [x] **Ready for Hebrew from day one** (owner, 2026-12-06): the multilingual model stays, so Hebrew
  needs no re-index; no English-only assumptions (no ASCII-only normalization, no stripping of
  non-Latin characters); chunk length is counted with the model's tokenizer.
  Checked at the end of the phase (2026-12-08): the default is multilingual-e5-small; the only
  ASCII check in the code spots garbled encodings and treats Hebrew as a real script; the chunker
  counts with the model's tokenizer and never splits a letter from its marks; Hebrew folder and
  file names run through the unit tests of 14 modules.
- [x] **Scanner:** walk folders with exclusions (`.git`, `node_modules`, Python environments, hidden
  files, size limit) and filter by extension. On Windows (owner, 2026-12-06), also skip:
  - OneDrive cloud-only placeholders: decided from the file attributes alone, so a download is never
    triggered;
  - system folders (`Windows`, `Program Files`, `Program Files (x86)`, `ProgramData`,
    `$Recycle.Bin`, `System Volume Information`, `AppData`);
  - files and folders with the Windows *hidden* attribute;
  - symlinks and junctions, which are never followed, so loops are impossible.

  Paths longer than 260 characters work (the `\\?\` long-path form).
- [x] **Change detection:** compare size + modification time first; compute sha256 only when one of
  them changed; an unchanged hash means nothing is redone.
  Done (2026-12-07) in `ingest/pipeline.py`. Changing the model or the chunk sizes means every file
  is embedded again; the old index file is deleted before the new settings are recorded.
- [x] **Extractors** behind one interface, `extract(path) -> list[Segment(text, locator)]`:
  - TXT and MD: encoding detection with `charset-normalizer` (no UTF-8-only assumption).
  - DOCX: paragraphs and tables.
  - PDF: pypdfium2, text per page.
- [x] **Chunker:** by paragraph, merging up to ~400 tokens, ~50 tokens of overlap, keeping the locator (page).
- [x] **File name and folder in the first chunk** (moved from Phase 3, owner, 2026-12-06): the cleaned
  file name (`_` and `-` become spaces, camelCase is split) and the folder path inside the indexed
  folder are prepended to each file's first chunk, at embedding time only; the stored chunk text stays
  clean for snippets.
  Done (2026-12-07): `text/names.py` cleans the name, and the pipeline adds it to the first chunk.
  If the prompt, title and chunk together would be longer than the model reads, words are dropped
  from the end of the title; chunk sizes the model can't read are refused at the start.
- [x] **Embedder** (`models/embedder.py`): an `Embedder` interface with two implementations:
  - `SentenceTransformerEmbedder`: query and document prompts per model (e.g. `query:`/`passage:` for
    e5, `task: search result | query:` for EmbeddingGemma 2), batching, L2 normalization.
  - `FakeEmbedder`: a deterministic vector from a hash, for unit tests without a model.

  Progress: the interface and `FakeEmbedder` are done (task 5); `SentenceTransformerEmbedder`
  comes with the real model in task 6.
- [x] **Model registry:** model name, pinned Hugging Face revision, native dimensions and supported
  Matryoshka sizes, query and document prompts, and license with a commercial-use flag (ADR-014).
  Vectors are re-normalized after Matryoshka truncation. The initial default model is
  `multilingual-e5-small` — multilingual on purpose, so Phase 5 doesn't need a new index design. The
  final choice is made in Phase 2.
- [x] **Offline:** models are downloaded once, at their pinned revision, with
  `deepsearch models download`; after that they load from the local cache only (`HF_HUB_OFFLINE=1` in
  tests). `index` and `search` never use the network: if the model is missing, they stop with a message
  that says how to download it.
- [x] **Vector index** (`store/vectors.py`): an **HNSW** index from the start (owner's decision,
  2026-12-05), keyed by chunk_id, with add, delete and save/load, behind a `VectorIndex` interface.
  Library: `usearch` (Apache 2.0: real deletes, float16 storage, loads under Smart App Control;
  `hnswlib` only marks deletions and `faiss` cannot delete from an HNSW index).
  **Consistency with SQLite** (owner's decision, 2026-12-06, to keep the index small): the vectors live
  **only in the HNSW file**; a second copy in SQLite would cost ~550 MB per GB of text. A file stays
  `pending` until the index file that holds its vectors has been saved (atomically: write a temporary
  file, then rename); after a crash only the `pending` files are embedded again. Clean-ups rebuild from
  the vectors stored inside the HNSW file. If the file itself is lost, everything is embedded again.
  Recorded in ADR-003.
  Done (2026-12-06): `HnswIndex` with add (replaces an existing vector), remove, search, read-back,
  `rebuilt()`, atomic save/load. Settings in `config.yaml` (`vector_index:`): connectivity 16,
  expansion_add 128, **expansion_search 512** (the library's 64 found only 84% of the true top 10
  at 150,000 text-like vectors; 512 found 100%, ~12 ms for one search). usearch can't open paths with
  non-English letters on Windows, so Python writes the file (cost: a second copy in memory while
  saving).
  916 bytes per chunk at 384 dims (~650 MB per GB of text).
- [x] **Semantic search:** embed the query, HNSW nearest-neighbour search (inner product on normalized
  vectors), top-k chunks, aggregate per file by max, and return the locator of the best chunk.
  Done (2026-12-07): `search/semantic.py` (`SemanticSearch`: open once, search many times).
  - Ranking stays exact under grouping: more chunks are fetched until they cover `top` files.
  - Only `indexed` files are shown, so leftovers and files whose vectors aren't saved yet are
    skipped.
  - An index made with another model is refused with a message to run `index` again.
- [x] **Transactional writes** per file (delete the old, insert the new). If a file fails, the error is
  recorded and indexing continues; a failed file is tried again only when it changes.
  Done (2026-12-07): `store/catalog.py` (rows) and `ingest/pipeline.py`. A file that can't be read
  is `failed`, one without text is `empty`. A model or database error stops the run instead: it
  isn't the file's fault. Deleted files lose their rows and vectors. A folder that can't be reached
  keeps its files.
  **Saving the vector index** (owner, 2026-12-07): every 10 minutes during a long run
  (`vector_index.save_every_minutes`) and once at the end, and **only if vectors were added or
  removed since the last save** (a "dirty" flag), so a run that changes nothing never rewrites the
  file. Every save rewrites the whole file (~650 MB per GB of text), which is why it isn't saved
  after every file; Phase 6 adds a delta file for the watcher that runs all day.
- [x] **CLI** with `typer`: `index`, `search`, `stats` and `models download`, with formatted output via
  `rich`. Heavy libraries (torch) are imported only by the commands that need them.
  Done (2026-12-07): `cli/app.py` + `cli/output.py`.
  - `index` shows live progress and a summary; `search` shows file, page or lines, score, path and
    a snippet; `stats` shows files by state, sizes on disk and the model, without loading it.
  - Results go to stdout, progress and errors to stderr; output to a pipe is UTF-8 (cp1255
    consoles).
  - Tested: `stats` and a failed `search` never import torch (`python -X importtime`).
- [x] **Files that hold secrets are never indexed** (owner, 2026-12-07, from the Kensaku review):
  key and certificate files, SSH keys, password databases, `.env` and credential files, matched by
  name. They have their own setting (`index.sensitive`), so a custom `exclude` list doesn't drop
  them. Today most of them aren't a supported type anyway; it matters from Phase 3, when every file
  gets at least a name entry.
  Done (2026-12-07): checked right after links, before every other rule, and reported as "may hold
  secrets". A file indexed before it counted as sensitive leaves the index on the next run.
  Documents that only mention secrets ("password policy.docx") are kept (tested).
- [x] **Files OneDrive made online-only stay in the index** (owner, 2026-12-07, from the Kensaku
  review): Windows frees up files not opened for a while (Storage Sense). The scanner skips them
  without downloading, but the index then deleted them as if they were gone, so they silently
  dropped out of search. Their entries are now left as they are, like the files of an unreachable
  folder.
  Done (2026-12-07): the scanner reports each entry it skips (`on_skip`); the pipeline counts an
  online-only file as seen, and keeps every file under an online-only folder (it can't be listed
  without a download). A file downloaded again unchanged isn't embedded again. Known limit: a
  file deleted in the cloud while its folder is online-only stays in the index until the folder is
  downloaded again (Phase 3's name-only entries and Phase 6's reconciliation revisit it).
- [x] ADR-003: HNSW library and keeping the index consistent with SQLite
  (`docs/adr/ADR-003-vector-index.md`).
- [x] ADR-004: chunking choice (`docs/adr/ADR-004-chunking.md`).

**Tests**
- Unit: chunker (boundaries, overlap, locator), every extractor on fixture files, vector index (add,
  delete, search, save/load), per-file aggregation.
- Unit: HNSW recall@10 against exact (brute-force) search is at least 0.99 on text-like vectors, so
  the approximate index never silently costs quality, and the library's default of 64 candidates
  fails it. (Not on uniformly random vectors: in 384 dimensions they are all about equally far
  apart, a case no real data has; ADR-003.)
- Unit: queries are encoded with the query prompt and documents with the document prompt (forgetting
  this silently hurts accuracy).
- Integration: index the fixture corpus with the real small model (marked `@pytest.mark.integration`,
  model in the CI cache), with `HF_HUB_OFFLINE=1` to prove nothing is downloaded at runtime.
- E2E: a full run of `deepsearch index fixtures/` then `deepsearch search`, checking that a known query
  returns the right file in the top 3.

**CI:** an `integration` job with `actions/cache` for the HuggingFace folder (done in task 6: Ubuntu +
Windows, tests run with `HF_HUB_OFFLINE=1`), and the CLI end to end. Done (task 10) as a step of
that job rather than a separate `e2e-cli` job, so the model is cached once: e2e tests that need the
model carry the `model` marker; the other e2e tests stay in the fast `checks` job.

**Definition of Done:** English search works on the corpus, all tests green, `v0.1.0`.

**Risks:** model download time in CI (hence the cache and a small model); install size (hence the
CPU-only torch build); a slow CLI start (torch takes ~9 s to import, hence lazy imports).

---

## Phase 2 — Evaluation harness
**Goal:** every later change is measured in numbers.

**Deliverables:** `deepsearch eval --queries <file> [--config <variant>]`, a Markdown report, and a
quality gate in CI.

**Started early** (owner, 2026-12-06): the evaluation set is built in parallel with Phase 1, because
almost every later decision (model, chunk size, storage profiles, score threshold) is measured on it.

**Tasks**
- [x] **First step** (owner, 2026-12-08): add the `model` pytest marker (tests that load the real
  model; the CI real-model job runs them) to CLAUDE.md §4's marker list and to the local-checks
  command, so the rules match what the code and CI already do.
- [x] `queries.jsonl` format:
  ```json
  {"id": "en-012", "query": "summary of the lecture on neural networks", "lang": "en",
   "type": "paraphrase", "author": "claude",
   "relevant": {"study/ml/lecture-neural-networks.pdf": 2, "study/ml/exam-notes-gradient-descent.md": 1}}
  ```
  Types: `keyword`, `paraphrase`, `identifier` (an ID such as `INV-2024-11`), `file_name` (words
  from the file's name or folder), `filter`, `no_answer` (no file is relevant; calibrates the minimum
  score threshold, which is model-specific and re-tuned after every model change), `cross_lingual`
  (from Phase 5), `image` (from Phase 10). Identifiers and file names are where keyword search should
  beat semantic search, so they get their own types for Phase 3's comparison. `author` (`claude` or
  `owner`) shows whether Claude's queries, written after reading the documents, score higher than
  the owner's. Grades: 2 = the answer, 1 = partly relevant, not listed = 0. A unit test checks the
  format and that every listed file exists (`tests/unit/test_eval_queries.py`).
- [x] **Metrics** (`eval/metrics.py`): Recall@k, MRR@10, nDCG@10 (with graded relevance), p50 and p95
  latency, broken down by language and type (language matters from Phase 5).
- [x] **Runner:** runs all queries against a given configuration and produces
  `eval/reports/<date>-<variant>.md` and JSON.
- [x] **Comparison:** `deepsearch eval compare A.json B.json` shows the delta for each metric.
- [x] **Fixture queries** (committed to git): ~40 English queries drafted by Claude (keyword,
  paraphrase in other words than the file's, identifiers like `INV-2024-11`, file names, and ~5
  `no_answer`), plus ~10 written by the owner from the file titles only, so the set doesn't just reuse
  the documents' wording. Relevance graded 0–2; the owner reviews and has the final say. The fixture
  corpus first grows from 24 to ~100 files: with 24, a single query moves Recall by ~4 points.
  Progress (2026-12-06): the corpus has 100 files in folders (`work/`, `study/`, `home/`, `personal/`,
  `travel/`, `tech/`, `community/`), with deliberate near-neighbours (three invoices from the same
  studio, two incident reports, three insurance documents, two council minutes) and five long
  documents whose answers sit deep inside; 48 queries by Claude are in `eval/queries/fixture-en.jsonl`,
  plus 8 by the owner (written from the file names and one-line summaries, graded by Claude, approved
  by the owner). The owner's are short and loose ("lab tests", "city auto meeting", one typo kept).
  Closed at 56 queries (48 + 8 by the owner instead of ~10).
- [x] **Private corpus** (outside git, in `eval/private/`): 300–500 of your own files (copies) and 100
  queries (English for now; Hebrew queries are added in Phase 5), starting with ~30 written from real
  needs. Labeling by pooling: for each query, the runner shows the top results of several methods and
  the owner ticks the relevant ones. The README numbers come from it.
  Progress (2026-12-09): 395 of the owner's files (studies, notes, project docs, downloads, CVs),
  picked by a script that left out sensitive folders on purpose, plus 100 synthetic files on topics
  the owner's files don't cover (pets, sport, cooking, home repairs, finance, space, geology…), with
  near-neighbours and long PDFs, so the result is not proven only on the owner's own topics. 48
  queries so far: 28 from the owner's edited list, 20 more by Claude in his style (approved). All
  three models indexed the corpus (e5-small 11.5 min, Arctic 1 h 35 min, bge-m3 1 h 33 min for ~4,900
  chunks). `eval pool` built the grading sheet from their top 10s: 952 files to grade. Next: the
  owner grades, `eval grade`, then the comparison.
  Graded (2026-12-10): the owner graded 7 queries and asked Claude to grade the other 38 the same
  way; 45 have answers, 3 have none. Still to grow toward 100 queries (Hebrew ones in Phase 5).
  **Closed at 48 queries (owner, 2026-12-12):** growing toward 100 moves to Phase 3, where
  keyword search needs more exact-word questions anyway.
- [x] **Embedding model comparison** on the private corpus — multilingual candidates, since Hebrew
  follows. **Matryoshka support is required for the default model** (owner, 2026-12-06: the Phase 13
  storage profiles depend on it); models without it stay in only as a Hebrew-quality yardstick. Other
  criteria: maximum input length against the chunk size, CPU speed, and Hebrew. Any model change after
  real data is indexed means a full re-index.
  - multilingual-e5-small (the CI default);
  - multilingual-e5-large-instruct and bge-m3 (MIT) — older but proven on Hebrew: every top-3
    solution of the MAFAT Hebrew retrieval challenge was built on e5-large or bge-m3 (no Matryoshka:
    the Hebrew yardstick);
  - Qwen3-Embedding-0.6B (Apache 2.0) and Nemotron-3-Embed-1B (OpenMDW-1.1);
  - EmbeddingGemma 2 (Apache 2.0) — dropped from this comparison (owner, 2026-12-09): it also reads
    images and video, and sentence-transformers can't load it without torchvision, a compiled
    library we don't otherwise need. It stays the first image candidate for Phase 10, which decides
    on torchvision;
  - jina-embeddings-v5-text-small (CC BY-NC 4.0, allowed by ADR-014; Matryoshka 32–1024);
  - granite-embedding-311m-multilingual-r2 (Apache 2.0; added by the owner, 2026-12-09, from the
    Phase 2 radar): Hebrew is one of its 52 "enhanced retrieval" languages, Matryoshka 768–128,
    32k-token input, no query/passage prefix;
  - snowflake-arctic-embed-l-v2.0 (Apache 2.0; added by the owner, 2026-12-09): the same
    XLM-RoBERTa base as bge-m3 (proven on Hebrew; Hebrew is in its 74 listed languages) but with
    Matryoshka (1024, trained for 256), so it can be the default and not only a yardstick; 8k-token
    input; `query: ` prefix on queries only;
  - pplx-embed-v1-0.6b (MIT; added by the owner, 2026-12-09): Perplexity, Feb 2026, on Qwen3-0.6B;
    trained for 1-byte (int8) vectors, which fits the small-index goal; no prefixes; 32k-token input.
    Its 30 training languages aren't listed, so Hebrew is unknown. It runs its own code from the model
    repository (`trust_remote_code`): reviewed at the pinned version (model math only, no file or
    network access) and allowed for that version only;
  - not added: llama-nemotron-embed-1b-v2 (owner, 2026-12-09): the older version of
    Nemotron-3-Embed-1B, same size and slow on CPU, with Meta's Llama license on top of NVIDIA's. It
    lists Hebrew among its 26 languages while Nemotron-3 wasn't evaluated on Hebrew, so it comes back
    if Nemotron-3 is weak on Hebrew in Phase 5;
  - a static model (Model2Vec "potion", multilingual; from the Kensaku review, 2026-12-07): a lookup
    table instead of a neural network, so it embeds many times faster but ignores context. Not a
    default candidate: measured (Recall@10, nDCG@10, chunks/s, size on disk, license; its
    multilingual size checked, not assumed) as the possible fast first pass of Phase 6.
  **Two rounds** (owner, 2026-12-09): a first round on the dev laptop with the test corpus measures
  each model's download size, load time, memory, and speed (chunks per second while indexing, one
  query's time) and drops the ones too slow for a laptop; the quality numbers of that round don't
  decide anything (the English test corpus is too easy). The second round ranks the rest on the
  private corpus (task 11).
  **Round 1 result** (2026-12-09, owner kept the recommended three): e5-small 9.7 chunks/s,
  arctic-embed-l-v2.0 0.87, bge-m3 0.81 go to round 2. Dropped: e5-large-instruct (0.86, as slow as
  arctic and weaker on the test corpus), granite (0.69, weakest), pplx and Qwen3 (~0.45, half
  arctic's speed and no better), Nemotron-3 (0.31, 5 GB of memory) and jina v5 (0.21,
  non-commercial). They can come back in Phase 5 if bge-m3 and arctic are weak on Hebrew. Models
  stored in 16-bit are loaded in 32-bit on the CPU: 16-bit ran up to 10x slower there.
  Recall@10 and nDCG@10 per model, at full, 512 and 256 dimensions for the models that support
  Matryoshka truncation. Leaderboard rankings do not reliably predict Hebrew performance, so the
  decision (ADR-005) is re-checked on Hebrew in Phase 5.
  **One model or two** (text and images): Phase 2 picks the text model and prefers one that also
  embeds images when it scores within a few points of the best; the final call is made in Phase 10 with
  image queries. Either way works: a separate image index is merged by rank.
  **Round 2 result → ADR-005** (2026-12-10, owner): **snowflake-arctic-embed-l-v2.0 is the
  default.** Private corpus, 45 graded queries, nDCG@10: arctic 0.891, bge-m3 0.869, e5-small
  0.790; English questions about Hebrew files 0.995 / 0.852 / 0.336. arctic and bge-m3 are within
  noise; only arctic has Matryoshka. Indexing is ~8x slower than e5-small (tasks 13–14). Tests
  and CI keep e5-small (fast, cached, the baseline's model); bge-m3 stays as the Phase 5 Hebrew
  yardstick. The 256-dimension measurement moves to task 13.
- [x] **Index size** (owner's request, 2026-12-06: keep the index small): measure shorter vectors
  (Matryoshka 256) and 1-byte vectors (int8) in the vector index (exact by default): disk size per GB of text against
  Recall@10 and nDCG@10. Today's size: ~650 MB of vectors per GB of plain text (e5-small, 384 numbers
  at 2 bytes each). Decided together with ADR-005.
  Measured (2026-12-10, `scripts/bench_vector_size.py`, arctic, exact search): int8 costs nothing at
  any length; 512 numbers cost nothing (private corpus nDCG@10 0.891 = full length; test corpus
  0.981 vs 0.974); 256 costs 4 points on the private corpus (0.849) and 2.5 on the test corpus;
  binary costs 3–4 points. Per GB of plain text: 1024 × float16 1,472 MB (today), 512 × int8
  375 MB, 256 × int8 192 MB, 1024 × binary 97 MB.
  **Done (2026-12-10), owner's decision (ADR-011 amendment): 512 numbers × int8 is the default**,
  4× smaller than before (~375 MB of vectors per GB of plain text). `models.dims` (unset: the
  model's default, arctic 512) and `vector_index.precision` (`int8` / `float16`); the exact file is
  format 2 (format 1 still opens). HNSW stays float16: usearch's int8 uses one fixed scale and kept
  only 96.4% of the true top-10 chunks on arctic vectors, below the ≥ 0.99 rule. Checked end to
  end: arctic on the test corpus re-indexed itself and scored nDCG@10 0.981, as measured.
- [x] **Exact search vs HNSW** (owner, 2026-12-07, from the Kensaku review; done first in this
  phase, because an exact index is also the reference HNSW is measured against). Exact search
  compares the query with every vector: always the true top 10, nothing to build, and a file that
  only grows. A first measurement on the dev laptop (synthetic text-like vectors, 384 numbers, one
  query at a time):

  | Chunks | Exact, float32 | Exact, int8 | HNSW (expansion_search 512) |
  |---|---|---|---|
  | 50,000 | 2.3 ms | 2.7 ms | 7–10 ms |
  | 200,000 | 10 ms | 9.4 ms | ~11 ms |
  | 500,000 | 25 ms | 33 ms | not built |
  | 1,000,000 | 45 ms | 71 ms | not built |

  Build an `ExactIndex` behind the `VectorIndex` interface and measure at 50k / 200k / 500k / 1M
  chunks: one query's time alone and while indexing runs (exact search uses every core), RAM and
  disk per chunk, the cost of saving, and HNSW's recall against it on the evaluation set. If the
  numbers hold, the default becomes a flat file below a size threshold and HNSW above it, converted
  once when the index crosses it. Never both at once, so the vectors keep a single copy (ADR-003,
  D1). Decided in the ADR-003 amendment proposed on 2026-12-07.
  **Done (2026-12-09):** on GitHub's Windows machine exact was faster than HNSW below ~250k chunks
  (2.0 vs 8.8 ms at 50k), HNSW took 3–5 s per 1,000 chunks to build, and its recall fell from 0.9995
  to 0.9935 by 500k. Owner's decision (ADR-003 amendment): **exact is the default at every size**,
  HNSW stays an option (`kind: hnsw`), no threshold and no conversion.
- [x] **Long files** (owner, 2026-12-07, from the Kensaku review): today every chunk of every file
  gets a vector, so one 40 MB text log is ~28,000 chunks (~70 minutes of embedding). Kensaku embeds
  at most 48 chunks per file and keeps all the text for keyword search. A hard cap would lose
  meaning search deep inside long documents (page 200 of a book), which is what locators are for.
  So:
  - the count-only scan (see Indexing speed) also reports how much of the text sits in long files,
    and how many chunks a cap of 48 / 100 / 200 per file would save;
  - private-corpus queries aimed deep inside real long files measure the cost;
  - compared: no cap; a cap with the embedded chunks spread through the file; a cap in Economy only;
    keyword search only for low-value long text such as logs;
  - plus a per-file text cap for the keyword index (Kensaku reads at most 4 MB of text per file).

  Decided in an ADR-004 amendment, and per profile in ADR-011 if the caps differ.
  **Decided (owner, 2026-12-11): the first 200 chunks of a file get vectors** (ADR-004 amendment,
  `chunking.max_chunks_per_file`); the rest is stored for keyword search (Phase 3). Files are
  handled smallest first. Not measured before deciding: queries deep inside long files, and
  spreading the embedded chunks through the file (the private corpus has no such queries).
- [x] **Repeatable order:** results with equal scores are ordered by path (today they keep the
  index's order), so two runs of the same evaluation give the same numbers.
- [x] **Duplicate files** (owner's question, decided at the start of this phase): sharing chunks and
  vectors between files with the same content hash changes the database layout, and this phase's model
  switch forces a full re-index anyway, so it is the cheapest moment. Results would list every location.
  **Decided (owner, 2026-12-09): share them** — one copy of the chunks and vectors per content, every
  location listed in the results (**ADR-016**; first written as ADR-006, which ADR-002 already
  reserves for Phase 3's fusion). Built just before the re-index with the chosen model.
  **Built 2026-12-11** (plan approved by the owner the same day): a `contents` table (one row per
  unique content hash) owns the chunks; each file points to its content; a copy is linked without
  being read or embedded; results show one entry per content with its other locations; existing
  indexes are upgraded in place (schema version 2, no re-embedding; the private index gave the
  same numbers after the upgrade). The count-only scan found 546 duplicate files holding 45,516 of
  80,824 chunks.
- [x] **Indexing speed** (owner, 2026-12-06): measure ONNX Runtime with int8 quantization
  (sentence-transformers' `backend="onnx"`) and batch-size tuning: chunks per second against Recall@10
  and nDCG@10. Today: e5-small on PyTorch, ~7 chunks/s at 400 tokens on the dev CPU. ONNX Runtime is
  MIT; import-test it under Smart App Control first. **Target** (owner, 2026-12-06): the first indexing
  of the owner's real folders takes 1–3 hours. A count-only scan first reads the text of those folders
  without running the model, to learn how much text there really is (office files are mostly images
  and formatting); with the measured speed, it decides whether ONNX int8 is required or a bonus. The
  same count feeds Phase 13's size estimates.
  **Count-only scan (2026-12-11, `scripts/scan_text.py`, numbers only):** two of the owner's folders
  (downloads and a documents folder): 1,483 files with text (txt 497, md 447, pdf 388, docx 151), 110 MB of text,
  **80,824 chunks** (~41 MB of vectors); 71 without text, 210 unreadable (checked 2026-12-11:
  compressed binary files named `.txt` inside code projects' `target` build folders, so the
  refusal is correct). Indexing all of
  it would take ~37 h with ONNX int8 on the dev laptop (24-66 h with PyTorch), far over the 1-3 h
  target. But 4 files hold ~62,600 chunks (77%): one 26 MB course dataset copied 3 times (19,357
  chunks each) and an Android build's `mapping.txt` (4,552). Duplicates: 546 files, 45,516 chunks.
  A cap of 48 chunks per file would save 67,637 chunks in 64 files. With duplicates shared and long
  files limited, ~10,000 chunks remain: ~3-5 h on the dev laptop with int8, ~1 h on a newer CPU.
  So the target needs all three: ONNX int8, shared duplicates, and a long-file rule (and possibly
  skipping build-output folders, like `node_modules`).
  **Build folders (owner, 2026-12-11):** folders named `build`, `dist`, `out`, `target`, `bin` or
  `obj` are skipped only inside a code project (next to `package.json`, `build.gradle`,
  `Cargo.toml`, `*.csproj`…; `index.build_folders` and `index.project_files`). In the two folders
  this left out 378 files (7.2 MB), the 210 unreadable ones among them, and kept the owner's own
  folders with those names (10 files, found by a names-only walk).
  **Speed (2026-12-10, `scripts/bench_engines.py`):** arctic-l ONNX int8 vs PyTorch: 1.8x on the dev
  laptop, 3.1x on GitHub's Intel Xeon, 3.7x on its AMD EPYC. arctic-m ONNX int8 is 3.7-8.5x
  faster but fails the quality rule on the private corpus (nDCG@10 0.840 vs 0.891; cross-lingual
  0.880 vs 0.995). arctic-l ONNX int8 passes: nDCG@10 0.888 vs 0.891, cross-lingual 0.993 vs 0.995.
  **Decided (owner, 2026-12-11): ONNX Runtime with int8 is the default engine** (ADR-005
  amendment); PyTorch stays an option. Searches were 3-6x slower on laptops with fast and slow
  cores until idle threads were set to sleep instead of spinning (a library setting, so no per-PC
  thread measurement is needed).
  **Batch size (2026-12-11, dev laptop, arctic-l ONNX int8, best of 3 interleaved rounds):** at
  400 tokens, batches of 4-64 all gave 2.7-3.2 chunks/s, within the laptop's noise; at 100
  tokens, a batch of 1 gave 9.6 chunks/s against 11.5-13.3 for 4-64. **Kept at 32.** Files are
  embedded one at a time, so a small file is a small batch; grouping small files together would
  save only a few percent (their short chunks are cheap), so it isn't built.
  **First real indexing (2026-12-11, dev laptop, all defaults): 47 minutes, under the 1-3 h
  target.** The same two folders: 1,390 files found, 879 embedded (8,407 chunks), 474 copies
  shared, 37 without text, 0 failed; 9 long files capped (19,965 chunks kept for keyword search);
  15 build folders skipped. Index on disk: 52.8 MB database + 4.4 MB vectors for 640 MB of files
  (the database is mostly stored chunk text; Phase 3 measures compressing it). A search takes
  ~6 s from the command line, mostly loading the model.
  **Plan (owner, 2026-12-10), under the "runs on ordinary PCs" rule:** measure first the two
  speedups that help every machine: (a) ONNX Runtime with int8 for arctic-l, and (b)
  snowflake-arctic-embed-m-v2.0 (same family, multilingual, Matryoshka, about a third of arctic-l's
  core math), on the dev laptop and on a CI runner. Pass rule: at most ~0.02 lower nDCG@10 on the
  private corpus (the noise level) and no real drop on the cross-lingual questions. Checked and
  dropped for this hardware rule: BF16 / AMX (server chips only; 16-bit already ran up to 10× slower
  on the dev CPU), unpadding (needs GPU kernels; chunks are filled to ~400 tokens and embedded per
  file, so little padding is left) and arctic-embed-xs (English only). Later, if needed: dropping
  the top layers (measured without fine-tuning), Model2Vec as a fast first pass or Economy mode, a
  GPU or OpenVINO as automatic extras.
- [x] `eval/baseline.json`: baseline metrics on the fixture corpus.

**Tests**
- Unit: metrics against hand calculations, including edge cases (no relevant docs, a single relevant
  doc, tied scores).
- Integration: eval on the fixture returns a valid structure.
- E2E: `deepsearch eval` end to end produces a report.

**CI:** a `quality-gate` job that runs eval on the fixture and fails if nDCG@10 or Recall@10 drop by more
than 2 points against the baseline. The baseline is updated only deliberately, in a separate commit with
an explanation.
**Nightly** (`schedule`): full eval with the production model; the report is saved as an artifact.

**Definition of Done:** baseline report, ADR-005 on the embedding model, quality gate active, `v0.2.0`.
In the Vault: `Metrics.md` with the first table.

---

## Phase 3 — Hybrid search
**Goal:** add lexical (word-based) search, and combine it with semantic search.

**Started 2026-12-12** (owner approved the plan): tasks run in this order: indexing profile,
keyword index, identifiers, names, keyword text cap, lexical search, **private test set growth
before fusion tuning** (a tuned weight needs ~40 graded queries, Bruch et al. 2023), fusion,
snippets and match explanation, chunk text storage (read-from-source built here, last), and the
ablation, reported per query type. Stemming is tested with `snowballstemmer` (BSD-3, pure
Python) and adopted only if it helps.

**Tasks**
- [x] **Indexing profile** (approved by the owner 2026-12-12; from an outside review of
  v0.2.0): a script or flag that measures where indexing time goes, per stage: hash, extract, chunk
  (tokenizer calls), embed, SQLite write, vector index save. Numbers only, run on the owner's two
  real folders and on the CI corpus. Done first, so it is the "before" for this phase; re-run after
  FTS5 lands to measure the keyword index's write cost. It decides whether Phase 6's overlapped
  pipeline and removing the double tokenizing (the chunker counts tokens, the embedder tokenizes
  again) are worth building. Expected from the first real indexing (8,407 chunks at ~3 chunks/s ≈
  the whole 47 minutes): the model is over 90% of the time; the profile confirms or refutes it.
  Plus one cheap check with `scripts/bench_engines.py` (approved by the owner 2026-12-12;
  research 2026-12-12): ONNX Runtime's graph optimization level and a saved optimized
  model, against today's int8 file. No quality risk; kept only if measurably faster.
  **Built 2026-12-12:** `deepsearch index --profile` prints seconds per stage (scan, hash, extract,
  chunk, embed, db_write, vector_save). CI corpus (100 files, 144 chunks, i7-13620H): embedding is
  **94% (e5-small, 33 s) and 98% (arctic-l ONNX int8, 55 s)** of the time; the other six stages
  together are under 6%, so the double tokenizing is ~1-2% and not worth fixing on its own.
  ORT check (3 rounds, 32 chunks of 400 tokens): today's options 2.10 chunks/s, `ORT_ENABLE_ALL`
  2.15, saved optimized graph 2.12 (and 4 s slower to load): inside the noise, so **not adopted**;
  the bench variants (`#all`, `#saved`, `--ort`) stay for re-checks.
  **Real folders, 2026-12-12** (from scratch into a throwaway storage, Arctic ONNX int8, keyword
  and name indexes on): **33 min 23 s**.
  - 600 files embedded (6,331 chunks), 69 copies, 3,913 kept by name only.
  - Embed is 97.7% (3.24 chunks/s). Chunk 1.2%, extract 0.5%, db_write (keyword and name
    indexes included) 0.3%, hash 0.2%, scan 0.1%.
  - The model is the whole cost. Phase 6's overlapped pipeline could save at most ~2%, and
    removing the double tokenizing ~1%. Neither is worth it for speed alone.
- [x] **`text/normalize.py`:** a `Normalizer` interface, applied **symmetrically** — indexed text and
  queries go through the same function. First implementation in `text/english.py`: Unicode NFKC,
  lowercasing, accent folding, and optionally Snowball stemming and stopwords (decided by measurement).
  The analyzer is **swappable per language** (owner, 2026-12-06): it is picked by each chunk's `lang`
  (and the query's), so Phase 5 adds Hebrew as a second implementation without changing callers.
  **Built early (2026-12-11, owner's request to run a Phase 3 task in parallel):** `Normalizer`
  (`normalize`, `terms`) and `get_normalizer(lang)`, English for every language until Phase 5;
  NFKC, casefold and accent folding repeated until stable (idempotent); identifiers joined by
  `- . / _ : '` give the whole form without separators plus the parts (`INV-2024-11` →
  `inv202411 inv 2024 11`), so they survive FTS5's tokenizer. No stemming or stopwords yet.
  Property tests: idempotence, symmetry, no crash, letters and digits only.
- [x] **Numbers and identifiers:** `INV-2024-11` is indexed both as a whole and as parts.
  **Done 2026-12-12:** tested end to end through the keyword index and keyword search (the
  invoice is first; a file with only `2024` and `11` comes after it).
- [x] **File and folder names:** cleaned (`_` and `-` become spaces, camelCase is split) and indexed in
  FTS5 together with the folder path. (In the vector index they are already prepended to the first
  chunk since Phase 1; with EmbeddingGemma 2 they go in its `title:` field.) Files with no extractable
  content (executables, archives) get a name-only entry, and so do files over the size limit and
  OneDrive online-only files (the name comes from the folder listing, so nothing is downloaded;
  online-only folders can't be listed without a download and stay skipped). Files skipped as
  sensitive (Phase 1) get no entry at all. From the Kensaku review (2026-12-07):
  - names also get a **trigram index** (FTS5's `trigram` tokenizer) for typo-tolerant matching of
    parts of names, answered in milliseconds;
  - an exact or prefix name match gets a bonus in the fusion, measured on the `file_name` queries.
  **Done 2026-12-12:** `store/name_index.py` (schema version 5) holds two contentless FTS5 tables:
  the name, extension and two closest folders by word, and the cleaned name in 3-letter pieces.
  `search/by_name.py` scores a file by the share of query words that match a name word: the same
  word, its start, or the same word with one typo (two in long words). Exact name matches get
  +1 and starts-with matches +0.5. Names are a third list (`name`) in lexical and hybrid search.
  The files table gained the `name_only` status. Real index (copy): 3,912 files are kept by name
  only, and the names add 1.8 MB (~0.5 KB per file). Still open for the ablation:
  - RRF uses only the rank, so an exact name match ties with the top keyword match. In the `cv`
    query, `CV-2026.docx` came 2nd.
  - The `file_name` queries decide `name_weight` and the fusion.
- [x] **FTS5:** `chunks_fts(norm_text)` with `unicode61 remove_diacritics 2`, and symmetric query
  normalization (each word becomes an OR of its variants). Each file's text is cut at the per-file
  text cap decided in Phase 2.
  **Done 2026-12-12:** `store/keywords.py`, schema version 4: a contentless table of the
  normalized words (`terms`), written in each file's transaction; the analyzer version is
  stored, so a new normalizer rebuilds it. Real index (copy): upgrade 33 s, ~2.5 ms per
  query. The text cap is 4 MB per file (owner, 2026-12-12). With the cap and `deepsearch
  compact`, the real index went from 69.4 MB to **21.0 MB**, keyword index included (52.8 MB
  before it existed).
- [x] **Lexical search:** BM25 over the top 200 chunks, aggregated per file.
  **Done 2026-12-12:** `search/lexical.py`; the best-chunk-per-file rule moved to
  `search/results.py`, shared with meaning search. `deepsearch search --mode lexical` needs
  no model (the ~6 s model load is skipped).
- [x] **Fusion** (`search/fusion.py`) behind one interface, with three implementations:
  - RRF (k=60).
  - Per-category z-score, with the max of the semantic score and a lexical bonus (idea inspired by Mesa).
  - Linear weighted combination, as a baseline.
  - Starting weights: BM25 at ~15% of the hybrid score (what the MAFAT Hebrew retrieval winner used,
    with z-score normalization). The final weights are tuned on the eval set.
  **Done 2026-12-12:** `RRF`, `ZScore` and `Linear` behind a `Fusion` protocol, plus
  `search/hybrid.py` and the `search:` config section (`mode`, `fusion`, `lexical_weight`
  0.15, `depth` 50; `deepsearch search --mode`). The z-score method is a weighted sum of
  per-list z-scores; Mesa's per-*category* version (max of the semantic score plus a lexical
  bonus) only matters once there are file categories (images, Phase 11) and is not built.
  Default mode stays `semantic` until the ablation. Eval reports record the search, and the
  pool now includes keyword search (`words`), so files only it finds get graded.
- [x] **Snippets:** ~250 characters around the match, with highlighting that uses the same normalization.
  **Done 2026-12-12:** `text/snippets.py`: the window with the most different query words,
  each word compared through the index's normalizer (`Café` for `cafe`, `INV-2024-11` for
  `inv 2024`); the CLI shows the matches in bold yellow. A property test checks that marks
  land only on matching words and snippets stay within the limit.
- [x] **Chunk text storage** (owner's request, 2026-12-06: keep the index small): the stored chunk text
  is the biggest part of the index (~1.1 GB per GB of plain text). Build three implementations behind
  one chunk-text storage interface, which Phase 13's storage profiles choose from (ADR-011):
  - stored as is;
  - compressed: zlib first (built into Python 3.12); zstd needs a new library until Python 3.14, and
    short chunks compress poorly without a shared dictionary, so it's adopted only if measured worth
    it;
  - not stored: a contentless FTS5 table, with the text read from the source file. It stores the
    reader's version and checks size + mtime before using the stored offsets.

  Measure size against speed for each, **and the keyword index's own size**. Recorded in an ADR.
  **Done 2026-12-12 (ADR-018):**
  - `store/chunk_text.py` has two implementations, as is and zlib. zlib is the default
    (`storage.chunk_text`, schema version 6). Each row says how it is stored (`text` or
    `text_zlib`), so changing the setting needs no migration: the next index run repacks.
  - Size breakdown on a copy of the real index (22.8 MB): chunk text 14.3 MB, keyword index
    5.8 MB, name index 0.6 MB, other 2.1 MB; vectors 3.3 MB in their own file.
  - zlib: **22.8 -> 14.9 MB**. Chunk text went from ~1.3 to ~0.6 GB per GB of plain text.
    Repacking 9k chunks took 1.3 s; reading 10 snippets, 0.39 ms with either.
  - **Owner, 2026-12-12: "not stored, read from the source" moves to Phase 13** (Economy
    profile). It would save only the other ~6 MB here, and it breaks snippets of moved or edited
    files and downloads OneDrive online-only files.
  Additions (approved by the owner 2026-12-12; from an outside review of v0.2.0):
  - **Size breakdown** reported per part: chunk text, vectors, keyword index, other SQLite
    overhead. First reading (2026-12-12, owner's real index, read-only): 52.8 MB database, of
    which 35.7 MB (68%) is chunk text, and 28.3 MB of that (79%) is the keyword-only text of
    long files past the 200-chunk cap; vectors 3.3 MB. So the per-file keyword text cap is the
    biggest size lever.
  - **Per-file text cap: 4 MB (owner, 2026-12-12; built).** One content (a course dataset, 3
    copies) held 28.6 MB, 80% of all stored text; every other file is under 0.3 MB. Measured
    options: a 1/2/4/8 MB cap cuts that one file and drops 27.6/26.6/24.6/20.6 MB.
    `chunking.max_text_mb_per_file` (default 4, `null` = no cap) keeps the chunks that start
    before the mark, so a cut file holds at least its cap and a later change of the cap re-reads
    only the files it affects (`meta.text_max_mb_per_file`). Expected on the real index: about
    68 MB → 30 MB after the next `index` and a VACUUM.
  - **Text without overlap:** overlap is 7.2% of the stored text on the real index (0-1% on the
    fixture). Chunks store no character offsets today (locators are page / paragraph / line), so
    rebuilding the overlap needs new columns; measured, low priority.
  - **The keyword index never holds a second copy:** it indexes the *normalized* text, which
    differs from the stored text, and it can't read compressed text, so external-content tables
    don't fit. A contentless FTS5 table (`content=''`, `contentless_delete=1`, SQLite ≥ 3.43;
    Python's is 3.45.3) is used with every storage option. FTS5's built-in `snippet()` then
    can't work, so snippets come from the stored (or source) text with the same normalizer.
- [x] **Private test set toward 100 queries** (moved from Phase 2, owner, 2026-12-12): more of the
  owner's real questions, especially exact words, identifiers and file names, which keyword
  search should win; graded by pooling as before.
  **Done 2026-12-12: 100 queries.**
  - The corpus gained 24 files that are found by name only (pictures, zips, slides, sheets,
    notebooks, an installer), with 8 name questions (owner, 2026-12-12).
  - 44 more questions were drafted by Claude from the files (14 keyword, 10 identifier,
    8 file name, 8 paraphrase, 4 with no answer) and approved by the owner as written.
  - `eval pool` now also pools name search. 4 methods (e5-small, Arctic ONNX, words, name)
    gave 1,103 files to grade; Claude graded them and checked a sample.
  - The set: 31 paraphrase, 25 keyword, 20 file name, 13 identifier, 7 no answer, 4
    cross-lingual.
  - Scores on the 100 can't be compared directly with the 48-query baseline: the ablation
    re-runs every method.
- [x] **Match explanation** per result: `words`, `meaning` or `both`.
  **Done 2026-12-12:** `FileHit.matched_by`, filled by the fusion; hybrid results show
  `meaning`, `words` or `meaning + words`.
- [x] **Ablation:** semantic only, BM25 only, BM25 without stemming, BM25 with and without stopwords
  (owner, 2026-12-06: measured on nDCG@10 **and** the keyword index's size; the list is per language,
  and semantic search always keeps every word), hybrid with RRF, hybrid with z-score, and file names
  prepended to the first chunk vs. every chunk. The decisions are recorded in ADR-006.
  **Done 2026-12-12 (search modes and fusions):** 10 variants on the private set (100 queries,
  Arctic ONNX), sharing one index (`deepsearch eval --index`, `eval/configs/ablation/`).
  - Owner, 2026-12-12: the default is **hybrid, min-max fusion, keywords and names weighted 0.3**,
    with nDCG@10 **0.857** (meaning only 0.733, keywords only 0.684, RRF 0.850).
  - The run found and fixed a fusion bug: files without text were marked down by lists that can't
    hold them (0.744 -> 0.852).
  - CI baseline (e5-small): 0.946 -> 0.961.
  - Details in ADR-006.
  - Moved to Phase 5 (owner, 2026-12-12): BM25 with stemming or stopwords (the analyzer has
    neither yet), and file names in every chunk vs. the first.

**Tests**
- Unit + **property-based (hypothesis)** for normalization: idempotence (`norm(norm(x)) == norm(x)`),
  symmetry (index and query paths produce the same tokens), no crash on random Unicode.
- Unit: known English cases (case-insensitive, "café" finds "cafe", stemming if enabled), identifiers,
  numbers.
- Unit: every fusion method on small examples with a known result.
- E2E: queries that succeed only thanks to BM25 (an exact identifier) and only thanks to semantics
  (a paraphrase). Both must appear in the top 3.

**CI:** update the quality-gate baseline, in a separate commit, after the improvement is proven.

**Definition of Done:** a measured improvement over Phase 2, an ablation table in the Vault and README,
`v0.3.0`.
**🎯 Milestone:** from here the project can go on the CV.

---

## Phase 4 — Desktop app + local service
**Goal:** a minimal desktop search window (owner, 2026-12-06), in the style of the Claude desktop
app's quick-entry box: a global keyboard shortcut opens a small floating search box, results appear
under it as you type, and Enter opens the file at the right page. Everything else stays minimal.

**Owner's decisions at the start (2026-12-12):**
- Plan and order approved. New dependencies: fastapi, uvicorn, jinja2, pywebview (with its MIT
  parts), and htmx 2.x vendored. For tests only: playwright, pytest-playwright and httpx.
  (pytest-playwright was left out at task 8: it pulls in text-unidecode, offered under the GPL,
  which the license check refuses. Our own fixtures in `tests/e2e_ui/conftest.py` replace it.)
- The global shortcut is **Ctrl+Shift+Space**, configurable. Ctrl+Alt+Space is already taken on
  the owner's PC.
- The index and config move to a **per-user folder**.
- Targets: a warm search through the service at p50 ≤ 100 ms; shortcut to visible window under
  300 ms.
- Window technology: **pywebview** (owner: "ok do pywebview", ADR-015). It passed the Smart App
  Control test (first start 7.4 s, then 1.2 s), so the app runs in the tray with the window
  created once and hidden.

**Progress:** tasks 1-3 of the approved plan are done (per-user folder, ADR-020; local service,
ADR-019; on 2026-12-13, `deepsearch search` uses a running service on the same index: the command
takes 1.9 s instead of 16 s, and `--no-service` skips it). Task 4, the search page, is done
(2026-12-13). Task 5, the desktop app (window, tray, Ctrl+Shift+Space), is done (2026-12-13),
with a cream restyle and "Show in folder" asked for by the owner. Task 6 (settings, folders,
background index run) is done (2026-12-13), and so is task 7 (`purge`, `doctor`, crash log;
2026-12-13), with a desktop icon and a start banner asked for by the owner. Task 8 is done
(2026-12-13): Playwright tests of the page, the CI `e2e-ui` job, a Windows smoke test, and every
API flow over a real socket. **Phase 4 is closed: v0.4.0, 2026-12-13.**

**Tasks**
- [x] **Desktop window:** the technology is chosen at the start of this phase (ADR-015). First
  candidate: pywebview (BSD-3-Clause), which shows our own HTML UI in Windows' built-in WebView2, so
  the same pages are tested with Playwright. Alternatives: Tauri (needs a Rust toolchain), Electron
  (heavy), Qt (LGPL, against the policy). Global shortcut and tray icon through the Windows API if
  possible, without new dependencies. Import-test under Smart App Control first.
  **Done 2026-12-13 (ADR-015 amendment):** `deepsearch app` runs the service, the model and the
  window in one process. The window is made once and hidden; Ctrl+Shift+Space (`desktop.hotkey`)
  or the tray icon shows it. **Measured: 2.6-10.8 ms from the shortcut to a visible, focused
  window** (target < 300 ms). It hides on Esc, a click elsewhere and after opening a file; no
  taskbar button; one app at a time. Tray and shortcut use the Windows API through ctypes, no
  new library. Also (owner, 2026-12-13): a cream, Claude-like look for the page, and **Show in
  folder** on every result (Ctrl+Enter).
  **Added after the release (owner):** a taskbar button with DeepSearch's own logo (2026-12-13,
  ADR-022; Esc then minimizes, Settings can make it tray-only again), and **minimize and full
  screen buttons** at the top right of the search bar (2026-12-14; full screen also F11, covers
  the whole screen and survives hide/show).
- [x] **Local service** (FastAPI), which the window talks to:
  ```
  POST /api/search        {query, filters?, top?, rerank?} → results[]
  GET  /api/files/{id}    → metadata
  GET  /api/files/{id}/preview?locator=  → highlighted excerpt
  GET  /api/files/{id}/open → open in the default app (local only)
  POST /api/folders       {path}
  GET  /api/status        → progress, errors, file count
  GET  /healthz
  ```
  **Progress 2026-12-12 (`3a4cce6`, ADR-019):** `deepsearch serve` with `/api/search` (and a
  type filter), `/api/files/{id}`, `/preview` (by the result's `chunk_id`; the stored text), `/open`
  (a POST), `/api/status` (counts) and `/healthz`. Left for task 6: `POST /api/folders` and
  indexing progress in `/api/status`. `rerank` waits for Phase 8.
  **Task 6 (2026-12-13):** `GET/POST /api/folders` (and remove, exclude, include), `POST
  /api/index`, `/api/index/stop`, `DELETE /api/index`; `/api/status` has the run's progress.
  Done; `rerank` moves to Phase 8 (rerankers), as planned.
- [x] Pydantic models for every request and response, automatic OpenAPI (`api/schemas.py`;
  served at `/api/openapi.json`, behind the token).
- [x] **Local security:** listen on `127.0.0.1` only, CORS closed, a secret token created at every
  start that each request must carry, and a check of the `Host` header: any website you visit can send
  requests to a server on your own computer. Every file path is checked to be inside the indexed
  folders (path traversal protection).
  **Done 2026-12-12 (ADR-019):** Host and Origin checks, and a per-start token in a header or
  cookie. Files are named by id, never by path, and opened only inside `index.roots`. Opening a
  file is a POST. Request lines aren't logged.
- [x] **UI** (Jinja2 + HTMX, shown in the window): search box, results with snippet, match reason,
  location and filters; keyboard-first (arrows, Enter, Esc). `dir="auto"` on all user text from the
  start (free now, and ready for Hebrew in Phase 5). Name matches (Phase 3's trigram index) appear
  at once in their own section while the meaning search follows; they don't push content matches
  out of the list (from the Kensaku review, 2026-12-07). Previews are built from the stored text,
  never by opening the file, so a preview can't download an online-only OneDrive file.
  **Done 2026-12-13:** `ui/pages.py`, templates and vendored HTMX 2.0.11. Names section (no
  model) first, then the best matches without the files already shown; preview pane; type filter;
  arrows, Enter, Esc; light and dark. Every page needs the token (cookie) and runs under a strict
  CSP (ADR-019 amendment). Hebrew folder paths are isolated per folder so they keep their order.
- [x] **Minimal settings:** indexed folders, excluded folders (owner's privacy question), and "Delete
  the index".
  **Done 2026-12-13:** a Settings panel in the window and on the page (the gear; it opens by
  itself on a first run). Folders to search (paste, or Browse... in the app), folders to skip
  (`index.exclude_folders`), Update and Stop, Delete index (asks first). Saved to `config.yaml`
  with a `.bak` copy. Indexing runs in the background inside the service (its own thread and
  database connection), and a lock file keeps two runs off one index. Progress in the footer and
  in `/api/status`.
- [x] `deepsearch purge`: deletes everything the index created (database, vector index, thumbnails,
  caches), never the user's files. Downloaded models are kept (they take minutes to download
  again) unless asked with `--models`.
  **Done 2026-12-13:** deletes the index files, the crash log and a stale `service.json`;
  `config.yaml` and the desktop icon stay (owner's choice). Lists what goes with sizes and asks
  (`--yes` skips). Refuses while the app, the service or an indexing run uses the index.
  `--models` deletes only the registry's models from the shared Hugging Face cache.
- [x] `deepsearch doctor` (from the Kensaku review, 2026-12-07): checks the config, that the model is
  downloaded, that SQLite has FTS5, the database's own check (`PRAGMA integrity_check`), that the
  database and the vector index agree (a read-only version of the repair at the start of each run),
  and free disk space. Plus a **crash log**: a local file with the error trace only, never file
  contents or query text (tested).
  **Done 2026-12-13:** `cli/doctor.py`, ~2 s on the owner's index. `crash.log` (`core/crash_log.py`)
  for `app` and `serve`: crashes on any thread and logged errors, 1 MB cap. An entry has the
  message template, the error type and where it happened; the error's message is left out, since
  it can hold a file name (owner's decision).
- [x] **Desktop icon and start banner** (owner, 2026-12-13): `deepsearch desktop-icon` puts an
  icon on the Desktop and in the Start menu (`pythonw`, no console; made through `IShellLinkW`,
  because `WScript.Shell` fails on paths outside the PC's code page). Starting the app again opens
  its window. A Windows notification says it runs (`desktop.start_banner`).
- [x] `deepsearch serve [--port]`: a long-running local service that loads the models once and keeps
  them in memory (a cold start is ~12 s: ~9 s to import torch + ~3 s to load the model). The UI sends
  queries to it, and so does `deepsearch search` when the service is running (owner, 2026-12-06); if it
  isn't, the CLI loads the model itself.
  Update (approved by the owner at the Phase 4 start, 2026-12-12): with ONNX Runtime as the
  default engine, a cold search from the command line takes ~6 s (mostly loading the model) and a
  warm query ~26 ms. **Acceptance criterion:** the model is loaded once per service start, and a
  warm search over localhost is measured end to end (p50 and p95), with a target p50 ≤ 100 ms.
  **Measured 2026-12-12** (`deepsearch serve`, Arctic ONNX int8, a copy of the private test index,
  the 100 private questions over localhost): first search 97 ms, then **p50 60.5 ms, p95 94.6 ms**
  end to end; inside the service p50 58.5 ms, so HTTP adds ~2 ms. Target met. The CLI uses a
  running service on the same index (2026-12-13): `deepsearch search` takes 1.9 s instead of 16 s,
  most of it Python starting.
- [x] **Where the index lives** (owner, 2026-12-08): today the index is in `data/` under the folder
  the commands run from, so running `deepsearch` from another folder finds no index, or starts a
  second one. The default moves to a per-user folder (`%LOCALAPPDATA%\DeepSearch` on Windows,
  `$XDG_DATA_HOME/deepsearch` or `~/.local/share/deepsearch` elsewhere); `storage:` in
  `config.yaml` still overrides it. An index found in the old `data/` place is reported, never
  deleted, and moved only if the user agrees. Where `config.yaml` is looked for is decided in the
  same task, because the service and the desktop window don't start from the project folder.
  **Done 2026-12-12 (ADR-020):**
  - `core/paths.py` holds the per-user folder; `$DEEPSEARCH_HOME` overrides it.
  - `config.yaml` is looked for: `--config`, `$DEEPSEARCH_CONFIG`, `./config.yaml`, then the
    per-user folder. A relative `storage:` path counts from its config file's folder.
  - An old `data/` index gets a hint; `deepsearch move-index` moves it (WAL folded in first, never
    over another index).
  - Every test runs with its own per-user folder (`tests/conftest.py`), so no test can touch a
    real index.

**Tests**
- Unit: schema validation, path traversal protection, the token and `Host` checks.
- Integration: `TestClient` for every endpoint, with and without the token.
- **E2E (Playwright):** open the page, search, correct first result, highlighted snippet, clicking a
  result opens the preview, and filtering by type. Done: `tests/e2e_ui/test_search_page.py`, 9 tests.
- E2E API: a real server running in the background, with httpx against every flow. Done:
  `tests/e2e/test_api_flows.py`.
- Windows smoke test: the desktop window starts and the shortcut is registered. Done:
  `tests/e2e/test_desktop_smoke.py` (runs in the `check (windows-latest)` job).

**CI:** an `e2e-ui` job that installs Playwright browsers and saves screenshots and traces as artifacts
when a test fails. Done (Linux only, owner's choice; the browser is cached).

**Definition of Done:** a full demo in the desktop window, Playwright green, `v0.4.0`, and a screenshot
in the README.

---

## Phase 5 — Hebrew + cross-lingual search
**Goal:** everything from Phases 1–4 works in Hebrew and on mixed Hebrew/English text, and a query in one
language finds documents in the other.

**Owner's decisions at the start (2026-12-13):**
- **Build the options in and let measurements choose** (owner: "built in various options and see
  what functions the best"). Each Hebrew text-processing choice is a setting, and the ablation
  picks the default.
- **Hebrew prefixes:** build both (A) our own light prefix rules and (B) a model that finds the
  base word (DictaBERT-lex or Shoshan, after checking the licence: CC BY 4.0 vs the paper's CC
  BY-SA note), and measure A against B (plus letter trigrams as a reference).
- **Embedding model:** measure first; keep Arctic-l unless it clearly loses on Hebrew.
- **Hebrew questions:** 20 Hebrew + 8 cross-lingual in the public fixtures; 40+ written by the
  owner about the private corpus (`eval/private/`); the public Kol-Zchut set for volume.
- **Mixed text:** each word gets the cleaning of its own script.
- **New dependencies approved:** `hypothesis` (tests, MPL-2.0; after an import test under Smart App
  Control), `charset-normalizer` (MIT) only if a plain UTF-8-else-cp1255 rule isn't enough, and
  the option-B model. Not used: HebMorph (AGPL), `python-bidi` (LGPL), stanza (heavy).
- Research radar: vault `Research Radar.md`, 2026-12-13.

**Tasks**
- [x] **Hebrew fixtures:** `tests/fixtures/corpus/he/` and `mixed/` — synthetic documents (TXT, MD, DOCX,
  PDF) with niqqud, prefixes, final letters, geresh/gershayim, maqaf and numbers; one windows-1255 TXT;
  one PDF with reversed Hebrew. Written from scratch. Done 2026-12-13: 22 Hebrew + 6 mixed files;
  Hebrew PDFs drawn with Noto Sans Hebrew (OFL 1.1, `tests/fixtures/fonts/`); the 28 fixture
  questions (`eval/queries/fixture-he.jsonl`, run on `tests/fixtures/corpus/` so answers can be in
  `en/`, `he/` or `mixed/`). "Before" numbers (arctic-l ONNX int8): nDCG@10 0.834, cross-lingual
  0.594, keyword 0.800 (niqqud miss); e5-small 0.754, cross-lingual 0.227.
- [x] **Extraction:** windows-1255 detection for TXT/MD, and detection and repair of reversed Hebrew text
  in PDFs. Done 2026-12-14. windows-1255 already worked (Phase 1's `charset-normalizer` + tie-break);
  now tested on the fixture. Reversed PDFs: `text/reversed_hebrew.py` reads the final letters
  (ם ן ץ ף ך start a word only in reversed text; מ נ צ פ כ end one only there; acronyms with
  geresh/gershayim skipped), decides per line, else per page, and turns the line back with its
  English words and numbers kept in order. Owner's PDFs: 273 of 2,033 Hebrew pages (32 files) were
  reversed; reversed signs 9,139 → 250; 2 of 2,569 changed lines look worse (split-letter
  fragments). Fixture-he nDCG@10 0.862 → 0.890, cross-lingual 0.640 → 0.729. Existing indexes
  get it after `deepsearch purge` + `deepsearch index` (unchanged files are skipped otherwise).
  Not done: in PDFs stored in reading order, PDFium misplaces commas and dashes next to numbers
  (`הזית ,12`); words are still found, so only measured later if snippets need it.
- [x] **Per-chunk language detection** (`text/lang.py`): ratio of Hebrew to Latin letters, with values
  `he`, `en` or `mixed`. Fills the `lang` columns. Done 2026-12-13: Hebrew share ≥ 0.8 → he, ≤ 0.2 →
  en, else mixed; no letters → en. A copy of a stored file takes that file's language. Search doesn't
  read it (keyword search goes by each word's script); existing rows change when a file is re-indexed.
- [x] **`text/hebrew.py`** — a `HebrewNormalizer` behind the Phase 3 `Normalizer` interface (done
  2026-12-13 as option A, `search.hebrew_prefixes: rules`, the default; `none` for the ablation.
  Fixture-he nDCG@10 0.834 → 0.862, R@10 0.962 → 1.000; private English set unchanged at 0.874;
  keyword index +11%, 2.84 → 3.14 MB on 472 files. Option B, `model` (DictaBERT-lex lemmas), built
  and measured on 64 private Hebrew questions checked by the owner: none 0.712, A 0.733, B 0.744
  nDCG@10 (noise-level gap); B costs 740 MB, 2x query time and ~6.5 min to rebuild the keyword
  index on 472 files. **Owner's decision 2026-12-14: A stays the default, B an option (ADR-007).**):
  - Strip niqqud and cantillation marks (U+0591–U+05C7). SQLite's `remove_diacritics` does **not** do
    this (see the Phase 0 characterization test in `tests/unit/test_sqlite_fts5.py`).
  - Normalize final letters, Hebrew maqaf, geresh and gershayim.
  - **Prefix splitting:** ו/ה/ב/כ/ל/מ/ש and combinations of up to 3 letters, as long as at least 2
    letters remain. All variants go into the index.
  - An exception list for words whose "prefix" is part of the root (e.g. "משה", "בית"), extended
    based on measurement.
- [x] **Mixed text:** handle mixed Hebrew/English text such as "דוח Q3 של INV-2024-11". Owner's
  decision (2026-12-13): per word, by script. One normalizer serves every chunk and query, so a
  wrong or missing language tag can't make the two sides disagree.
- [x] **Evaluation:** 20 Hebrew and 8 cross-lingual fixture queries; Hebrew queries in the private
  corpus; all metrics broken down by language. Re-run the embedding model comparison on Hebrew; if the
  ADR-005 choice changes, record it in a new ADR. (Nemotron's Hebrew lead was measured on its 8B
  model; Hebrew is not among the 1B model's evaluated languages, so measure, don't assume.)
  The small, fast candidates moved to Phase 9's fast-indexing choice (owner, 2026-12-14, from the
  external review).
  Done 2026-12-15: reports break every metric down by language and query type; 64 private Hebrew
  questions (owner-checked). bge-m3 against arctic on three sets: Kol-Zchut a tie; fixture-he
  0.931 vs 0.890; the owner's files 0.753 vs 0.730, may be noise. The choice doesn't change, so
  no new ADR: an amendment to ADR-005 records it. Known weakness: cross-language questions, where
  bge-m3 gains about +0.14 on both sets that have them (input for Phase 7).
- [x] **Public Hebrew benchmark (Kol-Zchut, owner's decision 2026-12-05):** the NNLP-IL / Webiks
  Hebrew retrieval set — about 2,950 human-written questions over about 24k Kol-Zchut paragraphs —
  so the Hebrew numbers can be compared with published results (NDCG@20; the published
  multilingual-e5-base baseline is 0.397) and rest on thousands of queries, not dozens.
  - The questions are CC BY 4.0, but the paragraphs are **CC BY-NC-SA 2.5**: evaluation only. A
    script downloads them into `data/benchmarks/` (git-ignored); they are never committed or shipped.
    Recorded in `THIRD_PARTY.md`; re-check the license if DeepSearch ever becomes a product.
  - Embedding ~24k paragraphs on CPU is slow, so on GitHub it runs when started by hand and before
    each release (`/phase-done`), never on push and not at night (owner, 2026-12-14):
    `.github/workflows/kolzchut.yml`. The index is cached under a name made from the model, its
    version, the engine and ONNX file, the vector size and the chunk settings. GitHub deletes
    caches not used for 7 days, so a run before a release usually indexes again; a run that is out
    of time saves its index and the next one goes on from there.
    **First run 2026-12-14: it fits.** 4 h 32 min of the 6-hour limit, 4 h 27 min of it indexing
    and scoring hybrid search; the index (50 MB) was saved. NDCG@20 hybrid 0.342, meaning only
    0.340 (without repeated paragraphs 0.347 and 0.344), against 0.340 and 0.340 on the owner's
    laptop: differences of about 0.002 come from the machine, not from a change.
  - One domain (civil-rights web text): it complements the private corpus, it doesn't replace it.
  - **Code ready 2026-12-14:** `scripts/kolzchut.py` downloads the two files (Google
    Drive, linked from the NNLP-IL repositories) and writes one text file per paragraph
    (`corpus/<page>/<row>.txt`) and `queries.jsonl`: 2,949 questions, each answer found by its
    page *and* text (~1,000 texts repeat on many pages); 2 of 3,890 question rows have no
    paragraph. `deepsearch eval` now also reports nDCG@20 (top 20 fetched; the @10 numbers are
    unchanged). Config `eval/configs/kolzchut-arctic-onnx-int8.yaml` (name search off: the file
    names are made up), and `...-semantic.yaml` for meaning-only search, like the published
    numbers (reuses the index).
  - **First full run 2026-12-14** (arctic-l int8, 512-dim vectors, 2,949 questions, 24,486
    paragraphs; indexing 2 h 43 min on the owner's laptop):

    | Search | NDCG@20 | Recall@1 | Recall@5 | Recall@10 | page NDCG@20 | bpref@20 |
    |---|---|---|---|---|---|---|
    | Meaning only | 0.340 | 0.161 | 0.376 | 0.475 | 0.507 | 0.171 |
    | Hybrid (shipped) | 0.340 | 0.162 | 0.377 | 0.477 | 0.506 | 0.172 |

    Published, meaning only (github.com/odedia/hebrew-embedding-benchmark, 21,142 paragraphs after
    removing repeated texts): Nemotron-3-Embed-8B 0.465, Qwen3-Embedding-8B 0.371,
    nomic-embed-text-v2-moe 0.333 NDCG@20 (Recall@1 0.247 / 0.178 / 0.157). The 0.397 for
    multilingual-e5-base comes from a setup that isn't documented, so it isn't a like-for-like
    comparison. Keyword search adds nothing here: the questions are reworded, not quoted.
    bpref is computed with every unmarked paragraph counted as wrong (the set marks only answers),
    so it is close to Recall@1; nobody publishes it for this set.
  - **Without repeated paragraphs (2026-12-14):** `scripts/kolzchut.py --unique <report>` scores a
    finished run as if each text were there once (21,150 paragraphs; the published numbers have
    21,142), without searching again: copies already share one result (ADR-016). NDCG@20: hybrid
    0.345, meaning only 0.345.
  - **Made-up names in the vectors, checked (2026-12-14):** a paragraph's file name
    (`04149 (20682)`) is embedded in front of its text. Leaving it out showed no gain: on 100
    questions and 1,000 paragraphs, hybrid NDCG@20 0.734 -> 0.724 [-0.030, +0.009]. Kept as it is.
  - **1,024 numbers per vector against 512 (2026-12-14):** the same run with full-length vectors
    (`eval/configs/kolzchut-arctic-onnx-int8-1024.yaml`; indexing about 2 h 25 min). NDCG@20:
    hybrid 0.340 -> 0.344, +0.004 [+0.001, +0.007]; meaning only 0.340 -> 0.347, +0.008
    [+0.004, +0.011]. The gain is real but very small, and hybrid's nDCG@10, Recall@5 and
    Recall@10 don't change measurably. The vector file doubles (17.4 -> 34.5 MB here; 375 -> 742 MB
    per GB of plain text, ADR-011). The default stays 512.
  - **256 numbers per vector (2026-12-15, owner's question):** `scripts/bench_vector_size.py`
    shortens the vectors of the 1,024 index, so nothing is indexed again (meaning only, questions
    embedded by PyTorch, nDCG@10). Kol-Zchut: 1,024 0.324, 512 0.317, 256 0.317, a tie with 512
    at half the size (192 MB per GB). The owner's files disagree: 512 -> 256 loses 0.744 -> 0.715
    on 60 Hebrew questions (Recall@10 0.860 -> 0.818) and 0.733 -> 0.716 on 93 English ones,
    like Phase 2's -2.5 to -4 points. The default stays 512; 256 stays the Economy size (ADR-011).
  - **bge-m3 against arctic (2026-12-15):** the model proven on Hebrew, through its only ONNX file
    (32-bit; `eval/configs/kolzchut-bge-m3-onnx.yaml`), 1,024 numbers. Indexing 5 h 37 min, about
    2.3x arctic int8. NDCG@20: hybrid 0.340 (arctic 512: 0.340, -0.001 [-0.008, +0.006]; arctic
    1,024: 0.344, -0.005 [-0.012, +0.002]), meaning only 0.341 (arctic 512: 0.340, +0.002
    [-0.006, +0.009]). A tie with arctic at half its vector size; slower to index and to search
    (p50 125 ms against 96). Arctic stays the default (ADR-005).
- [x] **UI:** RTL checks for Hebrew and mixed results and snippets. Done 2026-12-14, checked on
  screenshots of Hebrew and mixed searches: snippets, passages and marks read right to left.
  Fixed: Hebrew file names showed their extension first (`docx.אישור-מילואים`), now left to
  right like File Explorer with the Hebrew part isolated; snippets and passages take the
  direction of most of their letters (`text/lang.py` `direction`), not the first letter, which
  `dir="auto"` uses; "No files match" no longer shows when the only match is listed under Names;
  long paths in the preview fill their lines. Browser tests now search the Hebrew and mixed
  fixtures too (`tests/e2e_ui/test_hebrew_page.py`).
- [x] **CLI:** correct output on Windows consoles that use the Hebrew code page (cp1255). Done:
  output into a pipe or a file is UTF-8 (`_utf8_output`, Phase 4, tested). Checked 2026-12-14
  with screenshots on Windows 11: the classic console and Windows Terminal both show Hebrew right
  to left by themselves, so the CLI prints text as is. Turning lines for display was built,
  showed doubled reversal on screen, and was dropped (owner: the app is the target, not the
  terminal).
- [x] **Ablation:** Hebrew BM25 with and without prefix splitting (done: ADR-007); each fusion
  method on Hebrew queries (done: ADR-006 amendment). Character 3-grams moved to
  Future additions (owner, 2026-12-14, from the external review): the trigram index is large.
  Done 2026-12-14: min-max with weight 0.3 stays the default. RRF is clearly worse in Hebrew
  (Kol-Zchut NDCG@20 0.290 against 0.340). Weight 0.15 gains 0.004 on Kol-Zchut but loses codes;
  z-score loses file names. Cross-language questions do better with less keyword weight: input
  for Phase 7's query routing.
- [x] **Paired bootstrap in `deepsearch eval compare`** (owner, 2026-12-14, from the external review): for
  every metric difference, a 95% confidence interval from resampling the queries (paired, same queries in both runs), and a
  note when the interval includes 0. Acceptance: unit tests on a synthetic pair of runs with a
  known difference; the Phase 5 decisions (ADR-007) re-checked with it.
  Done 2026-12-14: every change in `eval compare` shows `[low, high]` and "may be noise" when the
  range includes 0 (10,000 draws, fixed seed; 2.3 s on 2,949 questions); nDCG@20 joins the
  compared metrics. ADR-007 re-checked: on the small Hebrew sets no prefix gap is provable; on
  Kol-Zchut, prefix rules give keyword search +0.020 nDCG@10 [+0.014, +0.027] and hybrid +0.004
  [+0.000, +0.007], so the decision stands. Kol-Zchut hybrid vs meaning-only: +0.002, noise.
- [x] **Docs accuracy pass** (owner, 2026-12-14, from the external review): README, ROADMAP and CHANGELOG
  agree. Known mismatches: README says Hebrew search "arrives in Phase 5" although Hebrew keyword
  search and the reversed-PDF fix already work; the Stack line says Playwright is "planned" although
  `tests/e2e_ui/` exists; the README phase table showed Phase 5 as not started while ROADMAP said
  in progress (fixed in the reorder); Phase 3 has no version link in ROADMAP. Each feature is
  labelled done / partial / planned.
  Done 2026-12-14: all of the above fixed. README has a feature status table, the Phase 5 numbers
  so far, and a caption that says which part of the concept image works. Also found and fixed:
  the Stack here still named PyTorch as the model engine (ONNX Runtime since v0.2.0). File paths,
  links, question counts and release versions were checked against the repository.

**Tests**
- Unit + **property-based (hypothesis)** for Hebrew normalization: idempotence, niqqud robustness
  (`norm(with niqqud) == norm(without)`), no crash on random Unicode.
- Unit: known Hebrew cases ("ובבית" finds "בית", "וכשהלכתי" finds "הלכתי"), mixed Hebrew-English text,
  numbers, and symmetry (index and query through the same function).
- Unit: the extractors on the Hebrew fixtures (windows-1255, reversed PDF).
- Unit: the Kol-Zchut loader and NDCG@20 on a tiny synthetic sample in the same format (the real
  data is never in the repo).
- E2E: Hebrew queries and cross-lingual queries (Hebrew query → English document and vice versa) return
  the right file in the top 3. Done 2026-12-15: `tests/e2e/test_cli_search_hebrew.py` (4 Hebrew
  questions: meaning, prefixes in a PDF, a mixed code, a file name; CI model, every push) and
  `tests/e2e/test_cli_search_cross_lingual.py` (2 each way, marked `slow`). The cross-language one
  uses the shipped model: e5-small puts at most 2 of the 8 cross-language questions in the top 3,
  arctic 7. It runs in the nightly workflow (owner's decision: arctic is a 544 MB download).
- E2E (Playwright): search in Hebrew, correct RTL direction, highlighted Hebrew snippet.

**CI:** the quality gate covers Hebrew and cross-lingual queries; the baseline is updated in a separate
commit. Done 2026-12-15: the 28 fixture-he questions run on the whole test corpus with their own
baseline, `eval/baseline-he.json` (e5-small: nDCG@10 0.754, Recall@10 0.827; Hebrew 0.844,
cross-lingual 0.227), so a drop shows which language fell. About 20 s more per run.

**Definition of Done:** Hebrew and cross-lingual metrics, and NDCG@20 on the Kol-Zchut benchmark, in
`Metrics.md` and the README, all tests green, `v0.5.0`.
**🎯 Milestone:** the strongest portfolio point — bilingual hybrid search with measured results.

**Risks:** reversed Hebrew in PDFs; prefix splitting hurting precision (the ablation decides); the
embedding model's Hebrew quality (measure, don't assume).

---

## Phase 6 — Incremental indexing + reliability
**Goal:** the index updates itself when files are added, changed, moved or deleted.

**Owner's decisions at the start (2026-12-15):**
- **The worker is a separate process**, not a thread in the app: Windows background mode
  (`PROCESS_MODE_BACKGROUND_BEGIN`) then covers ONNX Runtime's own threads too, and an indexing
  crash can't take search down. Cost: a second copy of the model in memory while indexing runs;
  the worker exits when the queue is empty.
- **Watcher: watchdog 7.x** (Apache-2.0; ctypes on Windows, no compiled code, so Smart App Control
  allows it; reports lost events, which start a check scan). Not watchfiles (compiled Rust). The
  watcher is only the fast path: the check scan stays the source of truth. The NTFS change
  journal (USN) is noted for later: stronger, but needs admin rights and NTFS.
- **Order:** measure first (bench script), then the steps below; the "only if measured" items stay
  for later.
- Research radar (vault, 2026-12-15): Python 3.12.8 bundles SQLite 3.45.3, which has the WAL-reset
  bug fixed in 3.51.3. One writer connection and no manual checkpoints keep the exposure low;
  `doctor` warns on an affected version; check whether a newer Python build carries a fixed SQLite.
  Checked (owner, 2026-12-15): uv's Python 3.12.16 bundles SQLite 3.54.1, so the project moved to
  it (`.python-version`); `doctor` warns on an affected SQLite (ADR-023).
- **Design: ADR-023** (owner, 2026-12-15): a job means "look at this path"; two passes,
  `index_file` (keyword, no model) and `embed_pending` (stored chunks → vectors); `pending` now
  means "keyword-searchable, waiting for a vector", and the pending files are the embedding queue;
  the worker runs the check scan at its start; the service only watches and adds jobs.

**Tasks**

**MVP** (owner, 2026-12-14, from the external review): the watcher, reconciliation at startup,
deletions, the keyword-first pass, drives that come and go, and search during indexing.

- [x] **One "index this file" function** for both the initial indexing and incremental updates; only the
  trigger differs.
- [x] A `jobs(id, path, action, priority, attempts, last_error, created_at)` table.
  Done (2026-12-15, ADR-023): schema version 7 adds `from_path`, `size`, `not_before` and
  `revision`; the pipeline is now a check scan that queues jobs, a keyword pass that runs
  "index this file" on each (no model), and an embedding pass over the `pending` files. Keyword
  and name search find `pending` files; a locked file is tried again after 3 s, 30 s, 5 min.
- [x] **Diff:** first filter by size and modification time; if those changed, confirm with the content
  hash (sha256, as in Phase 1).
  Done (since Phase 1, checked 2026-12-15): a file with the same size and time is `unchanged` and
  not opened; a new time with the same hash is `touched`, not embedded again
  (`test_a_touched_file_is_not_embedded_again`, `test_a_run_with_nothing_changed_...`).
- [x] **Worker:** a separate process that pulls jobs from the queue, with retries and backoff, marking
  `failed` after 3 attempts.
  Done (2026-12-15, ADR-023 amendment): `python -m deepsearch.ingest.worker`, at below-normal CPU
  priority (background mode starved the model load), reports to the app through a pipe and exits
  when the queue is empty. Quit asks whether to let it finish in the background; an app started
  later shows such a worker and can stop it.
- [x] **Watcher** (`watchdog`): wait ~3 seconds until the file is stable (debounce: apps like Word save
  many times), merge duplicate events, and ignore temp files (`~$*`, `*.tmp`, `*.crdownload`, `*.part`).
  Done (2026-12-15, ADR-023 step 5): a saved file is found in ~4 s (e2e, 10 s bound). Changed files
  are queued as jobs and the worker does only those (`jobs` runs), each checked with the scan's own
  rules (`check_file`, tested to agree with the scan file by file). Folder changes and events the
  system drops start a full check. After a run the worker waits `index.worker_idle_minutes` (2) with
  its model loaded (owner's choice), so the next save doesn't load the model again. A move the
  watcher sees is one job: the new path shares the stored content, then the old path leaves.
- [x] **Renames and moves:** detected by content hash. The file is not re-extracted: the path and name
  are updated in SQLite and FTS5, and only the chunk that carries the name (the first) is re-embedded.
  The watcher's move events give the old and the new path (from the Kensaku review, 2026-12-07).
  Done (2026-12-15, ADR-023 step 6): `contents.title_path` (schema 8, owner's choice) records whose
  name the first chunk's vector carries; when that file is gone and another holds the content
  (renamed, moved, or a copy's original deleted), only that chunk is embedded again. The check
  scan removes missing files after the keyword pass, so a file renamed while the app was closed
  shares its stored content too. Tested: a rename reads 0 files and embeds 1 passage.
- [x] **Reconciliation scan** at startup and once a day: compare every file's size and modification
  time with SQLite and queue the mismatches. No embedding during the scan, so it takes seconds to
  minutes. It catches changes made while the app was closed and events the watcher dropped.
  Done (2026-12-15, ADR-023 step 4): the app (and `serve`) runs a check 10 s after it starts and
  every `index.check_every_hours` (24) while it runs; `index.check_on_start` turns the first off.
  The worker loads the model's network only for vectors, so a check that finds nothing new costs
  no model. A check never queues a run behind another.
- [x] **Deletions:** remove the chunks, vectors and FTS rows.
  Done since Phase 1 (the check scan removes files that are gone; the rows, the vectors and the
  keyword index follow): `test_a_deleted_file_loses_its_rows_and_vectors`.
- [x] **Drives that come and go** (owner, 2026-12-06): availability is tracked per indexed folder.
  When a USB or network drive is missing, the reconciliation scan skips it: its files stay in the
  index marked offline (shown greyed out), nothing is deleted or written, and they are back when the
  drive reconnects.
  Done (2026-12-15): whether a folder can be reached is asked when it matters (owner's choice: no
  database change), kept 5 s, with a 2 s limit so a dead network share can't hold up search.
  Results show "Drive not connected" greyed out, opening one says why, Settings marks the folder.
- [x] **Duplicate files:** if Phase 2 decided to share content between identical files, results list
  every location of a file.
  Done (since Phase 2, checked 2026-12-15): copies share one content and are one result with
  `also_at` (`test_copies_are_one_result_...` in the semantic and the keyword tests).
- [x] **Initial indexing:** in the background, resumable (every finished file is recorded, so a
  shutdown resumes from the next file); user folders (Documents, Desktop, Pictures) and recently
  modified files first, then small files before large ones, so search is useful within minutes.
  Optional: pause on battery (moved to Phase 9). From the Kensaku review (2026-12-07):
  - **Keyword pass first:** every file is read and its text and name go into the keyword index (no
    model, fast); embedding follows in the background, so keyword search works within minutes.
    Additions (proposed 2026-12-12, kept by the owner 2026-12-14): the embedding pass reads the
    chunks the keyword pass stored and never extracts a file again; "waiting for a vector" is a
    state of its own, distinct from "keyword search only" past the per-file cap (`vector = 0` since
    schema version 3). A static model in this pass moved to Future additions (owner, 2026-12-14,
    from the external review).
  - **Out of the user's way:** Windows background mode for the indexer process (lower CPU, disk and
    memory priority, no new library; if the call fails, indexing goes on at normal priority) and
    fewer torch threads. Pausing the embedding during searches is added only if the measurement
    below shows a need: a batch takes seconds, so a pause would come late.
  - **Order done (2026-12-16, ADR-023 amendment):** changed in the last 30 days, then the user's
    Documents and Desktop (asked of Windows, so OneDrive-moved folders count), then the rest;
    smallest first within each. The embedding pass follows the same order (it was smallest first
    only). Schema 9. Pictures waits for image search (Phase 10).
  - **Threads done (2026-12-16, owner's choice):** every model gets half the logical cores by
    default (`models.threads`), so search's and the worker's fit the cores together; background
    mode was dropped in step 3 (it starved the model load), below-normal CPU priority instead.
    p95 while indexing / idle: 2.43x at the library's choice (~10 each), 2.06x and 2.29x at half
    each (two runs; same indexing speed), 1.84x at a quarter (+47% indexing time), 2.89x with half in the worker only.
    The owner accepted ~2x at half the cores. Pausing on battery moved to Phase 9.
- [x] **Model change:** when the model name, revision or vector size stored in `meta` differs from the
  config, the old vectors are dropped and a new index is built from scratch in the background with
  the initial-indexing mechanism; search covers what is already re-indexed, as on a first install.
  Old and new vectors are never mixed in one search.
  Done (2026-12-15, ADR-023 step 9): before, every search in the app failed until a run recorded
  the new model. Now the app starts the rebuild as it opens; until the new model's vectors are
  saved, search answers by words and names, then meaning search covers the files redone so far
  (the stored model is checked before every search). The search page and `/api/status` say
  "meaning search covers X of Y files". Tested with two fake models of the same vector size, plus
  a kill mid-rebuild.
- [x] WAL and separate read and write connections, so search works during indexing.
  Done (checked 2026-12-15): the database runs in WAL mode (`store/db.py`); the worker writes from
  its own process while the app reads. `tests/integration/test_search_while_indexing.py`: every
  search mode answers while another process indexes, saves and merges, and answers as a fresh
  search afterwards.
- [x] `/api/status` shows the queue state and indexing progress; the UI shows a progress indicator
  while search keeps working on what is already indexed.
  Done (steps 3-4, checked 2026-12-15): `indexing` in `/api/status` (checked, read, embedded,
  failed, files left for another process's run) and files by status; the search page shows
  "Indexing · N files checked" (`_progress.html`) while results keep coming.

**Reliability** (owner, 2026-12-14, from the external review)

- [x] **Consistency and limits:** SQLite and the vector index stay consistent after a crash (a kill
  test in the middle of a save); indexing and searching at the same time; large and corrupted
  files; memory use while indexing.
  Done (2026-12-15, step 8): `tests/integration/test_crash.py` kills a run in its own process at
  each risky moment (keyword pass, embedding, half-written changes, changes saved but files not
  marked, mid-merge, after the merge before the changes file goes), on a first and a later run,
  and twice in a row: the next run finishes, `doctor` finds no orphans, and search answers exactly
  as on a clean index. Every push. 30 kills at random moments (owner's choice: nightly, both
  systems). The real worker killed while embedding resumes (`test_worker_indexing.py`). Found and
  fixed: a kill mid-merge left the index-sized temporary file for good. Damaged and huge files:
  covered since Phases 1-3 (damaged PDF/DOCX tests, "a file that can't be read is recorded and the
  run goes on", the text and size caps). Memory: measured in step 3 (worker 1.8 GB peak, service
  1.2 GB).
- [x] **New metrics** (in `eval` or a bench script): indexing throughput (files/min, MB/min), peak
  memory while indexing and while serving, cold-start time to first result, and the cost of one
  file update (seconds, bytes written).
  Done (2026-12-16, `scripts/bench_indexing.py`, 519 private files, 360 MB): 15.3 files/min,
  10.6 MB/min; service 1.26 GB while indexing and idle, worker 3.55 GB at most (freed when done);
  5.7 s cold start to first result; one edited file 4.6 s and 0.2 MB written; a check with
  nothing changed 4.4 s and 0 MB.

**Then: the vector-index delta file** (every save rewrites the whole index)

- [x] **Vector index delta file** (owner, 2026-12-07, required; ADR-003 amendment). In Phase 1 every
  save rewrites the whole index (~650 MB per GB of text). A watcher that runs all day and saved every
  10 minutes after small edits would write ~31 GB per GB of text in an 8-hour day (48 saves), growing
  with the index. Instead:
  - **Delta:** an append-only file next to the index holds the vectors added and the chunk ids
    removed since the last full save (~0.8 KB per changed chunk). Each change is appended and synced
    at once, then its files are marked `indexed`: a change is safe on disk within seconds.
  - **Load:** the full index, then the delta replayed on top. A record cut short by a crash (each
    record has a length and a checksum) is ignored; its file is still `pending` and is redone.
  - **Merge:** the full index is rewritten only rarely: once a day, or when the delta passes a size
    threshold (both in `config.yaml`). It is written atomically with the delta applied, then the
    delta is emptied. A crash between the two is harmless: replaying a delta on a file that already
    holds it changes nothing.
  - **Search** sees the delta too: the search service reads new delta records without reloading the
    full index.
  - Expected: a few MB of delta plus one full rewrite per day (~0.65 GB per GB of text), ~50x less
    than saving every 10 minutes. Measured, not assumed (see Tests).
  - If Phase 2 makes a flat vector file the default below a size threshold (ADR-003, proposed
    amendment), the flat part meets the same goals more simply: new vectors are appended to the
    file itself, plus a small list of removed ids. The daily-writes measurement stays required.
  - **Done (2026-12-15):** `store/delta.py`. Merge at 5% of the index or after 24 h (owner's
    choice); ~0.53 KB per changed chunk (int8). Measured (`scripts/bench_delta.py`): at 1 GB of
    text, 18.0 GB/day of writes became 0.25 GB/day, 72x less; the changes file stayed under 0.7 MB.
    Search reads only the new records. ADR-003 amendment of 2026-12-15.
- [x] Periodic **compaction** of the HNSW index (a rebuild after many deletions). **Closed as not
  needed for size** (owner, 2026-12-16), measured with `scripts/bench_hnsw_churn.py` (20,000
  random vectors at 512): usearch reuses removed slots, so after 50 rounds of 2% edits the file
  is the same size with 0 unused slots; a 30% delete leaves gaps that new files fill again (a
  rebuild then shrinks the file 23.5 → 16.4 MB, until they do). The default `exact` index has no
  gaps at all. Recall does drift (0.80 → 0.70 once every vector was replaced; rebuilt: 0.78), on
  random vectors, HNSW's hardest case: see Future additions.

**Only if measured worth it:** moved to Phase 9 (owner, 2026-12-16, at the phase close): the
chunk-level embedding cache, rename detection by file ID, the overlapped pipeline, and pausing on
battery. Each is still built only if a measurement shows it is worth it.

**Tests**
- Unit: diff (content change vs. time-only change), event merging, backoff, temp-file filtering, and a
  rename that re-extracts nothing and re-embeds only the name-carrying chunk (counted with
  `FakeEmbedder`).
- **Measurement: search time while the initial indexing runs**, with and without background mode.
- Integration: full scenarios of add, change, rename and delete. Check that search reflects each one and
  that there are no "orphans" in the DB or in the vectors.
- E2E: server running, create a new file in the folder, and within X seconds it appears in search via
  the API.
- **Resilience test:** kill the worker mid-indexing and restart it. The DB must stay consistent and the
  work must continue.
- Unit: the delta file. Adds and deletes survive a reload. A record cut short is ignored. Replaying
  a delta twice changes nothing. After a merge, search returns exactly what it returned before.
- **Measurement: daily disk writes** of the index files (full index + delta) over a simulated day
  of edits (e.g. a few hundred edited files over 8 hours) at several index sizes, compared with
  saving every 10 minutes. Recorded in `Metrics.md`.

**Acceptance** (owner, 2026-12-14, from the external review): a new file is searchable via the API within
10 s (E2E); after a kill mid-indexing, `deepsearch doctor` reports no orphans and indexing resumes; search p95 while the
initial indexing runs stays within 2x the idle p95.
Result (2026-12-16): the first two met (4.3 s; `test_crash.py`, `test_worker_indexing.py`). The
p95 measured 2.29x (2.06x in an earlier run of the same code); the owner accepted ~2x at half
the cores rather than a quarter, which met it (1.84x) but made indexing 47% slower (ADR-023).

**Definition of Done:** all scenarios green on both operating systems, daily disk writes measured and
recorded, the acceptance criteria above met, `v0.6.0`.

---

## Phase 7 — Trust & query routing
**Goal:** search says "No results found" when nothing really matches, and leans on the right kind of
search for each kind of query (owner, 2026-12-14, from the external review).

**Tasks**
- [x] **No-answer threshold** (owner, 2026-12-14, from the external review): below a minimum score, show
  "No results found" instead of the least-bad match. The threshold must use raw scores (top semantic cosine and/or BM25), NOT the
  fused score: min-max fusion is relative per query, so the top fused result always looks strong.
  Grow `no_answer` queries to at least 30 (English + Hebrew) first. Model-specific; re-calibrated on
  every model change (moved here from Phase 8).
  Acceptance: no-answer precision and recall reported by `eval`; nDCG@10 on answerable queries drops
  by no more than 0.01.
  **Chosen 2026-12-16 (ADR-024, owner):** "No results found" when a word of the query is in none of
  the files **and** the best cosine is below the model's cut-off (0.33 for arctic at 512 numbers,
  0.82 for the CI model). No single raw score worked (codes have low cosines, common words high
  BM25). On 4 sets (65 queries without an answer, 229 with): catches 37%, hides 3 cross-language
  questions; nDCG@10 drops 0.0035 over all answerable queries. The owner reads the acceptance over
  all answerable queries together (per set, the small public Hebrew set drops 0.019).
- [x] **Rule-based query routing** (owner, 2026-12-14, from the external review): detect identifiers/codes
  (digits, hyphens, capitals), quoted phrases and natural-language questions, and adjust fusion weights per type. Rules first, no
  classifier. File names need no route (name search already runs separately and is shown first).
  Grow identifier queries beyond the current 13 before tuning, to avoid fitting the set.
  Measured 2026-12-14 (ADR-006 amendment): cross-language questions are a type of their own. With
  keyword weight 0.15 instead of 0.3 they go from 0.656 to 0.764 nDCG@10 [+0.031, +0.195] on the
  private Hebrew set, while codes lose as much. A possible rule to measure: less keyword weight
  when few of the query's words are in the index.
  The model matters too (ADR-005 amendment, 2026-12-15): bge-m3 takes the same questions from
  0.656 to 0.792 with the shipped weights. Measure routing first; if cross-language stays well
  behind, compare bge-m3 again on top of the routing.
  Acceptance: per-type nDCG@10 improves for codes with no significant drop (bootstrap) on paraphrase
  or cross-lingual.
  **Done 2026-12-16 (ADR-006 amendment, owner):** one rule, `search/routing.py`: a query with a code
  (Latin letters and digits, a `--flag`, snake_case, a dotted version) weighs keywords 0.7 instead
  of 0.3. Codes 0.809 -> 0.931 nDCG@10 on 4 sets (66 queries); all 268 queries +0.031
  [+0.012, +0.050]; paraphrase and cross-lingual queries are not routed, so they don't change.
  Left out: cross-language (no detector good enough; even a perfect one adds +0.008), questions
  and long queries (noise level), quoted phrases (one test query).
  **bge-m3 re-checked on top of routing, 2026-12-17 (ADR-005 amendment, owner):** all 268 queries
  a tie (+0.009 [−0.007, +0.028]); cross-language +0.110 [+0.015, +0.221] (28 queries). Arctic
  stays the default; bge-m3 is the fallback if Phase 8 doesn't close the cross-language gap.
- [x] **Codes and the fixed hybrid weights** (from the Phase 3 ablation, owner, 2026-12-12; moved
  here from Phase 8 by the owner on 2026-12-14, from the external review: routing now comes before
  the reranker): the default hybrid gets 0.763 nDCG@10 on identifier questions, against 0.977 for keyword search alone.
  On the private set (100 queries, nDCG@10):
  - the default: 0.857;
  - a rule "a query with a code (letters and digits) leans on keywords": 0.872 (11 queries
    flagged; it misses `rfc 4180`);
  - the best search per question type, if the type were known: 0.909;
  - the best search per question: 0.933.
  The rule was left out (owner): check whether the reranker closes the gap; if it doesn't,
  measure per-query weights on new questions (Phase 11's query understanding knows the type).
  **Done 2026-12-16:** measured on 39 new code questions and solved by the routing rule above.
- [x] ~~The simple filter rules from Phase 11 (file type, date words) may move here if they are rules
  only; the local LLM part stays in Query understanding (owner, 2026-12-14, from the external review).~~
  **Not moved** (owner, phase start 2026-12-16): they stay in Phase 11, to keep this phase on its
  two goals.

**Owner's choices at the phase start (2026-12-16):** when nothing passes the threshold, the app shows
"No results found" with a small "show closest matches" link (a wrong threshold then hides nothing
for good); Claude drafts the new private `no_answer` and identifier queries (`author: claude`) and
the owner checks them. Radar the same day: the top score alone is a weak no-answer signal in recent
papers, so the threshold is chosen from four measured signals (top cosine, top BM25, the gap between
the top result and the next 10, and whether meaning and keyword search agree on the top file).

**Tests**
- Unit: the routing rules on a table of queries per type (codes, quoted phrases, questions); the
  threshold on raw scores, including a query whose fused top score is high but whose raw scores
  are low.
- Integration: `eval` reports no-answer precision and recall, and per-type nDCG@10 with bootstrap
  intervals.
- E2E (API + Playwright): a query with no answer shows "No results found".

**Definition of Done:** the acceptance criteria above met and recorded in `Metrics.md`, all tests
green, `v0.7.0`.

**Done 2026-12-17 ([v0.7.0](https://github.com/Reefk/Unbury/releases/tag/v0.7.0)).** Release
check on 4 sets (same indexes, Phase 7 rules off vs on): all 268 answerable questions 0.850 ->
0.873 nDCG@10 (+0.023 [+0.002, +0.044]); codes 0.828 -> 0.931; paraphrase and keywords unchanged;
cross-language 0.721 -> 0.692 (−0.029 [−0.075, +0.000]: the no-answer rule hides 3 of them).
"No results found": right 24 of 29 times, catches 37% of 65; costs answerable questions 0.008,
within the 0.01 budget (2 of the code questions added after calibration are hidden too).
Kol-Zchut NDCG@20 0.342, unchanged. 2,460 tests (incl. 6 slow), coverage 94%.

---

## Phase 8 — Reranker (measure first)
**Owner's choices at the phase start (2026-12-17):** the 150 ms budget covers the first results,
as today; the reranked order replaces them within 1 s (p95), and the go needs a significant
nDCG@10 gain (bootstrap). Radar the same day: even the smallest reranker that names Hebrew does
~13–19 pairs/s on CPU (publisher's number), so 20 results take ~1–1.5 s. Candidates: a speed round
with mMiniLM (118M), lupe-small and Horizon-small (141M), gte-multilingual-base and Horizon-base
(~300M); bge-reranker-v2-m3 in the quality round only, as the best score to expect;
Qwen3-Reranker and jina-reranker-v3.5 only if bge shows a gain the small ones miss. If no-go,
the reranker tasks are skipped, but the cross-language and signal tasks below still run.

**Tasks**
- [x] **Go/no-go measurement first** (owner, 2026-12-14, from the external review): a lightweight CPU
  reranker on the top 20–50 candidates, measured on the private Hebrew/English sets and Kol-Zchut (paragraph level: a
  secondary signal only, the product ranks files). Add Recall@50 to `eval` here (the candidate
  pool the reranker sees). Go only if the nDCG@10 gains are significant (bootstrap) and warm p95
  latency stays ≤ 150 ms on the dev laptop. If no-go, record it in an ADR and skip the rest of
  this phase.
  **Done 2026-12-17: no-go (ADR-009, owner).** Only 5 files x 1 passage x 128 tokens fits the 1 s
  budget (mMiniLM p95 646 ms, lupe-small 834 ms; bge-reranker-v2-m3 ~20 s per search). Alone,
  rerankers lose points (mMiniLM −0.035); blended with the fast score, mMiniLM gains +0.007
  [+0.000, +0.015] and bge +0.017 [+0.007, +0.028], almost all on cross-language questions. A
  keyword weight of 0.15 for cross-language searches gains the same as reranking them, at no
  cost (task below). Recall@50 is in `eval`: 0.964 private, 0.930 private Hebrew.
- [x] `models/reranker.py`: a multilingual reranker behind a `Reranker` interface, run on up to the top
  50 chunks; the exact number is set by the measured CPU latency. Candidates: bge-reranker-v2-m3
  (Apache 2.0, 568M cross-encoder — all top-3 MAFAT Hebrew solutions used it) and
  Qwen3-Reranker-0.6B (Apache 2.0; higher multilingual scores in Qwen's own runs, but an LLM-style
  model that may be slower on CPU — measure), and jina-reranker-v3 (CC BY-NC 4.0, allowed by ADR-014),
  compared on our own queries rather than published scores.
  **CPU cost first** (proposed 2026-12-12, kept by the owner 2026-12-14: it feeds the go/no-go
  measurement; research 2026-12-12):
  bge-reranker-v2-m3 is the same size class as arctic-l, which embeds ~3 chunks/s on the dev
  laptop, so reranking 50 chunks could take ~15 s per query. Measure the time per query + chunk
  pair on CPU before choosing the number of chunks; also measure reranking a shorter passage
  around the match instead of the whole chunk. jina-reranker-v3.5 (0.6B) joins the comparison.
- [x] Final file score by max over chunks after reranking. (The minimum score threshold moved to
  Phase 7, owner, 2026-12-14.)
- [ ] ~~Show the fast (not yet reranked) results first, and re-order when reranking finishes.~~
  **Skipped** (no-go, ADR-009).
- [ ] ~~A `rerank` switch in the API, UI and config.~~ **Skipped** in the API and UI (no-go,
  ADR-009); `rerank:` in the config stays, off by default, for measuring.
- [x] Measure the reranker's contribution per query type and language, and its time cost (p95),
  including ADR-009.
- [ ] ~~Cache rerank results for repeated queries.~~ **Skipped** (no-go, ADR-009); the measuring
  tools keep a score cache (`CachingReranker`).
- [x] **Less keyword weight for cross-language questions, with a better detector** (owner,
  2026-12-16, from Phase 7): cross-language questions score 0.770 nDCG@10 with keyword weight 0.1
  against 0.692 at the shipped 0.3 (4 sets, 28 questions), but Phase 7 found no detector good
  enough (ADR-006, Phase 7 amendment): "a query word is in no file" barely separates them, and
  "the query's script differs from the language of the top fused results" caught 7 of 28 and
  flagged 14 others. Try the script of the top *meaning* passages instead (that list doesn't
  depend on the keyword weight), measured on top of the reranker and bge-m3 decision. Keep it
  only if the bootstrap gain is significant.
  **Done 2026-12-17 (ADR-006 Phase 8 amendment, owner):** a query crosses when it and its best
  match by meaning are in different scripts (Hebrew / English); it weighs keywords 0.15
  (`search.cross_lexical_weight`). Flags 20 of the 28 cross-language questions and 14 of the
  other 305. Cross-language 0.692 -> 0.757 nDCG@10 (+0.065 [+0.015, +0.123]); other types
  unchanged; all 268 +0.006 [−0.001, +0.014].
- [x] **bge-m3 as the fallback for cross-language** (owner, 2026-12-17, ADR-005 amendment): after
  the reranker and the detector above, measure cross-language again (same 28 questions, bootstrap).
  If it is still well behind, bring back the switch to bge-m3 with the Phase 7 numbers (+0.110 on
  cross-language, a tie overall, 2x vectors and indexing time, 1.5x search time); it would need its
  own no-answer cut-off (ADR-024) and the owner's sign-off.
  **Done 2026-12-17 (ADR-005 Phase 8 amendment): arctic stays (owner).** Both with the
  cross-language route, the no-answer rule off: all 268 a tie (0.886 vs 0.887, +0.001
  [−0.017, +0.018]); cross-language arctic 0.786, bge-m3 0.872 (+0.086 [+0.007, +0.186]). The
  route closed part of the gap (arctic 0.721 -> 0.786); bge-m3's cost falls on every user.
- [ ] ~~**Note, only if the model choice, the reranker and the detector above still leave
  cross-language well behind**~~ **Moved to Future additions** (owner, 2026-12-17): query
  translation.
- [x] **Signals beyond relevance** (from the Kensaku review, 2026-12-07): recency and a penalty
  for deep paths. Each is off or small by default, shown in the match explanation, and kept only
  if measured worth it. Often-opened files ("frecency") moved to Future additions (owner,
  2026-12-17): the evaluation sets have no usage history to measure it on.
  **Done 2026-12-17: measured, neither kept.** Offline on the four sets (top 50 re-scored as
  fused + a x recency − b x folder depth; recency halves every 30-365 days before the newest
  file). Recency, on the private sets (the public files all share one date): flat or worse at
  every setting (best +0.0001, worst −0.008 nDCG@10, 167 questions). Depth: flat when tiny,
  −0.022 [−0.035, −0.009] at b = 0.1. Only 6 of 333 questions ask for something recent, and the
  query parser's date filters ("from last week", Phase 11) already serve that intent.

**Tests:** Unit with `FakeReranker`. ~~Integration with the real model on the fixture. E2E: a case where the
reranker fixes the order (a query with negation or complex phrasing).~~ **Skipped** (owner,
2026-12-18, no-go, ADR-009): the reranker is off and not in the app; the real models ran on all
268 scored questions in the measurements, and a CI test would add a ~120 MB download for an
unused feature. The cross-language route has unit tests, and the eval runs it on the four sets.

**Definition of Done:** a measured improvement, or a reasoned decision to leave it off by default,
`v0.8.0`. **Met 2026-12-18:** the reranker is left off by a measured decision (ADR-009); the
cross-language route is the measured improvement.

---

## Phase 9 — Distribution, speed profile + usability
**Goal:** someone other than the owner installs DeepSearch on an ordinary Windows PC and finds files
with it within minutes, and we know how it does for real people (owner, 2026-12-14, from the external review).

**Owner's choices at the phase start (2026-12-18):** radar the same day: Smart App Control can now
be switched off and on without reinstalling Windows, but still has no per-app exception, so an
unsigned `.exe` is simply blocked.
- **A portable zip** (ADR-025): the python.org embeddable Python (its `pythonw.exe` is signed by
  the PSF), the same PyPI wheels as the dev environment and DeepSearch; no launcher `.exe` of our
  own, so nothing of ours to sign. Checked first on the owner's PC with Smart App Control on.
- **torch becomes an optional extra** (`[torch]`): the default engine is ONNX (ADR-005), and
  torch, sentence-transformers, scipy, scikit-learn and sympy take ~700 MB. Needed only for
  `models.backend: torch`, the reranker and the `model` Hebrew lemma mode.
- **The model is downloaded on first run** in the app, with progress and a fallback when the
  download stalls; not in the zip (an offline zip only if a tester needs one).
- **No PyPI for now:** developers use `uv tool install git+https://github.com/Reefk/Unbury`.
- **Moved from Phase 6:** the overlapped pipeline is not built (Phase 3 measured at most ~2%; it
  is re-measured only if a fast model is chosen, since a faster model makes the other stages a
  bigger share); the chunk cache's hit rate is measured first; rename detection by file ID moves
  to Future additions; pause on battery is built (a setting, on by default).
- **Usability test** on one synthetic demo folder (English + Hebrew) for every tester, ~10 tasks,
  DeepSearch vs Windows Search; the testers' own files stay private.
- Fast-indexing candidates added from the radar: Horizon-Labs multilingual-embedding-small (141M)
  and PrismEmbed-Small (140M, Matryoshka).

**Tasks**
- [x] **Portable Windows build** on GitHub Releases, moved forward from Phase 14 (owner, 2026-12-14, from the external review),
  with instructions for the Smart App Control warning; code signing (SignPath) stays a v1.0 item.
  **Done 2026-12-18 (ADR-025):** `scripts/build_portable.py` on the PSF-signed embeddable Python,
  `release.yml` attaches the zip to each release (127 MB, 357 MB unpacked); tested with Smart App
  Control on. Guide: `docs/INSTALL.md`, and a `Read me.txt` in the zip.
- [x] **Installation** (moved here from Phase 14, owner, 2026-12-14): `uv tool install` or `pipx`,
  and model download on first run with progress. Optional: bundle the model files for machines
  without internet.
  **Done 2026-12-18:** the app downloads the model on its first start (progress, a plain-HTTP
  retry after a stall, "Try again"); `uv tool install git+https://github.com/Reefk/Unbury`
  checked (12 s, no PyTorch; with Smart App Control on, its unsigned launcher is blocked, so the
  guide runs the tool's own `python -m deepsearch`). No model in the zip (owner, D3): an offline
  zip only if a tester needs one.
- [x] **Clean-install test** (owner, 2026-12-14, from the external review) on a fresh Windows VM/runner: download → first
  search works. Done 2026-12-18: `portable.yml`, nightly and by hand: the zip unpacked into a
  folder with a Hebrew name, no model cache, then index + English and Hebrew search with the
  zip's own Python; first run 31 s (model download 15 s on the runner's network).
- [x] **Fast-indexing choice** (owner, 2026-12-14, from the external review): a smaller embedding model as an option, so a
  first index on an ordinary PC takes minutes. ADR-011 keeps it separate from the Economy profile
  (all profiles use the same model), so only this choice moves forward; Economy stays in Phase 13.
  Uses Phase 2's pass rules. Candidates (moved from Phase 5; proposed 2026-12-12, kept by the owner
  2026-12-14; research 2026-12-12):
  granite-embedding-97m-multilingual-r2 (Apache 2.0), bekko-embedding-v1-a25m (MIT) and
  harrier-oss-v1-270m (MIT, only if it has an ONNX file). Hebrew and Matryoshka support are not
  confirmed for any of them. Before any download, the Hugging Face file list is checked for an
  ONNX file, an int8 file that runs on any CPU, an offline tokenizer, no `trust_remote_code`, a
  revision to pin and the license. Round 1 (speed, `bench_models.py` + `bench_engines.py`, dev
  laptop + CI runners): a model goes on only if it is at least 2x faster than arctic-l ONNX int8.
  Round 2 (private corpus + Hebrew queries): Phase 2's pass rule (at most ~0.02 lower nDCG@10, no
  real drop on cross-lingual). arctic-m already failed that rule, so a smaller model may only
  qualify as a "fast indexing" or Economy option, not the default (no Matryoshka).
  **Measured 2026-12-19, not offered for now (owner, ADR-026):** all four candidates that passed
  round 0 were 2x+ faster; in round 2 only Horizon multilingual-embedding-small passed (−0.018
  nDCG@10 overall, −0.045 on the owner's Hebrew, within noise), with the smallest gain (2.2-3.5x)
  and vectors twice arctic's size on disk (1,024 numbers, ~740 vs ~375 MB per GB of text). The
  choice in Settings moved to [Future additions](#future-additions); the candidates stay in the
  registry and `eval/configs/fast/`.
- [x] **Usability test** (owner, 2026-12-14, from the external review): 3–5 people, ~10 "find the file that…" tasks each,
  DeepSearch vs Windows Search; record the success rate and the time per task in the vault
  (`Metrics.md`).
  **Kit ready 2026-12-19** (owner: run on the owner's laptop; installing is measured by the
  clean-install test): `scripts/usability_kit.py` (`prepare`: the synthetic corpus as one demo
  folder in Documents, so Windows indexes it, and a DeepSearch profile of its own that indexes
  only it; `start`; `summarize`), guide `docs/usability-test.md`. Ten tasks in two sets of five
  with the same kinds (code inside a file, two described in other words, Hebrew, Hebrew need for
  an English file), the tool order and set rotating per tester, two minutes a task.
  **Prepared on the owner's laptop 2026-12-19** (demo folder, test profile indexed in 48 s). Windows
  Search had not indexed the demo folder 90 minutes later: its indexer had stopped picking up new
  files that morning while reporting "complete", so the guide now says how to check and fix that
  (restart, then rebuild). **Done 2026-12-20 as a pilot with one tester, the developer (owner:
  no other testers available; "done as pilot"):** a restart didn't fix Windows' index, a rebuild
  did. Twenty tasks (the kit's ten + ten new ones of the same kinds), each in one tool only:
  DeepSearch found 9 of 10 (median 4 s), Windows Search 4 of 10 (median 12 s when found); the
  Hebrew and Hebrew→English tasks 4 of 4 against 0 of 4. Windows had no content filter for `.md`
  and doesn't strip Hebrew prefixes; DeepSearch's miss put a coffee grinder's manual above the
  espresso machine's. The tester built DeepSearch, so the result leans its way. Results in
  `Metrics.md` (vault).

**Moved from Phase 6** (owner, 2026-12-16, at its close; each built only if measured worth it):

- [x] **Chunk-level embedding cache** (proposed 2026-12-12, kept by the owner 2026-12-14; from an
  outside review of v0.2.0; ADR-017): a changed file re-embeds only the chunks whose text is new, and
  boilerplate repeated across different files is embedded once. Key: hash of the chunk text +
  model + revision + vector size + the title prefix (the first chunk carries the file name).
  Identical files are already shared whole (ADR-016) and renames re-embed only the first chunk, so
  this only helps partly edited files and text repeated across different files. **No second copy of
  the vectors:** the cache maps a key to an existing chunk whose vector is reused, so the index
  stays small. Needs a schema migration. **First, measure the hit rate** from chunk-text hashes
  alone (no model) on the private corpus and the owner's real index; built only if it is worth it.
  **Done 2026-12-19, within edited files only (owner, ADR-017):** measured with
  `scripts/bench_chunk_cache.py`: simulated edits keep 81-93% of a file's text in unchanged chunks
  (paragraph-first chunking keeps the cuts), while text repeated across different files is 3-10% of
  an index (mostly near-copies). So a changed file's unchanged chunks keep their vectors (copied to
  the new chunks; a first chunk only if it carries this file's name) and only the changed part is
  embedded. No new column, no migration, no disk cost; the cross-file cache is not built.
- Rename detection by file ID: moved to [Future additions](#future-additions) (owner, 2026-12-18).
- [x] **Overlapped pipeline** (proposed 2026-12-12, kept by the owner 2026-12-14; from an outside
  review of v0.2.0): hashing, extraction and chunking run in the background while the model embeds,
  with a bounded queue and separate processes for PDFs (PDFium is not thread-safe). The per-file
  transaction and crash-safety rules stay unchanged. Built only if Phase 3's indexing profile
  shows those stages are a meaningful share of the time. No parallel embedding sessions on the
  CPU: ONNX Runtime already uses every core.
  **Measured 2026-12-19, not built (owner):** no fast model was chosen (ADR-026), and
  `deepsearch index --profile` on today's build (the 128 test files, from scratch, dev laptop)
  still puts embedding at 98.9% of the time; scan, hash, extract, chunk and both writes are 1.1%
  together (2.9 of 256 s), so overlapping them could save about 1%. Moved to
  [Future additions](#future-additions).
- [x] **Pause on battery** (optional, from Phase 6's initial indexing): the worker waits while
  the laptop runs on battery.
  **Done 2026-12-18:** `index.pause_on_battery` (on by default, a switch in Settings → Index).
  `core/power.py` asks the system (Windows' `GetSystemPowerStatus`, Linux's `/sys/class/power_supply`;
  unknown counts as plugged in), at most every 5 s. On battery the run stops after the current
  file (the work so far is saved), the page says "paused", and the run starts over when plugged
  in. `deepsearch index`, started by hand, never pauses. No new dependency.

**Tests:** the clean-install test (CI, fresh Windows runner); unit and integration tests for any new
install or model-download code; the build script and the battery check get unit tests, the
first-run download screen an `e2e_ui` test.

**Acceptance:** install-to-first-search under 10 minutes for a non-developer; the results of the
usability test written up.

**Definition of Done:** the acceptance above, all tests green, `v0.9.0`. **Met 2026-12-20:**
install to first search 31 s on a clean runner; the usability test written up as a pilot with
one tester (owner's choice); 2,663 tests pass, coverage 94%; search quality unchanged from v0.8.0.

---

## Phase 10 — Image search + unified results
**Goal:** a text query like "a dog running in a field" (English or Hebrew) finds matching photos, next
to the matching documents.

**Owner's choices at the phase start (2026-12-20):** radar the same day: ONNX exports exist for
EmbeddingGemma 2 and jina-clip-v2, so images can work without PyTorch (optional since Phase 9);
no candidate publishes Hebrew image scores, so they are measured here first.
- **Two models:** arctic stays for documents; the image model embeds photos and, for image search
  only, the query.
- **Pillow** (MIT-CMU) decodes images, reads EXIF and makes thumbnails, after an import test with
  Smart App Control on.
- **Thumbnails at indexing time, with a size cap** (oldest dropped first); about 10-20 KB a photo.
- **Crossmodal-3600** (3,600 photos, captions in 36 languages including Hebrew, CC BY 4.0) is the
  public image benchmark, run on GitHub like Kol-Zchut, next to the fixture photos.
- Order: evaluation set and model choice (speed first) before the extractor and the UI.

**Tasks**
- [x] **Image extractor:** common formats (jpg, png, webp), one unit per image, and the EXIF date when
  present. Decoded images are held to a memory budget (starting value ~400 MB, in `config.yaml`),
  so a folder of large photos can't use up the RAM (from the Kensaku review, 2026-12-07).
  *Done 2026-12-20: `ingest/extract/image.py` and `images.decode_budget_mb`. A JPEG is decoded at
  1/2-1/8 of its size (48 MP: 87 ms, +8 MB); an image over the budget is skipped with an error. The
  pipeline starts using it in the visual-search task.*
- [x] **Visual search:** the text query and the images must be embedded in the **same vector space**.
  First candidate: EmbeddingGemma 2 (Apache 2.0, one 768-dim space for text and images, runs on CPU;
  loading it needs torchvision: check its license and Smart App Control before adopting; radar
  2026-12-20: an ONNX export exists, which avoids torchvision if its CPU kernels and preprocessing check out);
  fallback: SigLIP 2 (Apache 2.0). One vector per image, in the HNSW index.
  Third candidate: jina-clip-v2 (CC BY-NC 4.0, allowed by ADR-014; Matryoshka 64–1024, 89 languages,
  trained on images that contain text, tables and charts, which also matters for Phase 12's scanned
  pages). **One model or two** (text and images) is decided here with the image queries; Phase 2
  already prefers a text model that also embeds images. *Decided in [ADR-008](docs/adr/ADR-008-image-model.md): two models, SigLIP 2
  large-256 for images.* *Done 2026-12-20: photo vectors in a file of their own
  (`image-vectors.index`, exact, ADR-008 amendment), made in a pass after the text model
  (`ingest/photos.py`, ~0.2 s a photo); photo search with its own threshold, `images.min_similarity`
  0.08 (no-answer questions peak at 0.065, right photos start at 0.095). Image questions, nDCG@10:
  0.041 -> 0.913 EN, 0.000 -> 0.902 HE; documents unchanged.*
- [x] **Merging:** text and image result lists are merged by rank (RRF), not by raw score, because
  scores from different models are not comparable. *Done 2026-12-20: `search/photos.py` `blend`
  (k = 60); a file found both ways adds both; a photo found keeps results the no-answer rule
  would hide.*
- [x] **Image names:** an extra short text vector per image for its cleaned file name and folder path
  (the folder often carries the meaning when the file is `IMG_2034`).
  *Done 2026-12-20: photos are in `index.extensions`; each gets one chunk, "Photo taken on <date>"
  or "Photo" (`image` locator), embedded with its cleaned name and folder. Names alone on the
  image questions: nDCG@10 0.041 EN, 0.000 HE (most names are `IMG_####`; short chunks score under
  the no-answer rule's 0.33, so visual search must not be hidden by that rule).*
- [x] **Hebrew queries for images:** only if the evaluation shows the image model is weaker on Hebrew
  than on English, translate the query to English with a small local model, for image search only.
  *Done 2026-12-20: it is (Crossmodal-3600, ADR-008); opus-mt translates a Hebrew query for the
  photo part only, loaded at the first Hebrew photo search (in the app in the background).*
- [x] **UI:** thumbnails, generated at indexing time and cached, and an image filter.
  *Done 2026-12-20: 256 px WebP (~6 KB) in the index database, made from the same decode as the
  vector, capped by `images.thumbnails_mb`; the Images filter shows a grid worked with the arrow
  keys (ADR-008 amendment). The photo vectors stay at 1024: 512 lost ~9 points of Recall@1 on
  Crossmodal-3600 to save 5 MB per 10,000 photos.*
- [x] **One result list** (owner, 2026-12-14, from the external review): images join the existing single result
  list, with thumbnails and the same "why it matched" line. Code files stay unindexed (owner's earlier decision).
  *Done 2026-12-20: photos merge into the list by rank, with a thumbnail and a "picture" reason.
  2026-12-21: a photo joins only when it matches well and clearly matching documents keep the top 3
  (ADR-008 amendment); a Hebrew search shows the English words the photos were searched for.*
- [x] **Evaluation:** fixture photos (self-made, or public domain with the source recorded) and `image`
  queries in English and Hebrew. ADR-008: image model choice. *Done 2026-12-20: 58 public-domain photos,
  60 questions per language; [ADR-008](docs/adr/ADR-008-image-model.md): SigLIP 2 large-256 for photos, plus
  opus-mt-tc-big-he-en translating Hebrew image queries (owner's option A, confirmed on Crossmodal-3600).*
  *2026-12-21: Crossmodal-3600 runs on GitHub like Kol-Zchut (`.github/workflows/crossmodal.yml`,
  `scripts/crossmodal.py`): weekly at night, by hand and before a release, with the product's own
  photo decoding, int8 vectors and translator. The real image model test runs nightly, and the
  portable clean-install test indexes and searches photos.*

**Tests**
- Unit: RRF merge of text and image lists, image-name cleaning, thumbnail cache.
- Integration: the real image model on the fixture photos; a known query finds the right photo in the
  top 3.
- E2E (Playwright): an image query shows the right thumbnail.

**Definition of Done:** image queries in English and Hebrew measured in `Metrics.md`, all tests green,
`v0.10.0`.

---

## Phase 11 — Query understanding
**Goal:** a query like "PDFs from last summer about budgets" or "הסיכומים ששמרתי בחודש שעבר" ("the
summaries I saved last month") becomes filters plus text.

**Tasks**
- [x] **One output structure** (done early, 2026-12-16, next to Phase 7; `ParsedQuery.to_dict()`):
  ```json
  {"text": "...", "category": "document|audio|image|null", "ext": ["pdf"],
   "date_from": "2026-11-01", "date_to": "2026-11-30", "lang": "en"}
  ```
- [x] **Rules layer** (`search/query_parser.py`, word lists in `search/query_words.py`; done early,
  2026-12-16): English and Hebrew dictionaries for file types
  ("slides", "recording", "מצגת", "הקלטה"), relative dates ("yesterday", "last month", "אתמול",
  "לפני שבועיים", "בקיץ שעבר") and absolute ones ("in March 2025", "במרץ 2025"). Everything relative to
  an injected date, so it can be tested.
  Owner's choices: weeks start Sunday; "last month" is the whole previous month; seasons are padded
  so nothing is missed (summer = April–September); a category word means all its extensions
  ("recording" → mp3, wav, m4a…); a word that may be the topic stays search text unless a clear sign
  makes it a filter.
- [ ] ~~**LLM layer** (optional)~~ **Skipped** (owner, 2026-12-16, ADR-010): reconsidered only if the
  Phase 9 usability test shows the rules miss many real queries. Was: `llama-cpp-python` with a small GGUF model (1–3B) that supports both
  languages, with output constrained by a JSON schema or grammar. Fall back to the rules if it fails or
  is slow.
- [x] Date, type and extension filters in SQL (`store/filters.py`: matching files and contents, from
  `files.ext` and `mtime_ns`, local-time whole days; ~18 ms on 100,000 files; done early, 2026-12-16).
- [x] **Parser fixes** (found at the phase start, 2026-12-22: 3 of 253 public test questions got a
  filter, 2 of them a wrong date and 1 odd search text). A date is a filter only next to a clear sign
  that it is about the file ("PDFs from March", "notes from last week", "that I saved last month");
  otherwise it stays search text ("errors in March"). No small words left over ("old photo of a
  bridge"). One filter can be ignored, and its words go back into the text.
- [x] **Type families** (owner, 2026-12-22): a type word also finds related types. "PDF" shows PDFs
  first, then related documents (Word and other text documents); photo, picture and image mean the same.
- [x] Wire the parser and the filters into search (API and CLI), before ranking, in all four searches
  (meaning, words, names, photos).
- [x] **Never hide silently** (owner, 2026-12-22): matching files first, then up to 3 good matches under
  "Outside this filter". A query that is only filters ("PDFs from last week") lists the files newest first.
- [x] The UI shows what was understood ("Type: document · Date: November 2026"), and every filter can be
  removed.
- [x] About 30 filter questions (English and Hebrew) with fixed file dates, in the evaluation and CI.
- [x] ADR-027: how filters behave.
- [x] ADR-010: rules only; an LLM only if measured (2026-12-16).

**Tests**
- Unit: a large table of cases (60+) in English and Hebrew, with a fixed "today". Done: about 140
  practice cases checked against the real date (and every day of 2027–2028), plus an exam set written
  before the parser (`eval/query_parser_cases.yaml`, 42 cases, 42/42); the filter step has its own
  unit tests.
- ~~Integration: the LLM on a subset (marked `slow`).~~ No LLM (ADR-010).
- E2E: a query with a date returns only files in range, and the UI shows the filter.

**Definition of Done:** over 90% accuracy on the case table; the existing quality scores don't drop with
the parser on; the filter questions score better with filters than without; `v0.11.0`.

---

## Phase 12 — OCR (optional)
**Goal:** scanned PDFs, and images that contain text, become searchable like any document (owner's
plan, 2026-12-06).
**Needs:** Phase 10 (the image model) and Phase 6 (the background queue).

**Paused for v0.11.1 (owner, 2026-12-22):** HEIC photos (pi-heif, ADR-028), photos as a grid in every
search, thumbnails before embedding, and Hebrew prefixes in file and folder names. Found by using
the app; OCR goes on after it.
Then v0.11.2 the same day: a folder's name and what to see in it in one search, a larger photo grid,
and an updated app takes over from an older version's indexing process.

**Plan (owner, 2026-12-22)**
- Smart App Control blocks Tesseract's Python package (tesserocr 2.13.0) on the dev machine, and
  RapidOCR has no Hebrew model. The engine to test is **paddleocr-hebrew** (Apache-2.0, ONNX Runtime).
- **A gate first:** go on only if it finds at least 85% of the Hebrew words and takes under 5 seconds a
  page on a laptop CPU. Otherwise stop and ask the owner.
- Order: scanned PDFs, then screenshots and photos of documents.
- **Left out unless the tests show a need:** page-image vectors and look-alike matching.

**Decided (owner, 2026-12-23):** build it, with paddleocr-hebrew's models and our own code instead of
OpenCV (ADR-012). Scanned PDFs came in v0.12.0, screenshots and photos of documents in v0.12.3.

**Closed (owner, 2026-12-24)**, after trying the photo text on real photos. Two tasks weren't built and
moved to [Future additions](#future-additions): page-image vectors and look-alike matching.

**Detection, per page**
- Most PDFs (exported from Word, browsers or billing systems) have a real text layer and go through
  the normal extractor. A scan that already carries an invisible OCR text layer counts as text too.
- A page with no extractable text, or almost none, is marked as scanned. So is a page whose text is
  mostly gibberish (a broken text layer, e.g. a bad font mapping): the same "do these words look
  real?" check as the Phase 1 encoding tie-breaker (`implausible_words`). Until this phase such pages
  stay recorded as "no text" (Phase 1).

**Approach: OCR + one image vector per page**
1. **OCR as the base.** Each scanned page is rendered to an image (pypdfium2) and OCR'd; the text goes
   through the normal pipeline: chunking, embeddings, BM25, result previews and reranking.
   Baseline engine: Tesseract (Apache 2.0, local, `eng` and `heb` language packs). Before choosing,
   research the current open-source OCR engines (the field moves fast; see the Research Radar) and
   compare them on the scanned fixtures. Criteria: accuracy in English and Hebrew, CPU time per
   page, **installs with pip alone**, and **runs under Smart App Control**. Tesseract is a separate
   program (every user must install it, and its `.exe` must pass Smart App Control); the main
   challenger is RapidOCR (PaddleOCR's models on ONNX Runtime, pip-only). ADR-012: OCR engine.
   Rendering pages uses pypdfium2 (no new PDF library); pillow (MIT-CMU) becomes a runtime
   dependency.
2. **One image vector per page,** made with the image model Phase 10 picks (EmbeddingGemma 2,
   jina-clip-v2 or SigLIP 2). Pages stay findable where OCR fails, and one vector per page adds
   negligible storage. If the text model (ADR-005) is a different model from the image model, the
   page-image vectors live in the image index and are merged with the text results by rank, as photos
   are in Phase 10.
3. **OCR confidence** is stored per page; low-confidence pages give more weight to the page-image
   vector in search (in that merge).

**Rejected alternative: image-only document retrieval.** Multi-vector visual document models
(ColPali-style) skip OCR and see layout, tables and charts, but they store hundreds of vectors per page
(against our storage goals), are very heavy on CPU, and produce no text, so BM25, previews and the
reranker can't work.

**Tasks**
- [x] Per-page scanned detection.
- [x] OCR engine research + comparison on the scanned fixtures (ADR-012).
- [x] OCR pipeline: render, OCR, store the text and the per-page confidence **in our database**. The
  user's files are never modified (tools like OCRmyPDF write a text layer into the PDF; we only read).
- Page-image vectors: not built, moved to Future additions.
- [x] OCR runs in a separate low-priority queue (Phase 6), after all regular files are indexed; it is
  the slowest part of indexing. A page limit per file.
- [x] Every chunk keeps its page number in the locator, as for regular PDFs.
- Look-alike matching for OCR errors: not built, moved to Future additions.
- [x] Rendered pages are held to the same memory budget as decoded images (Phase 10).
- [x] Images that contain text (screenshots, photos of documents) are OCR'd too (v0.12.3, ADR-012
  amendment). Their text is searched apart, so thousands of screenshots don't push documents down.
- Comparing several engines on real Hebrew scans: only one could be tested (Tesseract's package is
  blocked by Smart App Control, RapidOCR has no Hebrew). It read 92% of the words on 6 real pages.
  HebOCRBench (printed Modern Hebrew; its answers are withheld and scored by the organizers) is only an optional outside check.

**Tests**
- Fixtures: a fully scanned PDF, a mixed PDF (some text pages, some scanned), and a low-quality scan,
  in English and Hebrew.
- Detection marks only the scanned pages, including a page with a gibberish text layer.
- Known queries find content that exists only in scanned pages.
- With the two moved tasks: planted OCR errors found by look-alike matching, after exact hits; a page
  where OCR fails found through its image vector.
- OCR time per page is measured and recorded in the phase note.

**Definition of Done:** scanned pages are searchable in both languages, OCR time per page recorded,
`v0.12.0`.

---

## Phase 13 — Disk use
**Goal:** the app shows what DeepSearch keeps on the disk and gives back what it doesn't need.

**Changed from "Storage profiles"** (owner, 2026-12-23; ADR-011 amendment). Measured on a real index
of 18,705 files (184 MB, before the text of photos): thumbnails 97 MB, photo vectors 18, text
vectors 15, keyword index 10, stored text ~9, the file list and the rest ~35. An Economy profile
would save an estimated 18 MB of that and costs 2-4 points; Accurate gained nothing there. The
models are ~1.9 GB. The profiles are kept in [Future additions](#future-additions), for people with
gigabytes of plain text.

**Tasks**
- [x] **What takes up space**, in Settings: the size of each part of the index (text, keyword
  index, vectors, thumbnails, the rest) and of each model, with the total.
- [x] **Clean up** button: what `deepsearch compact` does, from the app. It never runs during
  indexing, search works again right after, and it says how much it gave back.
- [x] **Remove old models** (moved here from Phase 14's `models prune`): model versions DeepSearch
  downloaded and no longer uses. Only from a strict list of DeepSearch's own past models, after a
  confirmation that names them and their size; never another program's model.
- [x] ADR-011, README, INSTALL, CHANGELOG, `v0.13.0`.

**Tests**
- Unit: the parts add up to the files' size; an index with no photos or no vectors; a model in use
  or not on the list is never offered or deleted.
- Integration: a clean-up loses nothing (same files, same search results) and is refused during
  indexing; removing a model deletes only its files.
- E2E UI: the sizes show, and both buttons work in the page, with the confirmation.

**Definition of Done:** all three work in the app on Windows and in CI on both systems, `v0.13.0`.

---

## Phase 14 — Polish & release
**Plan (approved by the owner, 2026-12-24).** In this order:
1. Python 3.14. Checked first on the dev machine with Smart App Control on: the signed 3.14.11 build
   loads every compiled package the app ships with.
2. The contents of Excel (`.xlsx`), PowerPoint (`.pptx`) and **CSV** files (added to the plan), with a
   limit per file, so a large table doesn't fill the index. Readers: openpyxl and python-pptx (MIT);
   python-calamine is faster, but Smart App Control blocks it. Search quality is measured before
   and after.
3. ~~Text files that hold a private key are skipped by their content too.~~ Dropped (owner,
   2026-12-24): such a file should be found by what is in it.
4. The app installs, updates and uninstalls itself.
5. Security review. 6. Speed, with targets. 7. Documentation and README. 8. `v1.0.0`.

**Decided: the index isn't encrypted in v1.0.** SQLCipher would cover the database but not the vector
files, and any program running as the same user could get the key. The install guide recommends
Windows' device encryption instead.

- [x] Final **README** (2026-12-26): what it is, demo (GIF or short video), architecture (diagram), ablation table,
  installation, licenses and credit to Mesa and Kensaku.
- [x] **Performance:** profiling of indexing and search, with documented time targets.
  **Done 2026-12-26** (targets approved by the owner): `docs/performance.md`, measured on the public
  v0.15.1 with `scripts/bench_app.py`. Every number is within its target; embedding is 89.5% of the
  indexing time.
  Addition (proposed 2026-12-12, kept by the owner 2026-12-14; from an outside review of v0.2.0):
  re-run Phase 3's indexing profile on the release build. Two more ideas moved to Future additions
  (owner, 2026-12-14, from the external review).
  - [x] **Unload the photo model's text half after 10 minutes without a search** (owner,
    2026-12-24; `models/idle.py`, `images.unload_minutes`). Five rounds in the finished code: it frees
    0.59 GB, and the next search takes 1.2 s for its photo part, or 1.5 s (up to 2.3) when Windows
    no longer has the file in memory, as after a long break.
- [x] **Sort button** (owner, 2026-12-24, from the second Kensaku review; done the same day with the
  new search page): best match (the default), newest, largest or name, with Folder and Date menus
  beside it. Of the 50 best matches, only the good ones are sorted (meaning search is sure, or every
  word is in the name or in one passage), before the list is cut (`search/sorting.py`).
- [x] **Documentation:** `docs/architecture.md` and `docs/evaluation.md` (2026-12-25).
- [x] **Move to Python 3.14** (owner, 2026-12-18, ADR-025): python.org's last signed Windows
  build of 3.12 is 3.12.10, so the portable build misses 3.12's later security fixes. Check that
  every compiled dependency has Windows 3.14 wheels and loads under Smart App Control, re-run all
  tests and both eval baselines (each baseline change in its own commit), then build the zip on
  the 3.14 embeddable Python.
- [x] Basic security review (2026-12-24, ADR-019): paths, local-only listening, and no content leaking into logs.
- [x] **Before anyone else installs it** (owner's open questions, 2026-12-06):
  - ~~more file types: PowerPoint, Excel (MIT-licensed readers) and CSV~~ done (2026-12-24,
    ADR-029); old `.doc` files keep a name-only entry (reading them needs LibreOffice);
  - ~~`build` and `dist` folders are skipped only inside code projects~~ done in Phase 2
    (2026-12-11, `index.build_folders` / `index.project_files`);
  - ~~privacy: skip text files that contain a private-key block~~ dropped (owner, 2026-12-24): the
    names skipped since Phase 1 stay, and such a file is found by its content; the index isn't encrypted (see the plan above);
  - ~~`deepsearch models prune`~~ moved to Phase 13, as a button in Settings (owner, 2026-12-23);
  - packaging: an installer for the desktop app, with code signing (check SignPath Foundation's free
    signing for open-source projects): Smart App Control blocks unsigned programs on other machines.
    Without an installer, `uv tool install` plus `python -m deepsearch` works.
    **Decided for this phase** (owner, 2026-12-23): without waiting for a signature, the app installs
    itself from the zip (the programs stay Python's signed ones): it copies itself to the user's
    programs folder, is listed in Windows' Settings → Apps with an uninstaller that asks about the
    index, and a newer version opened from its zip replaces the old one. "Start with Windows" and
    start-up error messages came earlier, in v0.12.1. **Done** (2026-12-24, ADR-030).
- [x] `v1.0.0` with a GitHub Release (2026-12-26). The installer now also says when there is nothing to update.
- [ ] ~~Vault: project summary, full Interview Prep and a LinkedIn post (draft).~~ **Dropped** (owner, 2026-12-26).

---

## Future additions
Not scheduled; picked up after v1.0 if there is time ([ADR-002](docs/adr/ADR-002-images-core-audio-future.md)).

### ✅ A new name: Unbury — v1.2.0
Owner, 2026-12-28. The Python package and the command stay `deepsearch`.
- [x] The new name and icon in the app, the installer and the guides.
- [x] The installer takes over from an installed DeepSearch: index and settings move, nothing is indexed again
  ([ADR-032](docs/adr/ADR-032-unbury-takes-over-from-deepsearch.md)).
- [x] The repo is `Reefk/Unbury`; new README pictures and demo.

### ✅ Search from AI assistants (MCP) — v1.1.0
Owner, 2026-12-24, from the second Kensaku review. An AI assistant such as Claude or Cursor can search
the index ("find my lease contract") through MCP, the open protocol for giving assistants tools.
- [x] Short plan and ADR first ([ADR-031](docs/adr/ADR-031-search-from-ai-assistants.md)): the official
  library is partly blocked by Smart App Control, so DeepSearch speaks the small part of MCP it needs by
  itself. `deepsearch mcp` passes requests to the running app. For Claude Code and Claude Desktop.
- [x] Read-only tools: search, read the passage around a match, and index status. Nothing that
  changes, opens or deletes files.
- [x] **Off by default**, switched on in Settings, with a choice of folders the assistant may see. The
  limit applies to every tool, after resolving `..` and links. Settings says plainly that the text
  found goes to the assistant, which may run in the cloud.
- [x] Limits on results and text per answer; no query text or file contents in the logs.
- [x] Tests: unit (limits, folder check), integration (each tool; a file outside the chosen folders is
  refused by search and by reading), e2e (a real MCP client session over the test files).
- [x] Tried with Claude Code and the real models, on made-up files (2026-12-26): right answers in English
  and Hebrew; asked to hunt for a file in a folder that wasn't shared, it found nothing.
- [x] One click for Claude Desktop: a button in Settings hands Claude an extension (`.mcpb`), the user confirms.
- [x] Tried by the owner in Claude Desktop, then released as v1.1.0 (2026-12-27).

### Vague searches: test query expansion and HyDE
Owner, 2026-12-24. A common recipe has a small language model rewrite the query in several ways (query
expansion), or write a made-up answer and look for files like it (HyDE), before the search. Neither
was ever measured here. The recipe's other steps were: its way of merging the lists (RRF) is worse
on our sets (ADR-006), and rerankers gain too little for their time (ADR-009).
- [ ] First collect real searches that failed because the words were vague; without them there is
  nothing to test. They are private: they stay in `eval/private/`.
- [ ] Measure each of the two alone against today's search: nDCG@10 on those searches and on the
  existing sets (codes and file names must not get worse), time per search on the CPU, memory and
  download size. Try it also only when the normal search finds no good match, so that most
  searches stay fast.
- [ ] Add one only if the gain is significant and the time acceptable (owner decides). It needs a new
  ADR: ADR-010 rules out a language model for reading queries unless a measured need justifies it.

### Search inside recordings (audio transcription)
Search recordings and videos by what was said in them, in English and Hebrew, and jump to the exact
second. The plan, kept from the earlier roadmap:
- `models/transcriber.py`: `faster-whisper` with per-sentence timestamps; regular Whisper for
  English, an ivrit.ai model for Hebrew; the language is detected from the first seconds.
- Audio and video extractor (mp3, m4a, wav, ogg, opus, mp4, mkv — audio track only).
- Transcript chunks of 30–60 seconds with `locator_kind=seconds`, the full transcript stored for the
  preview, and an audio player that starts at the right second.
- Transcription is the heaviest step: low queue priority, GPU if available, and an off switch.
- `audio` queries in the evaluation set, transcription time per minute of audio, and an ADR on the
  speech-recognition model. Fixtures: a self-made recording or a public-domain clip with its source.

### Often-opened files ("frecency") (moved here from Phase 8, owner, 2026-12-17)
Rank files the user opens often, and opened lately, a little higher. The evaluation sets have no
usage history, so it can't be measured the way every other ranking change is; it needs its own
check (for example a log of the owner's own searches and opens, kept local). The list of opened
files would stay on the PC and be index data (`purge` deletes it).

### Query translation for cross-language search (moved here from Phase 8, owner, 2026-12-17)
Translate the query with a small local translation model (Hebrew <-> English) and search in both
languages. A new model to download and run, so it needs its own decision (license, size, time per
query); ADR-010 rules out an LLM for queries, not a translation model. Where things stood when it
moved: cross-language questions 0.757 nDCG@10 with the Phase 8 route, against about 0.88 for all
questions; bge-m3 reaches 0.872 on them (ADR-005). Measure on a larger cross-language set than
today's 28 questions.

### Moved here in the roadmap reorder (owner, 2026-12-14, from the external review)
- **English analyzer choices** (moved here from Phase 5: English already scores ~0.96 nDCG@10 on the
  fixtures, and the file-name part needs a full re-embedding; earlier moved from Phase 3, owner,
  2026-12-12), measured with the Hebrew ones so that one analyzer decision covers both languages:
  - English BM25 with Snowball stemming (`snowballstemmer`, BSD-3) and with stopwords, against
    today's analyzer (neither);
  - ~~the file name and folder in every chunk vs. only in the first~~ **Measured 2026-12-24, not
    taken:** hybrid nDCG@10 0.839 -> 0.844, within chance (95% range -0.009 to +0.019), and the right
    chunk is in the top 10 less often (79% -> 75%). ADR-004 amendment.
- **Character 3-grams for Hebrew keyword search** (moved here from Phase 5's ablation): FTS5's
  `trigram` tokenizer (no language analysis, tolerates typos, bigger index) vs. language-aware
  analysis. Moved because the trigram index is large and the index should stay small.
- **A static model in the keyword pass** (moved here from Phase 6): a static model (Phase 2) joins
  the keyword pass only if it clearly beats keyword search on `paraphrase` queries.
  Its vectors then live in their own index and are merged by rank (never by score, never mixed with
  the main model's vectors), and a file's static vectors are dropped once its full embedding is
  done. The static-model measurement this relies on was planned for Phase 2 but not run.
  Candidates: potion-multilingual-128M and bekko-static-embedding-v1 (2026; claims the best
  retrieval among static models; license and Hebrew to check).
- **Exact-index memory and speed at 500k–1M chunks** (moved here from Phase 14's performance
  additions; only if needed; ADR-003's "revisit near 1M chunks"): the vectors are float32 in
  memory (~2 KB per chunk at 512 numbers, ~2 GB at 1M chunks). Measured at 500k and 1M chunks: memory-mapped int8 converted in pieces; a SIMD int8
  library (import-tested under Smart App Control first; plain numpy int8 was slower than float32
  in Phase 2); binary vectors for a first pass with int8 rescoring (binary alone cost 3-4
  points). Each library's license recorded in `THIRD_PARTY.md`. The default doesn't change
  without a measurement.
- **OpenVINO as an automatic optional extra** (moved here from Phase 14; research 2026-12-12):
  sentence-transformers reports up to 4.5x with static int8 on Intel CPUs; import-tested under
  Smart App Control first. DirectML is dropped: Microsoft moved new work to Windows ML.

- **HNSW rebuild after heavy churn** (owner, 2026-12-16, from the Phase 6 compaction
  measurement): on random vectors, recall@10 fell 0.80 → 0.70 once every vector had been replaced
  by edits; `rebuilt()` restored 0.78. Measure on real vectors first; if the drift is real, the
  merge rebuilds the graph once the passages replaced since the last rebuild pass a share of the
  index. A rebuild adds on one thread (~2 min per 20,000 passages), so it runs in the worker.

### Rename detection by file ID (moved here from Phase 9, owner, 2026-12-18)
From the Kensaku review (2026-12-07): in the startup scan, a path that vanished and a new one with
the same volume and file ID (`st_dev`, `st_ino`: two new columns in `files`), size and
modification time count as a rename without reading the file. Moved because a rename today costs
only one read of the file for its hash, and its stored text and vectors are kept (ADR-016). The
file ID is a hint, not the identity: it changes on FAT32/exFAT USB drives, network shares, moves
between drives and "safe saves" (Word writes a new file and swaps it in). The content hash stays
the fallback. Tests if built: a rename found by file ID reads no file; a matching file ID with a
different size or time falls back to the hash.

### Fast-indexing model choice (moved here from Phase 9, owner, 2026-12-19)
A smaller model as a "faster indexing" choice in Settings → Index, for a quicker first index on an
ordinary PC. Measured in Phase 9 and not offered for now (ADR-026): the one candidate that kept
quality, Horizon multilingual-embedding-small, was only 2.2-3.5x faster and doubles the vectors on
disk. Pick it up again when a small model passes Phase 2's rule **and** stores no more than
arctic (512 numbers or fewer), or for Phase 13's Economy profile. Built then: the choice saved to
`config.yaml`, switching without a restart (download with progress, then the existing re-embedding
of every file while search goes on, ADR-023 step 9), a one-line trade-off under it (speed,
quality, disk per GB of text), and unit, integration and UI tests.

### Overlapped pipeline (moved here from Phase 9, owner, 2026-12-19)
Hashing, extraction and chunking in the background while the model embeds (a bounded queue,
separate processes for PDFs, the per-file transaction unchanged). Not built: embedding is
~98-99% of indexing time (Phase 3: 97.7% on the owner's folders; Phase 9: 98.9% on the test
files), so it would save about 1-2%. Pick it up again only if embedding gets several times faster
(a smaller model, a GPU) and `deepsearch index --profile` shows the other stages above ~10%.

### Storage profiles (moved here from Phase 13, owner, 2026-12-23)
Not built: on a real index the smaller profile saves about a tenth (ADR-011's last amendment). Pick
it up again for people with gigabytes of plain text. The plan as it was:

**Goal:** at setup, the user picks how much disk space to trade for accuracy. Each profile is a named
bundle of settings that already exist by then. Decision: ADR-011 (owner's request and refinements,
2026-12-06).

**Needs first:** Phase 2's measurements and a Matryoshka-capable embedding model (ADR-005), Phase 3's
chunk-text storage implementations and keyword index, the Phase 4 UI, Phase 6's background
re-indexing and the Phase 8 reranker. That's why this phase comes just before the release.

**Profiles.** The three names are fixed; every number below is a starting value, and the Phase 2 and
Phase 3 measurements set the final ones — including the chunk size: smaller chunks are not assumed
to be more accurate.

| | Economy | Balanced (recommended, default) | Accurate |
|---|---|---|---|
| Chunk size / overlap (tokens) | 512 / 0 | 400 / 50 | ~256 / 64 |
| Vector size | 256 | 512 | the model's full size |
| Number precision | int8 | int8 (the default since Phase 2, ADR-011 amendment) | float16 |
| Chunk text | not stored: only the locator (file + offsets/page) and the reader's version; the text is read from the source file when needed | stored, compressed (zlib first) | stored as is |

Rules: a chunk never exceeds the model's maximum length (e5-small: 512 tokens); vector sizes come from
the model registry's Matryoshka sizes, and a model without them offers only its native size (the
choice is hidden); vectors are re-normalized after shortening; wherever a profile uses HNSW, its
settings pass the ≥ 0.99 recall test (a flat file is exact; ADR-003's proposed amendment). Size and
accuracy estimates are measured on the chosen model and re-measured after any model change (today's
916 bytes per chunk is e5-small's 384 dimensions).

From the Kensaku review (2026-12-07; ADR-011 amendment):
- if Phase 2 adopts a per-file semantic chunk cap (ADR-004), it may differ per profile;
- all profiles use the same model. A static model saves indexing time, not disk, so it isn't
  Economy; if Phase 2 finds one worth offering, it is a separate "fast indexing" choice.

**A second choice next to the profile** (owner, 2026-12-08): whether the keyword index keeps word
positions. The user picks it at setup, with any profile, and sees its size:

| Keyword index | Size per GB of plain text (estimate) | What it gives |
|---|---|---|
| With word positions (default) | ~650 MB | exact phrases in quotes (`"cash flow forecast"`) and words near each other |
| Without word positions | ~300 MB | single words still found; no exact-phrase search |

The estimates come from SQLite FTS5 on the 152 KB test corpus (`detail=full` 0.65 of the text,
`detail=none` 0.30; 2026-12-08), so they are rough: Phase 3 measures both on a larger corpus, and
the setup screen shows the measured values. Changing the choice later rebuilds only the keyword
index, not the vectors.

**Tasks**
- [ ] **Word-position choice** for the keyword index (see above): a setting stored in `meta`, both
  sizes shown in the pre-scan estimate, and a test that phrase search is refused with a clear
  message when positions are off.
- [ ] **Profiles** as named bundles of config settings. The active profile and its settings are
  stored in `meta`; a mismatch with the config triggers the right action (see switching).
- [ ] **Estimate before choosing:** a fast pre-scan counts files by type and size and extracts text
  from a small sample, to estimate the total text and the chunk count per profile. For each profile
  it shows:
  - disk use as a range, as the total: vectors + HNSW graph + stored text + keyword index (its size
    is measured in Phase 3), calibrated with measured bytes per chunk. Stored text is usually the
    largest part, and it doesn't change with the vector size; not storing it doesn't remove the
    keyword index;
  - RAM use (the usearch index can be memory-mapped for search; the indexer needs a writable copy);
  - accuracy against Accurate (Recall@10 and nDCG@10), measured on DeepSearch's own evaluation set per
    model and profile and shipped with the app, not generic numbers. The UI says it may differ on the
    user's files;
  - estimated time for the first indexing.
- [ ] **Switching later:**
  - a smaller vector size or precision is fast: shorten/quantize the stored vectors, re-normalize,
    rebuild the vector index, with no re-embedding;
  - a different chunk size or overlap, or a larger vector size or precision, needs a full re-index,
    in the background with the Phase 6 initial-indexing mechanism.

  The UI says which one applies at the moment of choosing.
- [ ] **UI:** the three profiles in plain words, Balanced marked as recommended; the raw numbers
  (vector size, precision, chunk size) under "Advanced".
- [ ] **Economy reads text from the source file** for previews and for reranking. Built here
  (moved from Phase 3, owner, 2026-12-12) as a third `ChunkTextStore` in `store/chunk_text.py`.
  Handle files that moved or changed, and OneDrive online-only files (show no snippet rather than
  download them):
  - it reranks fewer results (e.g. the top 20; the number is set by measured latency), because each
    one may mean opening a PDF or Word file;
  - the reader's version is stored per file, and a file is re-extracted when it changes (an updated
    PDF library can return slightly different text, which breaks the stored offsets);
  - size + mtime are checked before the stored offsets are used: text from a changed file is never
    shown; a changed or deleted file is re-indexed or skipped, never a crash;
  - an online-only OneDrive file is never read from source (that would download it): its result
    shows the name and location only, and it isn't reranked.

**Tests**
- The full test suite runs on Balanced. CI's model (e5-small) can't shorten vectors, so unit tests
  use a `FakeEmbedder` that declares Matryoshka sizes; the real-model profile runs go to the nightly
  workflow.
- Economy and Accurate: one E2E test each, plus an accuracy measurement on the evaluation set.
- Economy: previews and reranking work with text read from the source file; a changed or deleted
  source file is handled.
- Both switching paths: the fast downgrade re-embeds nothing (counted with `FakeEmbedder`), and a
  chunk-size change re-indexes everything.
- The pre-scan estimate is within a set margin of the real size on the fixture corpus.

**Definition of Done:** the profile choice works end to end on both operating systems, the
per-profile size and accuracy table is in the README and the vault.

### Better search in scans (moved here from Phase 12, owner, 2026-12-24)
Neither was built, because no test showed the need yet (ADR-012).
- [ ] Page-image vectors with the Phase 10 image model; confidence-weighted merging in search.
- [ ] **Look-alike matching for OCR errors** (from the Kensaku review, 2026-12-07): OCR turns
  `INV-2024` into `INV-2O24`. A trigram index over OCR'd text only (so it stays small); query and
  text are folded for look-alike characters (0/O, 1/l/I, 5/S, rn/m; in Hebrew ה/ח, ו/ז/ן, ס/ם,
  ד/ר, ב/כ); each candidate is checked against the raw text and ranked after exact hits.

### Long-term ideas, low priority (owner, 2026-12-14, from the external review)
- Search history.
- Local personalization (stays on the machine).
- Grouping related documents.

---

## Testing strategy (all phases)

| Layer | What is tested | When it runs | Marker |
|---|---|---|---|
| Unit | Pure logic, no models (Fake*) | Every push, Ubuntu + Windows | `unit` |
| Integration | Real components, small models | Every push (with cache) | `integration` |
| E2E CLI/API | Full flow on the fixture corpus | Every push | `e2e` |
| E2E UI | Playwright in a browser | Every push from Phase 4 | `e2e_ui` |
| Quality gate | Eval metrics vs. baseline | Every push from Phase 2 | — |
| Nightly | Full eval, full models | Once a day | `slow` |
| License | No GPL or AGPL | Every push | — |

**Coverage:** a target of 80%+ in `text/`, `search/` and `store/`, and 70%+ overall.

## Git
- Work directly on `main`; push only when local checks are green.
- Commits in Conventional Commits format: `feat(search): add RRF fusion`.
- A commit per completed task, or at most every ~300 changed lines.
- End of each phase: tag `v0.<phase>.0` and a GitHub Release with a summary.
