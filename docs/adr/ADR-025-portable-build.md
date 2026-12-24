# ADR-025 — A portable Windows build on Python's own signed programs; PyTorch optional

- **Status:** accepted
- **Date:** 2026-12-18
- **Phase:** 9
- **Decided by:** the owner (all four choices at the Phase 9 start; Python 3.12.10 after the
  first check)

## Context
Until Phase 9 the only way to run DeepSearch was a developer's: clone the repository, install uv,
`uv sync` (about 1.2 GB) and download the model from the command line. Phase 9's goal is that
someone else installs it on an ordinary Windows PC and finds a file within 10 minutes.

**Smart App Control** (SAC, on by default on new Windows 11 PCs) is the main constraint. It runs
a program only if it is signed by a trusted publisher or has a good reputation in Microsoft's
cloud. Since spring 2026 it can be switched off and on again without reinstalling Windows, but
there is still no "allow this one app" exception (radar, 2026-12-18). A new unsigned `.exe` of
ours would simply be blocked, and free code signing (SignPath) vets projects and stays a v1.0
item.

## Options considered
**What the user downloads**
1. **A portable zip on the python.org embeddable Python** (chosen): Python's own programs,
   signed by the Python Software Foundation, plus the same PyPI packages the dev environment uses.
   Nothing of ours is a program. No installer, nothing to uninstall but a folder.
2. **A PyInstaller (or similar) `.exe`:** one file, but an unsigned bootloader: blocked by SAC.
3. **Briefcase / an MSI:** an unsigned launcher or installer: blocked the same way.
4. **`uv tool install` only:** fine for developers (kept for them), not for others.

**PyTorch**
1. **An optional `[torch]` extra** (chosen): the default engine is ONNX Runtime (ADR-005); torch,
   sentence-transformers, scipy, scikit-learn and sympy take ~700 MB on disk. They are needed only
   for `models.backend: torch`, the reranker's PyTorch engine and the Hebrew lemma mode `model`.
2. **Keep it a default dependency:** simpler, but every user downloads ~1 GB they never run.

**The model**
1. **Downloaded on the first run, with progress** (chosen): a smaller zip, and a user can pick a
   faster model before anything is downloaded. Needs internet once.
2. **In the zip:** works offline, but ~0.6 GB more for everyone. An offline zip only if a tester
   needs it.

**PyPI:** not now (no new account or repository settings); developers install from GitHub.

**Python version** (after the first check): python.org's last Windows build of 3.12 is
**3.12.10** (April 2025); 3.12 now gets source-only security releases.
1. **3.12.10 for v0.9** (chosen): signed, no project change.
2. **Move the project to Python 3.14 now:** current and signed, but every compiled dependency must
   have Windows 3.14 wheels and the tests and baselines must be re-run: its own task, later.

## Decision
The portable build is a zip of the **python.org embeddable Python 3.12.10** (every file signed by
the PSF), the locked runtime packages without PyTorch, and DeepSearch. The user double-clicks
**`DeepSearch.exe`, a copy of the signed `pythonw.exe`**: a signature covers a file's bytes, not
its name. Python's `sitecustomize.py` hook sees it started with no arguments and starts the
desktop app in a normal `pythonw -m deepsearch app` process. **PyTorch is the optional `[torch]`
extra.** The model is downloaded on the first run.

## Evidence
Checked on the owner's PC with **SAC on** (2026-12-18), with every `.exe`, `.dll` and `.pyd`
marked as downloaded from the internet (`Zone.Identifier`, ZoneId=3, as Explorer's "Extract All"
marks them). Control: an unsigned uv launcher, copied and marked the same way, was blocked, so the
check can tell the cases apart.

| What | Result |
|---|---|
| uv's Python (python-build-standalone 3.12.16), not signed | `python.exe` runs; **`pythonw.exe` blocked**, with or without the mark |
| The venv's `Scripts\pythonw.exe` (ADR-022's desktop icon) | **blocked** (it ran on 2026-12-13) |
| python.org embeddable 3.12.10 | every file signed by the PSF; `pythonw.exe` runs with the mark; SQLite 3.49.1 with FTS5 |
| PyPI packages (onnxruntime signed by Microsoft; numpy, usearch, pypdfium2, tokenizers, pydantic-core, hf-xet not signed) | all load with the mark |
| pywebview's .NET part with a marked `Python.Runtime.dll` | **.NET refuses it**; fixed by `pythonw.exe.config` with `loadFromRemoteSources` (the signature stays valid) |
| A `.cmd` starter from the web | **blocked** ("Dangerous file extension from the web") |
| `DeepSearch.exe` (copied `pythonw.exe`) + `sitecustomize.py` | signature valid; window shown, service answering, ~10 s, no crash log |
| Running the app inside `sitecustomize` itself | failed: uvicorn's logging needs `sys.stdout`, which a windowless start doesn't have |
| Index + search without PyTorch (`scripts/smoke_install.py`, arctic, Hebrew folder name) | passes; no "PyTorch was not found" advice |
| Size unpacked | **260 MB** (vs ~1.2 GB for the dev environment) |

