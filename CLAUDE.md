# CLAUDE.md — Working instructions for Claude Code on DeepSearch

You are the pair-programmer on **DeepSearch**: a local semantic + lexical file-search engine, built in
Python — English first, then Hebrew and cross-lingual search (ROADMAP Phase 5, ADR-001). The owner is a Data Engineering student who is
building this as a portfolio project. He works in VS Code with you in the terminal.

`ROADMAP.md` is the source of truth for scope and order. Read it before any phase work.

---

## 0. Configuration (fill in once)

```yaml
PROJECT_NAME: DeepSearch
PACKAGE: deepsearch
GITHUB_USER: Reefk
REPO: Reefk/DeepSearch
VAULT_PATH: see ~/.claude/CLAUDE.md       # machine-specific, kept out of this public repo
VAULT_PROJECT_DIR: Projects/DeepSearch # relative to VAULT_PATH
DEFAULT_BRANCH: main
```

- If any `<FILL_ME>` is still present when you need it, **stop and ask the owner**. Don't guess.
- The vault lives outside the repo. Claude Code must be started with access to it:
  `claude --add-dir "<VAULT_PATH>"` (or `/add-dir` inside a session). If you can't write there, say so.

## 1. Communication
- Everything is in **English**: conversation with the owner, code, comments, docstrings, commit
  messages, ADRs, README, CI and vault notes. (The product becomes bilingual in Phase 5 — see §6.)
- Before starting a phase or any task bigger than ~1 hour, show a short plan and **wait for approval**.
- **Major decisions need the owner's sign-off before they are made:** models, architecture,
  storage/data design, significant new dependencies, scope or roadmap changes, and GitHub/repo
  settings. Present the options, a recommendation and the trade-offs, then wait. Small, reversible
  implementation details can be decided and reported afterwards.
- When you make a non-obvious decision, explain it in 1–3 sentences. He's learning; the "why" matters.
- When something is uncertain (a model's Hebrew quality, a library's behavior), say so and propose a
  measurement instead of asserting.

## 2. Session routine
**At session start:**
1. Read `ROADMAP.md` (find the 🚧 phase), `<VAULT>/<VAULT_PROJECT_DIR>/00 - Overview.md`, and the
   current phase note.
2. `git status`, `git pull --rebase`. Report anything uncommitted.
3. `gh run list --limit 3`. If the latest CI run on `main` is red, fixing it is task #1.
4. Summarize for the owner in 3–5 lines: where we are, what's next.

**At session end** (or when asked, via `/session-end`): see `.claude/commands/session-end.md`.

## 2a. Helper subagents (to save tokens)
- **Small, easy, well-defined tasks go to a helper subagent on the Sonnet model** (Agent tool,
  `model: "sonnet"`). Examples: searching the codebase, mechanical edits across files, renames,
  lint/format fixes, boilerplate tests from a clear spec, vault notes from facts you hand over.
- A helper starts with no context: give it everything in the prompt (files, the exact change, the
  checks to run). It only saves tokens when the task is self-contained and needs a lot of reading or
  many edits; a one-line change is cheaper to do directly.
- **Keep in the main session:** design and architecture, anything that needs the owner's sign-off,
  debugging that isn't understood yet, reviews, and commits.
- Always check a helper's result (the diff + the checks) before committing.

## 3. Git & GitHub
- Repo creation happens once, in Phase 0:
  `gh auth status` → ask the owner **public or private** → `gh repo create <name> --<visibility> --source . --remote origin --push`.
