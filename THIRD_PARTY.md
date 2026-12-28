# Third-party components

Every dependency and model is recorded here **before** it is added. Policy:
- **Code:** no GPL-family licenses (GPL, LGPL, AGPL). The only exceptions are narrow and checked in CI:
  ADR-013 (scipy) and ADR-028 (pi-heif).
- **Models:** non-commercial licenses (such as CC BY-NC 4.0) are allowed, because DeepSearch is a
  personal, non-commercial project (ADR-014). Each model's license and commercial-use flag are
  recorded below and in the model registry. If the project ever becomes commercial, every
  non-commercial model must be replaced, which means a full re-index.

## Python dependencies
| Name | Version | License | Why |
|---|---|---|---|
| typer | 0.29.3 | MIT | CLI framework (`deepsearch` command) |
| rich | 15.0.0 | MIT | Formatted CLI output: progress while indexing, search results, stats (direct dependency since Phase 1 task 10; typer also uses it) |
| pydantic | 2.14.4 | MIT | Validated, typed settings (later: API schemas) |
| pydantic-core | 2.50.5 | MIT | (via pydantic) compiled validation core |
| PyYAML | 6.0.4 | MIT | Reading `config.yaml` |
| annotated-types | 0.8.0 | MIT | (via pydantic) |
| typing-extensions | 4.16.0 | PSF-2.0 | (via pydantic) |
| typing-inspection | 0.4.5 | MIT | (via pydantic) |
| annotated-doc | 0.0.7 | MIT | (via typer) |
| colorama | 0.4.6 | BSD-3-Clause | (via typer) colored output on Windows |
| shellingham | 1.5.4 | ISC | (via typer) shell detection for completion |
| markdown-it-py | 4.3.0 | MIT | (via rich) |
| mdurl | 0.1.2 | MIT | (via markdown-it-py) |
| Pygments | 2.21.0 | BSD-2-Clause | (via rich) syntax highlighting |
| charset-normalizer | 3.5.3 | MIT | Detects the encoding of TXT/MD files that aren't UTF-8 (e.g. cp1252, cp1255). Pure Python. |
| python-docx | 1.2.0 | MIT | Reads Word (.docx) files: paragraphs and tables in document order. Also generates the DOCX test fixtures. |
| openpyxl | 3.1.5 | MIT | Phase 14 (owner, 2026-12-24): reads Excel files (.xlsx, .xlsm). Pure Python. python-calamine is faster, but Smart App Control blocks it (ADR-029). |
| et-xmlfile | 2.0.0 | MIT | (via openpyxl) |
| python-pptx | 1.0.2 | MIT | Phase 14 (owner, 2026-12-24): reads PowerPoint files (.pptx). Pure Python. |
| xlsxwriter | 3.3.7 | BSD-2-Clause | (via python-pptx) for charts, which DeepSearch doesn't make. |
| lxml | 6.2.1 | BSD-3-Clause | (via python-docx, python-pptx) XML handling. Compiled; import-tested under Smart App Control. |
| pillow | 13.0.0 | MIT-CMU | Phase 10 (owner, 2026-12-20): opens photos (jpg, png, webp), reads their EXIF date, makes thumbnails. Was already here for the PDF test fixtures (via reportlab). Compiled; import-tested under Smart App Control (webp and jpg support present). |
| pi-heif | 1.4.0 | BSD-3-Clause; bundles libheif and libde265 (LGPL-3.0) | Opens HEIC photos, what iPhones save (owner, 2026-12-22). The LGPL parts are an approved, narrowly checked exception: **ADR-028**. Its sister package pillow-heif also bundles x265 (GPL-2.0) and is not used. Compiled; import-tested under Smart App Control (2026-12-22). |
| sentencepiece | 0.2.3 | Apache-2.0 | Phase 10 (owner, 2026-12-20): the Hebrew-to-English translator's tokenizer (opus-mt; `models/tokenizer.py`) for Hebrew photo searches. Compiled; import-tested under Smart App Control. |
| numpy | 2.5.5 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 | Vectors (float32 arrays) and their math. Compiled; import-tested under Smart App Control. |
| sentence-transformers | 6.3.0 | Apache-2.0 | **Optional `torch` extra** (ADR-025): the PyTorch engine (`models.backend: torch`) and the reranker's PyTorch engine. Phase 1 D3. |
| torch | 2.15.0+cpu | Apache-2.0 AND BSD-2/3-Clause AND BSL-1.0 AND ISC AND MIT AND Zlib (all permissive) | **Optional `torch` extra** (ADR-025; ~700 MB with scipy, scikit-learn and sympy): the neural-network runtime. CPU-only build from download.pytorch.org (the PyPI Linux build pulls several GB of CUDA). Loads under Smart App Control. |
| transformers | 5.26.0 | Apache-2.0 | **Optional `torch` extra** since 2026-12-24 (ADR-025): the PyTorch engine's models, and the reference our own tokenizer code is tested against. |
| tokenizers | 0.23.3 | Apache-2.0 | The models' tokenizers (`models/tokenizer.py`), and the chunker's token counts. A direct dependency since 2026-12-24, instead of transformers. Compiled; loads under Smart App Control. |
| safetensors | 0.8.0 | Apache-2.0 | (via transformers; `torch` extra only) safe model-weight files |
| huggingface-hub | 2.6.0 | Apache-2.0 | Model download at a pinned revision, local cache. A direct dependency since Phase 9. |
| filelock | 4.3.3 | MIT | (via huggingface-hub, torch) locks the model cache while it is written |
| packaging | 26.4 | Apache-2.0 OR BSD-2-Clause | Reads which libraries each package needs, for the license list in Settings (`ui/credits.py`). A direct dependency since 2026-12-28; before that via huggingface-hub. |
| hf-xet | 1.8.0 | Apache-2.0 | (via huggingface-hub) faster downloads |
| kernels | 0.19.1 | Apache-2.0 | (via transformers; `torch` extra only) faster layers downloaded from the Hugging Face Hub, mostly for GPUs. **Not used:** we load models with `use_kernels=False` (transformers 5.x turns it on by default). Its compiled part (`_rust.pyd`) loaded under Smart App Control until 2026-12-07, then was blocked; transformers accepts only 0.19.x, which always has it. So if it can't be imported, `models/sentence_transformer.py` hides it and models load without it. |
| scipy | 1.18.1 | BSD-3-Clause; bundles the GCC runtime (GPL-3.0-or-later WITH GCC-exception-3.1) and, on Linux, libquadmath (LGPL-2.1-or-later) | (via scikit-learn, sentence-transformers; `torch` extra only). Both bundled licenses are approved, narrowly checked exceptions: **ADR-013**. |
| scikit-learn | 1.9.1 | BSD-3-Clause | (via sentence-transformers; `torch` extra only) |
| joblib | 1.6.0 | BSD-3-Clause | (via scikit-learn; `torch` extra only) |
| threadpoolctl | 3.8.0 | BSD-3-Clause | (via scikit-learn; `torch` extra only) |
| tqdm | 4.70.1 | MPL-2.0 AND MIT | (via huggingface-hub, transformers) progress bars. MPL-2.0 is file-level copyleft, fine unmodified. |
| regex | 2026.12.2 | Apache-2.0 AND CNRI-Python | (via transformers; `torch` extra only) |
| sympy | 1.14.0 | BSD-3-Clause | (via torch; `torch` extra only) |
| mpmath | 1.3.0 | BSD-3-Clause | (via sympy; `torch` extra only) |
| networkx | 3.7 | BSD-3-Clause | (via torch; `torch` extra only) |
| fsspec | 2026.9.0 | BSD-3-Clause | (via torch, huggingface-hub) |
| setuptools | 84.2.1 | MIT | (via torch; `torch` extra only) |
| httpx2 | 2.18.0 | BSD-3-Clause | (via huggingface-hub) HTTP client |
| httpcore2 | 2.18.0 | BSD-3-Clause | (via httpx2) |
| h11 | 0.16.0 | MIT | (via httpcore2) |
| anyio | 4.16.0 | MIT | (via httpx2) |
| idna | 3.21 | BSD-3-Clause | (via httpx2) |
| truststore | 0.10.5 | MIT | (via httpx2) uses the system's certificate store |
| click | 8.5.1 | BSD-3-Clause | (via huggingface-hub) |
| cloudpickle | 3.1.3 | BSD-3-Clause | (via joblib; `torch` extra only) |
| narwhals | 2.30.0 | MIT | (via scikit-learn) |
| tomlkit | 0.15.3 | MIT | (via kernels; `torch` extra only) |
| pypdfium2 | 5.15.2 | BSD-3-Clause OR Apache-2.0 (bundles PDFium: BSD-3-Clause / Apache-2.0) | Reads PDF text per page. Chosen over PyMuPDF, which is AGPL. Compiled; import-tested under Smart App Control. |
| usearch | 2.26.6 | Apache-2.0 | HNSW vector index: real deletes, float16 storage (ADR-003). Compiled. Loaded under Smart App Control until 2026-12-09, then blocked on the dev machine (with numkong); since then DeepSearch falls back to its own exact index when usearch can't be loaded, and CI (no Smart App Control) still requires and tests it. |
| numkong | 7.8.7 | Apache-2.0 | (via usearch) vector math kernels. Compiled; blocked by Smart App Control on the dev machine since 2026-12-09 (see usearch). |
| onnxruntime | 1.32.0 | MIT | The default engine (ADR-005 amendment, 2026-12-11): runs a model's ready-made `.onnx` file on the CPU (Windows, macOS, Linux; x86 and ARM), including int8 versions. Added as an optional extra in task 14 (2026-12-10), required since 2026-12-11. `optimum-onnx` (sentence-transformers' own ONNX route) was not added: every version needs transformers < 4.58, and we use 5.x; the model repositories ship the ONNX files. Compiled; import-tested under Smart App Control (2026-12-10). |
| flatbuffers | 25.12.19 | Apache-2.0 | (via onnxruntime) |
| protobuf | 7.37.0 | BSD-3-Clause | (via onnxruntime) reads the `.onnx` file format |
| fastapi | 0.168.0 | MIT | The local service (`deepsearch serve`, Phase 4): typed endpoints from Pydantic models, automatic OpenAPI. Pure Python; import-tested under Smart App Control (2026-12-12). |
| starlette | 1.10.0 | BSD-3-Clause | (via fastapi) the web framework underneath |
| opentelemetry-api | 1.46.1 | Apache-2.0 | (via fastapi) hooks for tracing; without its SDK, which is not installed, it records and sends nothing |
| annotated-doc | 0.0.7 | MIT | (via fastapi) |
| uvicorn | 0.56.0 | BSD-3-Clause | Runs the local service. Plain `uvicorn`, without the `[standard]` extras (httptools, uvloop, watchfiles are compiled, a Smart App Control risk, and not needed for one local user). |
| Jinja2 | 3.1.6 | BSD-3-Clause | HTML templates for the search page (Phase 4) |
| watchdog | 7.1.1 | Apache-2.0 | The folder watcher (Phase 6 step 5, ADR-023): the system's file events (ReadDirectoryChangesW on Windows, inotify on Linux, FSEvents on macOS), so a saved file is searchable within seconds. Reports dropped events (`EventsLostEvent`), which start a full check. Pure Python with ctypes on Windows; import-tested under Smart App Control (2026-12-15). |
| pywebview | 6.2.1 | BSD-3-Clause | The desktop app's window (`deepsearch app`, ADR-015): shows the search page in Windows' built-in WebView2. Passed the Smart App Control test (2026-12-12). |
| pythonnet | 3.2.1 | MIT | (via pywebview, Windows only) runs .NET (WinForms, WebView2) from Python |
| clr-loader | 0.3.1 | MIT | (via pythonnet) loads the .NET runtime |
| cffi | 2.1.1 | MIT-0 | (via clr-loader) calls C from Python |
| pycparser | 3.12 | BSD-3-Clause | (via cffi) |
| bottle | 0.13.5 | MIT | (via pywebview) its built-in file server; not used (the window loads our own service) |
| proxy-tools | 0.1.0 | MIT | (via pywebview) |
| MarkupSafe | 3.0.4 | BSD-3-Clause | (via Jinja2) HTML escaping; also used directly for folder paths on the page. Its optional compiled part loads under Smart App Control (2026-12-12); it falls back to pure Python if not. |

