# DeepSearch — Roadmap

> Local file search by content and meaning, in Hebrew and English.
> Inspired by [Mesa](https://github.com/biantsh/mesa) (MIT) — ideas only. The code is written from scratch.

## Project goals
1. **Hybrid search** (meaning + words) that works really well in Hebrew and English, including
   cross-lingual search.
2. **Search inside recordings** by what was said, jumping to the exact second.
3. **Measurement:** every improvement is proven with numbers, in an ablation table in the README.
4. **Portfolio project:** clean code, tests, CI/CD, documentation and a demo.

## Principles that don't change
- Everything runs locally: no paid APIs, and files never leave the machine.
- No code copied from Mesa, only ideas. Credit in the README.
- No AGPL or GPL dependencies (e.g. no PyMuPDF). Every dependency is recorded in `THIRD_PARTY.md`.
- Personal files, model weights and `.env` files never go into git.
- A phase isn't done without green tests in CI and an updated Vault.

## Stack
| Area | Choice |
|---|---|
| Language & tooling | Python 3.12, `uv`, `ruff`, `pyright`, `pytest`, `hypothesis`, `pre-commit` |
| Storage | SQLite (WAL mode, FTS5), numpy float16 for vectors |
| Extraction | `pypdfium2`, `python-docx`, `charset-normalizer` |
| Models | `sentence-transformers`, `faster-whisper`, `llama-cpp-python` (Phase 8) |
| Server & UI | FastAPI, Jinja2 + HTMX (no Node build) |
| E2E tests | Playwright (Python), httpx |
| CI/CD | GitHub Actions: Ubuntu + Windows, model cache, nightly eval |

## Phase map

| # | Phase | Main deliverable | Estimate (part-time) | Status |
|---|---|---|---|---|
| 0 | Infrastructure | repo, CI, structure, Vault, test corpus | 3–5 days | 🚧 |
| 1 | Semantic core | `deepsearch index` + `deepsearch search` | 1–2 weeks | ⬜ |
| 2 | Evaluation harness | `deepsearch eval` + quality gate in CI | 1 week | ⬜ |
| 3 | Hebrew layer + hybrid search | BM25 + Hebrew normalization + fusion | 1.5–2 weeks | ⬜ |
| 4 | API + web UI | FastAPI + RTL-aware UI + Playwright | 1–1.5 weeks | ⬜ |
| 5 | Incremental indexing | worker, queue, watcher, deletions | 1 week | ⬜ |
| 6 | Audio transcription | search in speech + jump to the second | 1–1.5 weeks | ⬜ |
| 7 | Reranker | reranking + measured contribution | 1 week | ⬜ |
| 8 | Query understanding | he/en rules + local LLM to JSON | 1–2 weeks | ⬜ |
| 9 | Images & OCR (optional) | text from images and scans | 1–2 weeks | ⬜ |
| 10 | Polish & release | README, demo, performance, v1.0 | 1 week | ⬜ |

Statuses: ⬜ not started · 🚧 in progress · ✅ done

> Estimates assume working alongside studies. The first "something to show" point comes after
> Phase 3, and a strong one after Phase 4.

---

## Phase 0 — Infrastructure
**Goal:** a project skeleton where every push goes through automated checks, and the Vault
documentation is ready.

**Deliverables**
- GitHub repo with `main`, a basic README, LICENSE (MIT) and `.gitignore`.
- Folder structure (see below), `pyproject.toml` with `uv`.
- First CI: lint, type-check and unit tests on Ubuntu and Windows.
- A small synthetic test corpus in Hebrew and English.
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
- [ ] Test corpus: 20–30 short synthetic documents (TXT, MD, DOCX, PDF) in Hebrew, English and mixed,
  including niqqud, prefixes, final letters and numbers. All written from scratch so there are no
  licensing issues.
- [x] `.github/workflows/ci.yml`: matrix of ubuntu-latest + windows-latest, `uv sync`, ruff, pyright, `pytest -m "unit"`.
- [x] `.github/workflows/license-check.yml`: `pip-licenses` that fails on GPL and AGPL.
- [x] `CHANGELOG.md`, `THIRD_PARTY.md`, `docs/adr/ADR-000-template.md`.
- [x] Vault: create `Projects/DeepSearch/` with Overview, Phases, Decisions, Learnings, Log, Metrics, Research Radar and Interview Prep.

**Tests**
- Unit: config loading, FTS5 availability.
- E2E: nothing yet, but `deepsearch --version` runs from the CLI (smoke test).

**Definition of Done:** CI green on both operating systems, tag `v0.0.1`, Vault ready.

**Risks:** Windows specifics (paths, encoding). Deal with them now, not in Phase 5.

---

## Phase 1 — Semantic core
**Goal:** index a folder of documents and search it by meaning from the CLI.

**Deliverables:** `deepsearch index <folder>` and `deepsearch search "<query>" [--top 10]`.

**Tasks**
- [ ] **DB schema** (`store/schema.sql`), including simple migrations based on `meta.schema_version`:
  `files(id, path, ext, category, size, mtime, content_hash, lang, status, error, indexed_at, embed_model)`
  `chunks(id, file_id, ordinal, locator_kind, locator_start, locator_end, text, lang)`
  `meta(key, value)`
- [ ] **Scanner:** walk folders with exclusions (`.git`, `node_modules`, hidden files, size limit) and
  filter by extension.
- [ ] **Extractors** behind one interface, `extract(path) -> list[Segment(text, locator)]`:
  - TXT and MD: encoding detection, including windows-1255.
  - DOCX: paragraphs and tables.
  - PDF: pypdfium2, text per page, plus detection and repair of reversed Hebrew text.
- [ ] **Per-chunk language detection** (`text/lang.py`): ratio of Hebrew to Latin letters, with values
  `he`, `en` or `mixed`.
- [ ] **Chunker:** by paragraph, merging up to ~400 tokens, ~50 tokens of overlap, keeping the locator (page).
- [ ] **Embedder** (`models/embedder.py`): an `Embedder` interface with two implementations:
  - `SentenceTransformerEmbedder`: `query:` and `passage:` prefixes per model, batching, L2 normalization.
  - `FakeEmbedder`: a deterministic vector from a hash, for unit tests without a model.
- [ ] **Model registry:** model name, dimensions, prefixes and license. The initial default model is
  `multilingual-e5-small` (small and fast); the final decision is made in Phase 2.
- [ ] **Vector store** (`store/vectors.py`): a float16 matrix in `.npy` mapped to chunk_id, with add,
  logical delete and compaction.
- [ ] **Semantic search:** embed the query, inner product, top-k chunks, aggregate per file by max, and
  return the locator of the best chunk.
- [ ] **Transactional writes** per file (delete the old, insert the new). If a file fails, the error is
  recorded and indexing continues.
- [ ] **CLI** with `typer`: `index`, `search` and `stats`, with formatted output via `rich`.
- [ ] ADR-001: why numpy and not a vector database. ADR-002: chunking choice.

**Tests**
- Unit: chunker (boundaries, overlap, locator), language detection, every extractor on fixture files,
  vector store (add, delete, search), per-file aggregation.
- Integration: index the fixture corpus with the real small model (marked `@pytest.mark.integration`,
  model in the CI cache).
- E2E: a full run of `deepsearch index fixtures/` then `deepsearch search`, checking that a known query
  returns the right file in the top 3, in Hebrew and in English.

**CI:** an `integration` job with `actions/cache` for the HuggingFace folder, and an `e2e-cli` job.

**Definition of Done:** search in Hebrew and English works on the corpus, all tests green, `v0.1.0`.

**Risks:** reversed Hebrew in PDFs, and model download time in CI (hence the cache and a small model).

---

## Phase 2 — Evaluation harness
**Goal:** every later change is measured in numbers.

**Deliverables:** `deepsearch eval --queries <file> [--config <variant>]`, a Markdown report, and a
quality gate in CI.

**Tasks**
- [ ] `queries.jsonl` format:
  ```json
  {"id": "he-012", "query": "סיכום הרצאה על רשתות נוירונים", "lang": "he",
   "type": "paraphrase", "relevant": {"lectures/nn_summary.pdf": 2, "notes/dl.md": 1}}
  ```
  Types: `keyword`, `paraphrase`, `cross_lingual`, `filter`, `audio` (from the phase that supports it).
- [ ] **Metrics** (`eval/metrics.py`): Recall@k, MRR@10, nDCG@10 (with graded relevance), p50 and p95
  latency, broken down by language and type.
- [ ] **Runner:** runs all queries against a given configuration and produces
  `eval/reports/<date>-<variant>.md` and JSON.
- [ ] **Comparison:** `deepsearch eval compare A.json B.json` shows the delta for each metric.
- [ ] **Fixture queries:** ~40 queries on the fixture corpus (20 Hebrew and 20 English, 8 of them
  cross-lingual). Committed to git.
- [ ] **Private corpus** (outside git, in `eval/private/`): 300–500 of your own files and 100 queries.
  The README numbers come from it.
- [ ] **Embedding model comparison** on the private corpus: e5-small, e5-base or large, BGE-M3,
  EmbeddingGemma. The decision is recorded in ADR-003.
- [ ] `eval/baseline.json`: baseline metrics on the fixture corpus.

**Tests**
- Unit: metrics against hand calculations, including edge cases (no relevant docs, a single relevant
  doc, tied scores).
- Integration: eval on the fixture returns a valid structure.
- E2E: `deepsearch eval` end to end produces a report.

**CI:** a `quality-gate` job that runs eval on the fixture and fails if nDCG@10 or Recall@10 drop by more
than 2 points against the baseline. The baseline is updated only deliberately, in a separate commit with
an explanation.
**Nightly** (`schedule`): full eval with the production model; the report is saved as an artifact.

**Definition of Done:** baseline report, ADR-003 on the embedding model, quality gate active, `v0.2.0`.
In the Vault: `Metrics.md` with the first table.

---

## Phase 3 — Hebrew layer + hybrid search
**Goal:** add lexical search that understands Hebrew, and combine it with semantic search.

**Tasks**
- [ ] **`text/hebrew.py`:**
  - Strip niqqud and cantillation marks (U+0591–U+05C7).
  - Normalize final letters, Hebrew maqaf, geresh and gershayim.
  - **Prefix splitting:** ו/ה/ב/כ/ל/מ/ש and combinations of up to 3 letters, as long as at least 2
    letters remain. All variants go into the index.
  - An exception list for words whose "prefix" is part of the root (e.g. "משה", "בית"), extended
    based on measurement.
- [ ] **`text/english.py`:** lowercasing, Snowball stemming and stopwords (optional, based on measurement).
- [ ] **Numbers and identifiers:** `INV-2024-11` is indexed both as a whole and as parts.
- [ ] **FTS5:** `chunks_fts(norm_text)` with `unicode61 remove_diacritics 2`, and symmetric query
  normalization (each word becomes an OR of its variants).
- [ ] **Lexical search:** BM25 over the top 200 chunks, aggregated per file.
- [ ] **Fusion** (`search/fusion.py`) behind one interface, with three implementations:
  - RRF (k=60).
  - Per-category z-score, with the max of the semantic score and a lexical bonus (idea inspired by Mesa).
  - Linear weighted combination, as a baseline.
- [ ] **Snippets:** ~250 characters around the match, with highlighting that uses the same normalization.
- [ ] **Match explanation** per result: `words`, `meaning` or `both`.
- [ ] **Ablation:** semantic only, BM25 only, BM25 without prefix splitting, hybrid with RRF, and hybrid
  with z-score. The decision is recorded in ADR-004.

**Tests**
- Unit + **property-based (hypothesis)** for normalization: idempotence (`norm(norm(x)) == norm(x)`),
  niqqud robustness (`norm(with niqqud) == norm(without)`), no crash on random Unicode.
- Unit: known Hebrew cases ("ובבית" finds "בית", "וכשהלכתי" finds "הלכתי"), mixed Hebrew-English text,
  numbers.
- Unit: every fusion method on small examples with a known result.
- E2E: queries that succeed only thanks to BM25 (an exact identifier) and only thanks to semantics
  (a paraphrase). Both must appear in the top 3.

**CI:** update the quality-gate baseline, in a separate commit, after the improvement is proven.

**Definition of Done:** a measured improvement over Phase 2, an ablation table in the Vault and README,
`v0.3.0`.
**🎯 Milestone:** from here the project can go on the CV.

---

## Phase 4 — API + web UI
**Goal:** a convenient interface for demos, and E2E tests of the UI.

**Tasks**
- [ ] **FastAPI:**
  ```
  POST /api/search        {query, filters?, top?, rerank?} → results[]
  GET  /api/files/{id}    → metadata
  GET  /api/files/{id}/preview?locator=  → highlighted excerpt
  GET  /api/files/{id}/open → open in the default app (local only)
  POST /api/folders       {path}
  GET  /api/status        → progress, errors, file count
  GET  /healthz
  ```
- [ ] Pydantic models for every request and response, automatic OpenAPI.
- [ ] **Local security:** listen on `127.0.0.1` only, CORS closed, and check that every file path is
  inside the indexed folders (path traversal protection).
- [ ] **UI** (Jinja2 + HTMX): search box, results with snippet, match reason, location and filters.
  `dir="auto"` on all text, and a manual check of mixed Hebrew and English.
- [ ] `deepsearch serve [--port]`.

**Tests**
- Unit: schema validation and path traversal protection.
- Integration: `TestClient` for every endpoint.
- **E2E (Playwright):** open the page, search in Hebrew, correct first result, highlighted snippet,
  correct RTL direction, clicking a result opens the preview, and filtering by type.
- E2E API: a real server running in the background, with httpx against every flow.

**CI:** an `e2e-ui` job that installs Playwright browsers and saves screenshots and traces as artifacts
when a test fails.

**Definition of Done:** a full demo in the browser, Playwright green, `v0.4.0`, and a screenshot in the
README.

---

## Phase 5 — Incremental indexing
**Goal:** the index updates itself when files are added, changed, moved or deleted.

**Tasks**
- [ ] A `jobs(id, path, action, priority, attempts, last_error, created_at)` table.
- [ ] **Diff:** first filter by size and modification time; if those changed, confirm with a content
  hash (xxhash or blake3).
- [ ] **Worker:** a separate process that pulls jobs from the queue, with retries and backoff, marking
  `failed` after 3 attempts.
- [ ] **Watcher** (`watchdog`): wait ~3 seconds until the file is stable, merge duplicate events and
  detect moves. Plus a periodic full scan as a backup.
- [ ] **Deletions:** remove the chunks, vectors and FTS rows.
- [ ] Periodic **compaction** of the vector file.
- [ ] **Priority:** recently opened or changed files first, and flag files embedded with an old model
  for re-indexing.
- [ ] WAL and separate read and write connections, so search works during indexing.
- [ ] `/api/status` shows the queue state.

**Tests**
- Unit: diff (content change vs. time-only change), event merging, backoff.
- Integration: full scenarios of add, change, rename and delete. Check that search reflects each one and
  that there are no "orphans" in the DB or in the vectors.
- E2E: server running, create a new file in the folder, and within X seconds it appears in search via
  the API.
- **Resilience test:** kill the worker mid-indexing and restart it. The DB must stay consistent and the
  work must continue.

**Definition of Done:** all scenarios green on both operating systems, `v0.5.0`.

---

## Phase 6 — Audio transcription
**Goal:** search recordings and videos by what was said in them.

**Tasks**
- [ ] `models/transcriber.py`: `faster-whisper` with per-sentence timestamps, and model choice by
  language (an ivrit.ai model for Hebrew, regular Whisper for English). The language is detected
  automatically from the first seconds.
- [ ] **Audio and video extractor:** mp3, m4a, wav, ogg, opus, mp4 and mkv (audio track only).
- [ ] **Transcript chunking:** merge sentences into 30–60 second chunks, with `locator_kind=seconds`.
- [ ] Store the full transcript for the preview.
- [ ] **Performance:** transcription is the heaviest step, so it gets low queue priority, GPU support if
  available, and an option to turn it off.
- [ ] **UI:** an audio player in the preview that starts at the right second.
- [ ] `audio` queries in the evaluation set, and a measurement of transcription time per minute of
  recording (ADR-005: model choice).

**Tests**
- Unit: merging sentences into chunks, and locators.
- Integration: a short audio file (10–20 seconds) in Hebrew and in English in the fixtures, with a known
  sentence that is transcribed and found.
- E2E (Playwright): search for a spoken sentence, click the result, and check that the player starts at
  the right second (within a reasonable range).

**Note on fixtures:** a self-made recording, or a public-domain clip with its source recorded.
**CI:** the smallest Whisper model in CI (cached), and a full model only in nightly.

**Definition of Done:** speech search works in both languages, `v0.6.0`.

---

## Phase 7 — Reranker
**Tasks**
- [ ] `models/reranker.py`: a multilingual `CrossEncoder` (first candidate: bge-reranker-v2-m3), run on
  the top 30–50 chunks.
- [ ] Final file score by max over chunks after reranking, and a minimum threshold.
- [ ] A `rerank` switch in the API, UI and config.
- [ ] Measure the reranker's contribution per query type, and its time cost (p95), including ADR-006.
- [ ] Cache rerank results for repeated queries.

**Tests:** Unit with `FakeReranker`. Integration with the real model on the fixture. E2E: a case where the
reranker fixes the order (a query with negation or complex phrasing).

**Definition of Done:** a measured improvement, or a reasoned decision to leave it off by default,
`v0.7.0`.

---

## Phase 8 — Query understanding
**Goal:** a query like "הסיכומים ששמרתי בחודש שעבר" ("the summaries I saved last month") or "PDFs from
last summer about budgets" becomes filters plus text.

**Tasks**
- [ ] **One output structure:**
  ```json
  {"text": "...", "category": "document|audio|image|null", "ext": ["pdf"],
   "date_from": "2026-11-01", "date_to": "2026-11-30", "lang": "he"}
  ```
- [ ] **Rules layer** (`search/query_parser.py`): Hebrew and English dictionaries for file types
  ("מצגת", "הקלטה", "slides"), relative dates ("אתמול", "לפני שבועיים", "בקיץ שעבר", "last month") and
  absolute ones ("במרץ 2025"). Everything relative to an injected date, so it can be tested.
- [ ] **LLM layer** (optional): `llama-cpp-python` with a small GGUF model (1–3B) that supports Hebrew,
  with output constrained by a JSON schema or grammar. Fall back to the rules if it fails or is slow.
- [ ] Date, type and extension filters in SQL, before ranking.
- [ ] The UI shows what was understood ("Type: document · Date: November 2026"), and every filter can be
  removed.
- [ ] ADR-007: rules vs. LLM, by accuracy and time cost.

**Tests**
- Unit: a large table of cases (60+) in Hebrew and English, with a fixed "today".
- Integration: the LLM on a subset (marked `slow`).
- E2E: a query with a date returns only files in range, and the UI shows the filter.

**Definition of Done:** over 90% accuracy on the case table, `v0.8.0`.

---

## Phase 9 — Images & OCR (optional)
- [ ] OCR (Tesseract with heb+eng, or RapidOCR) for images and scanned PDFs, with a page limit.
- [ ] OCR text is indexed like a document.
- [ ] (Advanced) visual embeddings with a multimodal model, for searches like "a picture of a dog on the
  beach".
- [ ] Tests: fixture images with known text in both languages.
- [ ] `v0.9.0`.

---

## Phase 10 — Polish & release
- [ ] Final **README**: what it is, demo (GIF or short video), architecture (diagram), ablation table,
  installation, licenses and credit to Mesa.
- [ ] **Performance:** profiling of indexing and search, with documented time targets.
- [ ] **Installation:** `uv tool install` or `pipx`, and model download on first run with progress.
- [ ] **Documentation:** `docs/architecture.md` and `docs/evaluation.md`.
- [ ] Basic security review: paths, local-only listening, and no content leaking into logs.
- [ ] `v1.0.0` with a GitHub Release.
- [ ] Vault: project summary, full Interview Prep and a LinkedIn post (draft).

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