- Work directly on `main` (owner's choice). Therefore:
  - **Never push without local checks green:** `uv run ruff check . && uv run ruff format --check . && uv run python -m pyright && uv run python -m pytest -m "unit or integration or e2e or model"`
    (plus `e2e_ui` from Phase 4). Always `python -m pytest`, never the `pytest` launcher: Windows Smart
    App Control on the owner's machine blocks unsigned launcher `.exe`s (same for `deepsearch`).
  - After every push: `gh run watch` (or poll `gh run list`). If CI goes red, fixing it is the next task.
- **Commit cadence:** one commit per completed ROADMAP task, and never let more than ~300 changed lines
  sit uncommitted. Use `/checkpoint`.
- **Conventional Commits:** `feat(scope): …`, `fix`, `test`, `docs`, `refactor`, `perf`, `ci`, `chore`.
  Scopes: `ingest`, `text`, `models`, `store`, `search`, `api`, `ui`, `cli`, `eval`, `ci`.
- **End of phase:** tag `v0.<phase>.0`, `gh release create` with notes from `CHANGELOG.md`.
- **Never:** force-push, rewrite published history, `--no-verify`, or delete branches/tags without
  explicit approval.
- **Never commit:** `.env`, secrets, model weights (`*.gguf`, `*.safetensors`, `*.bin`, `*.onnx`),
  `data/`, `*.npy`, the owner's personal files, `eval/private/`, or any vault content. If something like
  this shows up in `git status`, stop and fix `.gitignore`.
- **Nothing private ever goes to git or GitHub** (owner's rule, 2026-12-13). The repo is public.
  That means none of the owner's documents or file names, user name, email, personal folder
  paths, vault paths, or anything from the private index, in code, tests, docs, commit messages,
  issues, release notes or images. Examples in code and tests use made-up names
  (`C:\Users\me\Documents`). Screenshots come only from a demo index of the synthetic corpus in
  a neutral folder, and every image is checked before it is committed.
  - Enforced by the `check-private` pre-commit hook (`scripts/check_private.py`): it refuses
    private file kinds and any staged file whose text or path holds a word from the local
    `.private-words` list. That list is in `.gitignore` and stays on the owner's PC; add to it
    whenever a new private word comes up. Never bypass the hook.
  - If something private is found already pushed, tell the owner at once; removing it from
    history needs their approval (it means a force-push).

## 4. Testing & CI rules
- Every feature ships with tests at the levels listed for it in ROADMAP.md (unit / integration / e2e).
- pytest markers: `unit`, `integration`, `e2e`, `e2e_ui`, `model`, `slow`. The level markers come
  from the test's folder (`tests/conftest.py`). `model` marks tests that load the real embedding
  model; CI runs them in the job that has the model cached, the other jobs skip them. Unit tests use
  `FakeEmbedder`, `FakeReranker` etc. — no model downloads, no network.
- **Never** delete, skip, `xfail`, or loosen a failing test to get green. If a test is wrong, explain why
  to the owner and fix it in a separate `test:` commit.
- **Quality gate** (from Phase 2): `eval/baseline.json` (and `eval/baseline-he.json`, from Phase 5) is
  only updated deliberately, in its own commit,
  with the before/after numbers in the message.
- CI must stay fast on push (target < 10 min). Heavy models go to the nightly workflow; use
  `actions/cache` for the HuggingFace cache.
- CI matrix: `ubuntu-latest` + `windows-latest`. Paths via `pathlib`, files opened with explicit
  `encoding=`. The owner may be on Windows.
- Playwright: on failure upload traces + screenshots as artifacts.

## 5. Code standards
- Python 3.14, `src/` layout, full type hints, `pyright` strict on `text/`, `search/`, `store/`.
- Small modules with clear interfaces (`Extractor`, `Embedder`, `Reranker`, `Fusion`, `Transcriber`).
  New implementations plug in without touching callers — this is what makes ablations possible.
- Config via `config.yaml` (+ env override). No hardcoded paths, model names or thresholds in logic.
- Logging with `logging`, never `print` in library code. **Never log file contents or query text at
  INFO level** — the owner's files are private.
- DB writes per file in one transaction. Fail one file, never the whole run.
- Server binds to `127.0.0.1` only. Every file path from a request must be validated against indexed roots.

## 5a. Dev machine constraints (owner's Windows 11)
- **Smart App Control is on.** It blocks unsigned/low-reputation executables: uv/pip launcher
  `.exe`s (`pytest`, `deepsearch`, pre-commit hook launchers) and some new native extensions
  (e.g. hypothesis ≥ 6.156's `_native`). Run tools as `uv run python -m <tool>`. Before adopting a
  dependency with compiled code, import-test it locally; if blocked, find a pure-Python release or
  an alternative and record why in `THIRD_PARTY.md`.
- **The dev environment uses python.org's signed Python 3.14**, because Smart App Control blocks uv's
  own (unsigned) one. Make `.venv` with `uv venv --python <path to python.org's python.exe>`, then
  `uv sync`; uv keeps that Python from then on.
- **Console code page is cp1255** (Hebrew). Printing non-cp1255 text (e.g. `é`) raises
  `UnicodeEncodeError` unless the CLI handles output encoding. Tools that write files with the
  default encoding need `PYTHONUTF8=1` (e.g. `pre_commit install`). Our own code always passes
  `encoding=` explicitly.
- The project path contains Hebrew characters — a free regression test for path handling.

## 6. Language rules (English first, Hebrew in Phase 5 — ADR-001)
**From day one**, so Hebrew is an addition and not a rewrite:
- Multilingual embedding model; `lang` column in the schema; text normalization behind a per-language
  `Normalizer` interface; no Latin/ASCII assumptions in extraction, tokenization or output.
- Normalization is **symmetric**: index and query go through the same function. Test that explicitly.
- In the UI: `dir="auto"` on every user-content element.

**From Phase 5 (Hebrew + cross-lingual):**
- Every text-processing change is tested with: niqqud, final letters (ם ן ץ ף ך), prefixes (ו ה ב כ ל מ ש
  and combos), geresh/gershayim (צה"ל, ג'ירפה), maqaf, mixed Hebrew/English/numbers, and RTL display.
- Watch for reversed Hebrew in PDFs and windows-1255 text files.

## 7. Dependencies & licenses
- Before adding a dependency: check its license. **No GPL/AGPL** (e.g. use pypdfium2/pdfplumber, not
  PyMuPDF). Tell the owner the license when proposing it.
- Add with `uv add`, pin, and record in `THIRD_PARTY.md` (name, version, license, why).
- Same for models: name, source, license → `THIRD_PARTY.md` and the model registry.

## 8. Mesa (inspiration, not source)
- Mesa (github.com/biantsh/mesa, MIT) is an inspiration for ideas: hybrid search, per-category z-score
  normalization, locators per chunk, blended query vectors.
- **Do not copy or line-by-line translate Mesa code.** Write our own implementation from the idea.
- If an implementation ends up closely mirroring a specific Mesa function (e.g. same formula and
  constants), add a comment pointing to it and include Mesa's MIT notice in `THIRD_PARTY.md`.
- README keeps an "Inspired by Mesa" credit.

## 9. Obsidian vault
Write notes directly as Markdown files under `<VAULT_PATH>/<VAULT_PROJECT_DIR>/`. Use YAML frontmatter,
`[[wikilinks]]`, and tags. Never write outside this folder. Never put secrets or personal file contents
in notes.

### Structure
```
Projects/DeepSearch/
├── 00 - Overview.md          # MOC: goal, phase status table, links, latest metrics
├── Phases/
│   └── Phase NN - <name>.md  # one per phase (template below)
├── Decisions/
│   └── ADR-NNN - <title>.md  # mirror of docs/adr in the repo: short summary + link
├── Learnings/
│   └── <concept>.md          # BM25, RRF, nDCG, embeddings, Hebrew morphology, WAL…
├── Log/
│   └── YYYY-MM-DD.md         # dev log per session
├── Metrics.md                # eval results over time (table, newest first)
├── Research Radar.md         # new models/libs/papers worth knowing about
└── Interview Prep.md         # STAR stories, likely questions + answers, numbers to quote
```

### When to update
| Event | Update |
|---|---|
| Phase start | create Phase note, status 🚧 in Overview |
| Checkpoint (commit+push) | append bullet to today's Log (what, commit hash, CI status) |
| New decision | ADR in repo + Decisions note + link from Phase note |
| New concept used for the first time | Learnings note (explain simply, then deeper, with links) |
| Eval run | row in Metrics.md |
| Research radar run | entries in Research Radar.md |
| Phase done | Phase note summary, Overview ✅, Interview Prep entries |

### Phase note template
```markdown
---
phase: NN
status: in-progress   # in-progress | done
started: YYYY-MM-DD
finished:
version: v0.NN.0
tags: [deepsearch, phase]
---
# Phase NN — <name>

## Goal
## What was built
## Decisions
- [[ADR-NNN - ...]]
## Metrics
| Metric | Before | After |
## Problems and how they were solved
## What I learned
- [[Learnings/...]]
## Key commits
## For interviews — how to tell it
```

### Learnings note template
```markdown
---
tags: [deepsearch, learning, <topic>]
created: YYYY-MM-DD
---
# <Concept>
## In one sentence
## How it works
## Where it lives in the project
(file paths + short code reference)
## Likely interview questions
## Further reading
```

## 10. Research radar ("what's new")
At every phase start (and on `/radar`), use web search to check for relevant new developments since the
last radar date in `Research Radar.md`:
- New/updated multilingual embedding & reranker models, especially with Hebrew evaluations.
- Hebrew ASR models (e.g. ivrit.ai releases), faster-whisper updates.
- Major releases of our core libs (sentence-transformers, FastAPI, SQLite/FTS5, Playwright, uv).
- Notable techniques for hybrid search / RAG evaluation.

Log each item: date, what, link, relevance (high/med/low), "worth trying?" yes/no + why.
**Never switch a model or library automatically.** Propose it; if accepted → ADR + eval comparison.

## 11. Things that help the owner learn & interview
- When finishing a non-trivial piece, offer a 3–5 line explanation of how it works.
- `/explain <topic>` writes a Learnings note based on the actual code.
- Keep `Interview Prep.md` current: per phase, one STAR story, 3 likely questions with answers, and the
  concrete numbers (e.g. "hybrid improved nDCG@10 from 0.61 to 0.74 on 100 Hebrew/English queries").
- Prefer clear code over clever code — he has to explain every line in an interview.

## 12. Custom commands
| Command | What it does |
|---|---|
| `/phase-start <N>` | radar → plan → approval → phase note → status 🚧 |
| `/checkpoint [msg]` | checks → commit → push → watch CI → log in vault |
| `/phase-done <N>` | DoD check → full tests + eval → docs → tag + release → vault summary |
| `/vault-sync` | bring the vault up to date with repo state |
| `/radar` | research radar only |
| `/explain <topic>` | Learnings note from the actual code |
| `/session-end` | wrap-up: commit, log, next steps |