### Development only
| Name | Version | License | Why |
|---|---|---|---|
| uv_build | 0.13.x | MIT OR Apache-2.0 | Build backend |
| ruff | 0.17.6 | MIT | Lint + format |
| pip-audit | 2.10.1 | Apache-2.0 | Nightly check of the locked libraries for known security holes (owner, 2026-12-24; ADR-019). Runs with `uvx` on GitHub only, not installed here |
| pyright | 1.1.414 | MIT | Static type checking (strict on `text/`, `search/`, `store/`) |
| pytest | 9.2.0 | MIT | Test runner |
| pytest-cov | 7.1.0 | MIT | Coverage |
| pre-commit | 4.7.0 | MIT | Git hook runner |
| httpx | 0.29.0 | BSD-3-Clause | FastAPI's `TestClient` (tests of the local service, Phase 4) |
| playwright | 1.66.0 | Apache-2.0 | Browser tests of the search page (`tests/e2e_ui/`, Phase 4). Bundles a signed `node.exe`; `python -m playwright install chromium` downloads Chromium (BSD-3-Clause) outside the repo. Both ran under Smart App Control (first start 28 s while Windows checked them, then 2 s). **pytest-playwright is not used:** it needs python-slugify, whose dependency text-unidecode is offered under the Artistic licence *or* the GPL, which the licence check refuses; `tests/e2e_ui/conftest.py` has the few fixtures instead. |
| greenlet | 3.5.6 | MIT AND PSF-2.0 | (via playwright) |
| pre-commit-hooks | 6.0.0 | MIT | Whitespace, EOF, large-file, private-key, YAML/TOML checks |
| pip-licenses | (CI only, `uv run --with`) | MIT | License policy check in CI |
| hypothesis | 6.155.7 (pinned) | MPL-2.0 | Property-based tests. MPL-2.0 is file-level copyleft, fine for an unmodified dev tool. Pinned to the last pure-Python release: newer ones ship only a compiled extension that Windows Smart App Control blocks on the dev machine. |
| reportlab | 5.1.3 | BSD (ReportLab open-source license) | Generates the PDF test fixtures. Dev only: DeepSearch reads PDFs, it never writes them. |
| coverage | 7.18.0 | Apache-2.0 | (via pytest-cov) |
| iniconfig | 2.3.1 | MIT | (via pytest) |
| pluggy | 1.7.0 | MIT | (via pytest) plugin system |
| sortedcontainers | 2.4.0 | Apache-2.0 | (via hypothesis) |
| cfgv | 3.5.0 | MIT | (via pre-commit) |
| identify | 2.6.20 | MIT | (via pre-commit) file-type detection |
| nodeenv | 1.12.0 | BSD-3-Clause | (via pre-commit, pyright) |
| virtualenv | 21.16.0 | MIT | (via pre-commit) hook environments |
| distlib | 0.4.4 | PSF-2.0 | (via virtualenv) |
| platformdirs | 4.14.9 | MIT | (via virtualenv) |
| python-discovery | 1.9.10 | MIT | (via virtualenv) |
| ruamel.yaml | 0.19.1 | MIT | (via pre-commit-hooks) YAML checks |

