# Third-party components

Every dependency and model is recorded here **before** it is added. Policy:
- **Code:** no GPL-family licenses (GPL, LGPL, AGPL). The only exception is narrow and checked in CI:
  ADR-013.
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
| lxml | 6.2.1 | BSD-3-Clause | (via python-docx) XML handling. Compiled; import-tested under Smart App Control. |
| numpy | 2.5.5 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 | Vectors (float32 arrays) and their math. Compiled; import-tested under Smart App Control. |
| sentence-transformers | 6.3.0 | Apache-2.0 | Runs the embedding models (pooling, batching, normalization). Phase 1 D3. |
| torch | 2.15.0+cpu | Apache-2.0 AND BSD-2/3-Clause AND BSL-1.0 AND ISC AND MIT AND Zlib (all permissive) | The neural-network runtime. CPU-only build from download.pytorch.org (the PyPI Linux build pulls several GB of CUDA). Loads under Smart App Control. |
| transformers | 5.26.0 | Apache-2.0 | (via sentence-transformers) model code and tokenizers |
| tokenizers | 0.23.3 | Apache-2.0 | (via transformers) fast tokenizers; also counts tokens for the chunker |
| safetensors | 0.8.0 | Apache-2.0 | (via transformers) safe model-weight files |
| huggingface-hub | 2.6.0 | Apache-2.0 | (via sentence-transformers) model download at a pinned revision, local cache |
| filelock | 4.3.3 | MIT | (via huggingface-hub, torch) locks the model cache while it is written |
| packaging | 26.4 | Apache-2.0 OR BSD-2-Clause | (via huggingface-hub, transformers, kernels) version checks |
| hf-xet | 1.8.0 | Apache-2.0 | (via huggingface-hub) faster downloads |
| kernels | 0.19.1 | Apache-2.0 | (via transformers) faster layers downloaded from the Hugging Face Hub, mostly for GPUs. **Not used:** we load models with `use_kernels=False` (transformers 5.x turns it on by default). Its compiled part (`_rust.pyd`) loaded under Smart App Control until 2026-12-07, then was blocked; transformers accepts only 0.19.x, which always has it. So if it can't be imported, `models/sentence_transformer.py` hides it and models load without it. |
| scipy | 1.18.1 | BSD-3-Clause; bundles the GCC runtime (GPL-3.0-or-later WITH GCC-exception-3.1) and, on Linux, libquadmath (LGPL-2.1-or-later) | (via scikit-learn, sentence-transformers). Both bundled licenses are approved, narrowly checked exceptions: **ADR-013**. |
| scikit-learn | 1.9.1 | BSD-3-Clause | (via sentence-transformers) |
| joblib | 1.6.0 | BSD-3-Clause | (via scikit-learn) |
| threadpoolctl | 3.8.0 | BSD-3-Clause | (via scikit-learn) |
| tqdm | 4.70.1 | MPL-2.0 AND MIT | (via sentence-transformers) progress bars. MPL-2.0 is file-level copyleft, fine unmodified. |
| regex | 2026.12.2 | Apache-2.0 AND CNRI-Python | (via transformers) |
| sympy | 1.14.0 | BSD-3-Clause | (via torch) |
| mpmath | 1.3.0 | BSD-3-Clause | (via sympy) |
| networkx | 3.7 | BSD-3-Clause | (via torch) |
| Jinja2 | 3.1.6 | BSD-3-Clause | (via torch) |
| MarkupSafe | 3.0.4 | BSD-3-Clause | (via Jinja2) |
| fsspec | 2026.9.0 | BSD-3-Clause | (via torch, huggingface-hub) |
| setuptools | 84.2.1 | MIT | (via torch) |
| httpx2 | 2.18.0 | BSD-3-Clause | (via huggingface-hub) HTTP client |
| httpcore2 | 2.18.0 | BSD-3-Clause | (via httpx2) |
| h11 | 0.16.0 | MIT | (via httpcore2) |
| anyio | 4.16.0 | MIT | (via httpx2) |
| idna | 3.21 | BSD-3-Clause | (via httpx2) |
| truststore | 0.10.5 | MIT | (via httpx2) uses the system's certificate store |
| click | 8.5.1 | BSD-3-Clause | (via huggingface-hub) |
| cloudpickle | 3.1.3 | BSD-3-Clause | (via joblib) |
| narwhals | 2.30.0 | MIT | (via scikit-learn) |
| tomlkit | 0.15.3 | MIT | (via kernels) |
| pypdfium2 | 5.15.2 | BSD-3-Clause OR Apache-2.0 (bundles PDFium: BSD-3-Clause / Apache-2.0) | Reads PDF text per page. Chosen over PyMuPDF, which is AGPL. Compiled; import-tested under Smart App Control. |
| usearch | 2.26.6 | Apache-2.0 | HNSW vector index: real deletes, float16 storage (ADR-003). Compiled. Loaded under Smart App Control until 2026-12-09, then blocked on the dev machine (with numkong); since then DeepSearch falls back to its own exact index when usearch can't be loaded, and CI (no Smart App Control) still requires and tests it. |
| numkong | 7.8.7 | Apache-2.0 | (via usearch) vector math kernels. Compiled; blocked by Smart App Control on the dev machine since 2026-12-09 (see usearch). |