## Consequences
- **Nothing of ours needs signing**, and SAC needs no instructions; switching SAC off and on is
  only the fallback in the install guide. If Microsoft's verdict on a package's file changes (as
  it did for uv's `pythonw.exe`), the clean-install test won't see it (CI runners have no SAC), so
  each release is also started once on a PC with SAC on.
- The window starts without a console, so the entry point must give `sys.stdout`/`sys.stderr` a
  place to go when they are `None`.
- `DeepSearch.exe` shows Python's icon; the app's own shortcuts (`deepsearch desktop-icon`, made on
  the first run) show DeepSearch's.
- The zip's Python misses 3.12.11–3.12.16's security fixes until the project moves to Python 3.14
  (a ROADMAP task; the risk is low for a local app that reads the user's own files, but real).
- Developers keep torch through the dev group; CI's `base-install` job checks a default install has
  none and still works.
- The dev desktop icon (ADR-022) points at the venv's `pythonw.exe`, which SAC now blocks: the owner
  uses the portable build, or starts the app with `uv run python -m deepsearch app`.

## How it is built (2026-12-18, task 4)
`scripts/build_portable.py` makes `DeepSearch-<version>-windows-x64.zip`; the `release` workflow
builds it when a release is published, tests it from a folder with a Hebrew name
(`scripts/smoke_install.py` with the zip's own Python) and attaches it to the release.
- **One folder, `DeepSearch`.** `DeepSearch.exe` must sit beside `python312.dll`, so Python's files
  are at the top, where the user sees `DeepSearch.exe` at once; the packages are in `lib`.
  `python312._pth` lists `python312.zip`, `.`, `lib.zip`, `lib` and `import site`, which also keeps the user's
  own site-packages and `PYTHONPATH` out.
- The Python download is checked against its SHA-256; the packages are installed from `uv export`
  of the lock file with `--require-hashes` and `--link-mode copy`.
- **Few files** (2026-12-23): Windows unpacks small files slowly, and v0.12.1 had 13,004. Left out:
  the packages' tests and developer files, and the parts of transformers that can't run without
  PyTorch (the build asks transformers which model folders its tokenizer search opens). The packages
  that are only Python code are in one file, `lib.zip`, which `python312._pth` lists before `lib`.
  Measured on one PC: 5,758 files, a 102 MB zip (was 139), unpacked by `tar` in 24 s (was 49).
- Dropped: the packages' launcher `.exe`s (unsigned, unused), and `direct_url.json` (it would hold
  a path on the build machine). The `.pyc` files are compiled by the zip's own Python, with the
  build folder stripped from the paths they record.
- **Shortcuts on the first start:** the portable app makes its Desktop and Start-menu icons itself
  (`shortcut.first_start`), once per folder: a deleted icon stays deleted; after the folder moves
  they are made again for the new place.

## Amendment, 2026-12-24: Python 3.14 and SQLite's own library (Phase 14)
The zip and the project move to **Python 3.14** (owner, 2026-12-18 and 2026-12-24): python.org still
builds and signs it for Windows, so the zip gets security fixes again.

**SQLite is replaced.** The app and the indexing worker write to one database, and SQLite before
3.51.3 has the WAL-reset bug, a rare race that can damage it (ADR-023; fixed also in 3.50.7 and
3.44.6). Development used a fixed build, but the zip didn't: Python 3.12.10 brings SQLite 3.49.1, and
3.14.11 brings 3.50.4. Both have the bug.

| Option | Result |
|---|---|
| **Python 3.14.11 with sqlite.org's own `sqlite3.dll`, 3.55.0** (chosen) | Loads with Smart App Control on; FTS5 works, Hebrew too |
| Python 3.15.3, whose source tree lists SQLite 3.53.4 | ONNX Runtime, pi-heif and numkong have no 3.15 build yet |
| Leave it and wait for Python | The bug stays in every zip until then |

The library isn't signed, like several packages in the zip (numpy, usearch). Its download is pinned by
SHA-256, and the build stops unless the zip's Python runs that exact version with full-text search.
When Python brings a fixed SQLite, the replacement can go.

**Checked on the dev machine, Smart App Control on,** every `.exe`, `.dll` and `.pyd` marked as
downloaded: Python 3.14.11's programs are signed by the PSF, and every compiled package loads.

**Development.** uv's own Python 3.14 isn't signed and Smart App Control blocks it, so on such a PC
`.venv` is made from python.org's Python. Its SQLite has the bug, and `deepsearch doctor` says so.
CI uses uv's Python 3.14.10, with SQLite 3.54.1.

## Amendment (2026-12-24, Phase 14): no transformers in the zip
**Decision (owner).** The app uses Hugging Face's small `tokenizers` library directly instead of
`transformers`, which only served to load tokenizers. `transformers` and the three libraries only it
needs (kernels, regex, safetensors) move to the `torch` extra. `models/tokenizer.py` does the rest: cutting,
padding, and the translator's SentencePiece files.

**The condition was: exactly the same search.** The vectors in every index were made with
transformers' numbers.
- transformers doesn't run XLM-RoBERTa tokenizers (the default model's, and the CI model's) as their
  `tokenizer.json` says; followed to the letter, 67 of 908 texts came out different, each by a
  line break at its end. With the same first step (split at white space): none.
- `tests/integration/test_tokenizers_model.py` compares both libraries on over 4,000 texts per model, among them Hebrew,
  odd characters, very long texts and random mixtures: identical for both search models, the
  photo model and the translator. It runs on every push (CI model) and nightly (shipped models).
- All 253 test questions with the shipped models, old code against new: the same files, order and
  scores.

**Limits.** The other models in the registries (candidates, rerankers; off by default) were not compared:
run the test on one before using it. The build no longer has to trim transformers.