## Vendored files (copied into the repo, not installed)
| Name | Version | License | File | Why |
|---|---|---|---|---|
| htmx | 2.0.11 | 0BSD (Zero-Clause BSD: no conditions) | `src/deepsearch/ui/static/htmx.min.js` | Updates the search page in place without a JavaScript build (Phase 4). From the npm package `htmx.org@2.0.11`; the package's sha512 checked against the registry; file sha256 `d6fdc75f204e6bdefa99b69bf1e6d4ac69b8a364f77929f45c13476b4000f717`. Vendored so the app works offline. |
| Noto Sans Hebrew | Regular, unhinted TTF from notofonts.github.io (2026-12-13) | SIL Open Font License 1.1 (free to use, bundle and ship; the font may not be sold on its own) | `tests/fixtures/fonts/NotoSansHebrew-Regular.ttf`, licence text in `tests/fixtures/fonts/OFL.txt` | Draws the Hebrew in the generated PDF test files (Phase 5): reportlab's built-in fonts have no Hebrew. Test fixtures only, not part of the app. File sha256 `04272f5600d0ec816d31d0df73b23aa8d3501ea359ebe820da31c11ffcf00853`. |
| Fixture photos | 58 photos from Wikimedia Commons (2026-12-20) | CC0 (46) and public domain (12): no conditions | `tests/fixtures/images/photos/`, each photo's page and licence in `tests/fixtures/images/sources.json` | The answers to the image questions (Phase 10). Scaled down and stripped of metadata. Test fixtures only, not part of the app; `tests/unit/test_image_fixtures.py` refuses a photo without a recorded free licence. |