### Development only
| Name | Version | License | Why |
|---|---|---|---|
| uv_build | 0.13.x | MIT OR Apache-2.0 | Build backend |
| ruff | 0.17.6 | MIT | Lint + format |
| pyright | 1.1.414 | MIT | Static type checking (strict on `text/`, `search/`, `store/`) |
| pytest | 9.2.0 | MIT | Test runner |
| pytest-cov | 7.1.0 | MIT | Coverage |
| pre-commit | 4.7.0 | MIT | Git hook runner |
| pre-commit-hooks | 6.0.0 | MIT | Whitespace, EOF, large-file, private-key, YAML/TOML checks |
| pip-licenses | (CI only, `uv run --with`) | MIT | License policy check in CI |
| hypothesis | 6.155.7 (pinned) | MPL-2.0 | Property-based tests. MPL-2.0 is file-level copyleft, fine for an unmodified dev tool. Pinned to the last pure-Python release: newer ones ship only a compiled extension that Windows Smart App Control blocks on the dev machine. |
| reportlab | 5.1.3 | BSD (ReportLab open-source license) | Generates the PDF test fixtures. Dev only: DeepSearch reads PDFs, it never writes them. |
| pillow | 13.0.0 | MIT-CMU | (via reportlab) image support. Compiled; import-tested under Smart App Control. |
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

## Models
| Name | Source | License | Commercial use | Used for |
|---|---|---|---|---|
| multilingual-e5-small | [intfloat/multilingual-e5-small](https://huggingface.co/intfloat/multilingual-e5-small) @ `614241f622f53c4eeff9890bdc4f31cfecc418b3` | MIT | yes | Default text embedding model in Phase 1 (384 dims, 512 tokens, multilingual incl. Hebrew). Registry: `src/deepsearch/models/registry.py`. Final choice in Phase 2. |
| multilingual-e5-large-instruct | [intfloat/multilingual-e5-large-instruct](https://huggingface.co/intfloat/multilingual-e5-large-instruct) @ `274baa43b0e13e37fafa6428dbc7938e62e5c439` | MIT | yes | Phase 2 comparison candidate: Hebrew yardstick (no Matryoshka). 1024 dims, 512 tokens. |
| bge-m3 | [BAAI/bge-m3](https://huggingface.co/BAAI/bge-m3) @ `5617a9f61b028005a4858fdac845db406aefb181` | MIT | yes | Phase 2 comparison candidate: Hebrew yardstick (no Matryoshka). 1024 dims, 8k tokens. |
| snowflake-arctic-embed-l-v2.0 | [Snowflake/snowflake-arctic-embed-l-v2.0](https://huggingface.co/Snowflake/snowflake-arctic-embed-l-v2.0) @ `ac6544c8a46e00af67e330e85a9028c66b8cfd9a` | Apache-2.0 | yes | Phase 2 comparison candidate: 1024 dims (Matryoshka 256), 8k tokens, 74 languages incl. Hebrew. |
| Qwen3-Embedding-0.6B | [Qwen/Qwen3-Embedding-0.6B](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B) @ `97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3` | Apache-2.0 | yes | Phase 2 comparison candidate: 1024 dims (Matryoshka), 32k tokens. |
| Nemotron-3-Embed-1B | [nvidia/Nemotron-3-Embed-1B-BF16](https://huggingface.co/nvidia/Nemotron-3-Embed-1B-BF16) @ `0cdc5d16d358570653f9cbc2cff1f15cdf47cbdb` | OpenMDW-1.1 | yes | Phase 2 comparison candidate: 2048 dims (slice to 1024/512), 32k tokens. |
| jina-embeddings-v5-text-small (retrieval) | [jinaai/jina-embeddings-v5-text-small-retrieval](https://huggingface.co/jinaai/jina-embeddings-v5-text-small-retrieval) @ `6856e76bb72982e58de0620458a4e8b3614da340` | CC-BY-NC-4.0 | **no** (allowed by ADR-014) | Phase 2 comparison candidate: 1024 dims (Matryoshka down to 32), 32k tokens. |
| granite-embedding-311m-multilingual-r2 | [ibm-granite/granite-embedding-311m-multilingual-r2](https://huggingface.co/ibm-granite/granite-embedding-311m-multilingual-r2) @ `44399559930365213510b1ee2eb15ded83374f0e` | Apache-2.0 | yes | Phase 2 comparison candidate: 768 dims (Matryoshka 512–128), 32k tokens, Hebrew among 52 trained languages. |
| pplx-embed-v1-0.6b | [perplexity-ai/pplx-embed-v1-0.6b](https://huggingface.co/perplexity-ai/pplx-embed-v1-0.6b) @ `2c4d510dd4a732063c31a0f70193e35067b51fd8` | MIT | yes | Phase 2 comparison candidate: 1024 dims, native int8, 32k tokens. Runs its own code (`trust_remote_code`), reviewed at this revision. |

## Inspiration (no code used)
- [Mesa](https://github.com/biantsh/mesa) — MIT. Ideas only (hybrid search, per-category z-score
  normalization, per-chunk locators, blended query vectors). If any implementation ends up closely
  mirroring a specific Mesa function, it is marked in a code comment and Mesa's MIT notice is added here.
- [Kensaku](https://github.com/yjid/kensaku) — MIT. Ideas only, adopted on 2026-12-07 (ROADMAP
  Phases 1–12): measuring exact search against HNSW, never indexing files that hold secrets, a
  fast file-name tier, a cap on vectors per file, OCR look-alike matching. If code is ever copied,
  Kensaku's MIT notice is added here.