## Shipped in the portable Windows zip (not in the repo)
| Name | Version | License | Why |
|---|---|---|---|
| CPython, Windows embeddable package (python.org) | 3.14.11 (amd64) | PSF-2.0 (its `LICENSE.txt` is in the zip) | The portable build's Python (Phase 9, ADR-025): every program and library in it is signed by the Python Software Foundation, so Smart App Control lets it run. `DeepSearch.exe` is an unchanged copy of its `pythonw.exe`. Downloaded by `scripts/build_portable.py`, file sha256 `516a66eb4ac3e0ae7d3ec16ae637f7857b4e7e50bfd7655a66a3c483cfbc8c47`. The runtime packages above (no PyTorch) go in with their own licence files (`*.dist-info`). |
| SQLite, Windows library (sqlite.org) | 3.55.0 (x64) | Public domain | Replaces the `sqlite3.dll` that comes with Python, which has a bug that can damage the index (ADR-025, amendment of 2026-12-24). Downloaded by `scripts/build_portable.py`, file sha256 `7a33322371a02704554eace07eeb93d05f424533bd58ca4208c982d944e5e046`. |

## Models
| Name | Source | License | Commercial use | Used for |
|---|---|---|---|---|
| multilingual-e5-small | [intfloat/multilingual-e5-small](https://huggingface.co/intfloat/multilingual-e5-small) @ `614241f622f53c4eeff9890bdc4f31cfecc418b3` | MIT | yes | Phase 1 default; since ADR-005 the model of the tests and CI (384 dims, 512 tokens, multilingual incl. Hebrew; small and fast). Registry: `src/deepsearch/models/registry.py`. |
| bge-m3 | [BAAI/bge-m3](https://huggingface.co/BAAI/bge-m3) @ `5617a9f61b028005a4858fdac845db406aefb181` | MIT | yes | Hebrew yardstick for Phase 5 (ADR-005; no Matryoshka, so not the default). 1024 dims, 8k tokens. |
| snowflake-arctic-embed-l-v2.0 | [Snowflake/snowflake-arctic-embed-l-v2.0](https://huggingface.co/Snowflake/snowflake-arctic-embed-l-v2.0) @ `ac6544c8a46e00af67e330e85a9028c66b8cfd9a` | Apache-2.0 | yes | **Default text embedding model** (ADR-005, 2026-12-10): 1024 dims (Matryoshka 256), 8k tokens, 74 languages incl. Hebrew. |
| snowflake-arctic-embed-m-v2.0 | [Snowflake/snowflake-arctic-embed-m-v2.0](https://huggingface.co/Snowflake/snowflake-arctic-embed-m-v2.0) @ `95c2741480856aa9666782eb4afe11959938017f` | Apache-2.0 | yes | Task 14 speed candidate (2026-12-10): arctic-l's smaller sibling, 768 dims (Matryoshka 256), 8k tokens, multilingual. ONNX files only (`onnx_only`): its PyTorch version needs model code from its repository, which wasn't reviewed. |
| granite-embedding-97m-multilingual-r2 | [ibm-granite/granite-embedding-97m-multilingual-r2](https://huggingface.co/ibm-granite/granite-embedding-97m-multilingual-r2) @ `d0638e6c9b1f30388df3fd3187951b547c422883` | Apache-2.0 | yes | Phase 9 fast-indexing candidate (2026-12-18): IBM, 97M, 384 dims, Hebrew among its 52 enhanced languages. ONNX file `onnx/model.onnx` (32-bit, 390 MB: its int8 file drifted and was barely faster). |
| bekko-embedding-v1-a25m | [hotchpotch/bekko-embedding-v1-a25m](https://huggingface.co/hotchpotch/bekko-embedding-v1-a25m) @ `44f0b8af0f487acd0ccf1a7cb7ae7a29a6dfc09c` | MIT | yes | Phase 9 fast-indexing candidate (2026-12-18): pruned mmBERT-small, 25M parameters at work, 384 dims (Matryoshka 256/128). ONNX file `onnx/model.onnx` (199 MB; word table int8). |
| bekko-embedding-v1-a8m | [hotchpotch/bekko-embedding-v1-a8m](https://huggingface.co/hotchpotch/bekko-embedding-v1-a8m) @ `c721113d59a1d91b447450324f51c4b3332c924a` | MIT | yes | Phase 9 fast-indexing candidate (2026-12-18): bekko's 4-layer sibling (8M at work), same files. |
| multilingual-embedding-small | [Horizon-Labs/multilingual-embedding-small](https://huggingface.co/Horizon-Labs/multilingual-embedding-small) @ `4537dda17aa65ff07d6af46f83ceb327ff329dd4` | Apache-2.0 | yes | Phase 9 fast-indexing candidate (2026-12-18): mmBERT-small distilled from bge-m3, 1024 dims, 512 tokens. ONNX file `onnx/model_quantized.onnx` (269 MB) gives the finished vector (`onnx_pooled`). |
| dictabert-lex | [dicta-il/dictabert-lex](https://huggingface.co/dicta-il/dictabert-lex) @ `91b97a6125732f1c0dda7b479e48050b0fd01ab4` | CC BY 4.0 (credit: Shmidman et al., "MRL Parsing Without Tears: The Case of Hebrew", 2024, DICTA) | yes | Phase 5 option B for Hebrew keyword search, ablation only (`search.hebrew_prefixes: model`): each word's lemma in context. Loaded with the standard `transformers` BERT class, so no code from the model page runs; our own decoding follows the model card. Its `use_lexicon` mode is **not** used: it needs the dicta-il/wordlist data, CC BY-NC 4.0. `src/deepsearch/models/hebrew_lemmas.py`. |
| mmarco-mMiniLMv2-L12-H384-v1 (reranker) | [cross-encoder/mmarco-mMiniLMv2-L12-H384-v1](https://huggingface.co/cross-encoder/mmarco-mMiniLMv2-L12-H384-v1) @ `1427fd652930e4ba29e8149678df786c240d8825` | Apache-2.0 | yes | Phase 8 reranker candidate, measured and not used (ADR-009); the reranker stays off by default: the usual small multilingual baseline (118M), int8 ONNX file. Registry: `src/deepsearch/models/reranker.py`. |
| lupe-multilingual-reranker-small (reranker) | [syntriq/lupe-multilingual-reranker-small](https://huggingface.co/syntriq/lupe-multilingual-reranker-small) @ `b61c95d623db5627c7839911f91b2c9542871de7` | Apache-2.0 | yes | Phase 8 candidate, measurement only: mmBERT-small (141M), Hebrew among its 36 training languages; int8 ONNX file. |
| multilingual-reranker-small (reranker) | [Horizon-Labs/multilingual-reranker-small](https://huggingface.co/Horizon-Labs/multilingual-reranker-small) @ `71cee4be46041e0d204350b57189e5903fe735e1` | Apache-2.0 | yes | Phase 8 candidate, measurement only: mmBERT-small (141M) distilled from Qwen3-Reranker-4B; int8 ONNX file. |
| multilingual-reranker-base (reranker) | [Horizon-Labs/multilingual-reranker-base](https://huggingface.co/Horizon-Labs/multilingual-reranker-base) @ `c042e782046f935509a3caf6d70867c3d758427c` | Apache-2.0 | yes | Phase 8 candidate, measurement only: mmBERT-base (308M); int8 ONNX file. |
| gte-multilingual-reranker-base (reranker, ONNX export) | [onnx-community/gte-multilingual-reranker-base](https://huggingface.co/onnx-community/gte-multilingual-reranker-base) @ `ee64367e35a2db0da46bb6497e13a18f8bd585cb` | Apache-2.0 (Alibaba-NLP/gte-multilingual-reranker-base's license; the export repo states none) | yes | Phase 8 candidate, measurement only: Alibaba's mGTE reranker (306M), 70+ languages; int8 ONNX file, so no code from Alibaba's repository runs. |
| bge-reranker-v2-m3 (reranker) | [BAAI/bge-reranker-v2-m3](https://huggingface.co/BAAI/bge-reranker-v2-m3) @ `953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e` | Apache-2.0 | yes | Phase 8 quality yardstick only (568M, PyTorch): the best score a reranker could give, not a candidate for a CPU app (owner, 2026-12-17). |
| siglip2-large-patch16-256 (image model, ONNX export) | [onnx-community/siglip2-large-patch16-256-ONNX](https://huggingface.co/onnx-community/siglip2-large-patch16-256-ONNX) @ `c03fb63ddd5f` (from [google/siglip2-large-patch16-256](https://huggingface.co/google/siglip2-large-patch16-256) @ `787800c8990e`) | Apache-2.0 (Google's model; the export repo states none) | yes | **Image search** (ADR-008, owner 2026-12-20): photos and image queries in one 1024-dim space. int8 files `onnx/vision_model_int8.onnx` (319 MB) and `onnx/text_model_int8.onnx` (568 MB); no PyTorch needed. |
| opus-mt-tc-big-he-en (translator, ONNX export) | [OpenVoiceOS-Model-Exports/opus-mt-tc-big-he-en-onnx](https://huggingface.co/OpenVoiceOS-Model-Exports/opus-mt-tc-big-he-en-onnx) @ `7e4fa5edaff9` (from [Helsinki-NLP/opus-mt-tc-big-he-en](https://huggingface.co/Helsinki-NLP/opus-mt-tc-big-he-en) @ `134c5a850dca`) | CC BY 4.0 (credit: Helsinki-NLP, OPUS-MT; Tiedemann and Thottingal, "OPUS-MT — Building open translation services for the World", EAMT 2020) | yes | **Hebrew image queries** (ADR-008): translates a Hebrew query to English for image search only (SigLIP 2 is weak in Hebrew). int8 folder `int8/`: only `encoder_model.onnx` (139 MB) and `decoder_model.onnx` (226 MB) are downloaded, ~365 MB; our own greedy loop without a key-value cache, 23-97 ms a short query. |
| paddleocr-hebrew (page reader, ONNX) | [Rivok/paddleocr-hebrew](https://huggingface.co/Rivok/paddleocr-hebrew) @ `2df59d5205b3` (from [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR)) | Apache-2.0 | yes | **Text in scanned PDFs, photos and screenshots** (ADR-012, owner 2026-12-23): `word-det/det.onnx` (5 MB) finds the words, `server-svtrv2/ctc.onnx` (74 MB) reads them. Run by our own code (`models/page_reader.py`); its Python package isn't used, because it needs OpenCV (FFmpeg, LGPL). Most of our small table of abbreviations comes from it. |
| siglip2 base-224 / base-256 / base-384 / so400m-256, jina-clip-v2, EmbeddingGemma 2 (ONNX exports) | onnx-community and jinaai pages on Hugging Face | Apache-2.0; jina-clip-v2 CC BY-NC 4.0 | — | Phase 10 image-model candidates, measurement only (ADR-008). Not used. |

## Evaluation data (downloaded, never committed or shipped)
| Name | Source | License | Used for |
|---|---|---|---|
| Webiks Hebrew RAGbot KolZchut Paragraph Corpus v1.0 | [NNLP-IL/Webiks-Hebrew-RAGbot-KolZchut-Paragraph-Corpus](https://github.com/NNLP-IL/Webiks-Hebrew-RAGbot-KolZchut-Paragraph-Corpus) (Google Drive file linked there) | **CC BY-NC-SA 2.5** (non-commercial, share-alike) | Phase 5 public Hebrew benchmark: 24,487 Kol-Zchut paragraphs. **Evaluation only**: `scripts/kolzchut.py` downloads it into `data/benchmarks/kolzchut/` (git-ignored). Re-check the licence if DeepSearch ever becomes a product. `src/deepsearch/eval/kolzchut.py`. |
| Webiks Hebrew RAGbot KolZchut QA Training DataSet v0.1 | [NNLP-IL/Webiks-Hebrew-RAGbot-KolZchut-QA-Training-DataSet](https://github.com/NNLP-IL/Webiks-Hebrew-RAGbot-KolZchut-QA-Training-DataSet) (Google Drive file linked there) | CC BY 4.0 (credit: Webiks for MAFAT / NNLP-IL) | The benchmark's 3,890 human-written questions (2,950 different), each paired with its answering paragraph. Same folder, same script. |
| Crossmodal-3600 | [google/crossmodal-3600](https://google.github.io/crossmodal-3600/) (captions zip; photos from the Open Images bucket) | CC BY 4.0 (credit: Thapliyal et al., "Crossmodal-3600: A Massively Multilingual Multimodal Evaluation Dataset", EMNLP 2022); the photos are Open Images, CC BY 2.0 | Phase 10 public image benchmark (ADR-008): 3,600 photos with human captions in 36 languages including Hebrew. **Evaluation only**, downloaded at run time by `scripts/crossmodal.py` (locally into the git-ignored `data/`, on GitHub into the runner's cache), never committed; reports hold only scores. |

## Inspiration (no code used)
- [Mesa](https://github.com/biantsh/mesa) — MIT. Ideas only (hybrid search, per-category z-score
  normalization, per-chunk locators, blended query vectors). If any implementation ends up closely
  mirroring a specific Mesa function, it is marked in a code comment and Mesa's MIT notice is added here.
- [Kensaku](https://github.com/yjid/kensaku) — MIT. Ideas only, adopted on 2026-12-07 (ROADMAP
  Phases 1–12): measuring exact search against HNSW, never indexing files that hold secrets, a
  fast file-name tier, a cap on vectors per file, OCR look-alike matching. If code is ever copied,
  Kensaku's MIT notice is added here.
