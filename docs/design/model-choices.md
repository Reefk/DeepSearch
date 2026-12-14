# DeepSearch – Design Decisions

> **Status:** the owner's design doc (2026-12-05), kept as written. It was reviewed against current
> sources, and the outcome is in [ROADMAP.md](../../ROADMAP.md) and
> [ADR-002](../adr/ADR-002-images-core-audio-future.md). Where this doc and the roadmap differ, the
> roadmap wins: for example pypdfium2 instead of PyMuPDF (AGPL), SQLite FTS5 instead of bm25s or
> Tantivy, an HNSW library chosen in ADR-003 instead of LanceDB or Chroma, and image search as Phase 10
> (Phase 6 until the 2026-12-14 roadmap reorder).

Local semantic search over the files on a computer, in Hebrew and English. A query like "a dog running in a field" is turned into a vector and compared against vectors of the files (documents and images), returning the closest matches.

Everything here is a starting point. The final choice for each component should come from the project's own evaluation set (see the last section).

---

## 1. Core Principles

- **Shared vector space.** A text query can only find an image if the text and the image are embedded into the same vector space. This drives the model choice.
- **One multilingual setup, not separate Hebrew and English pipelines.** A single multilingual model handles Hebrew, English, mixed files (Hebrew notes full of English terms) and cross-language search (a Hebrew query finding an English document). Separate models would create two incompatible vector spaces and require language routing.
- **Commercial-friendly licenses only.** Build only on models that allow commercial use from day one, so the index never has to be rebuilt if DeepSearch becomes a product.
- **Fully local.** No internet connection and no paid API at runtime.

---

## 2. Architecture

### Indexing (runs ahead of time, in the background)

1. **Scan** – Walk the selected folders. Store path, size, modified time and content hash per file in SQLite.
2. **Extract** – Per file type: text from PDF and Word, OCR for scanned PDFs, the raw image for image files. Files with no extractable content (executables, archives) are indexed by name only.
3. **Chunk** – Split long text into overlapping chunks (about one or two paragraphs each). An image stays a single unit.
4. **Embed** – Turn each chunk and each image into a vector, normalized to length 1.
5. **Store** – Save each vector with the file ID, chunk position, and model name and version, in a local vector database with an HNSW index.

### Search (runs on every query)

1. **Embed the query** with the exact same model(s) used for indexing, marked as a query rather than a document.
2. **Nearest-neighbor search** using cosine similarity (a dot product, since vectors are normalized), through the HNSW index.
3. **Merge to file level** – Several matching chunks from the same file become one result with the best score. Text and image result lists are merged by rank (Reciprocal Rank Fusion), not by raw score, because scores from different models are not comparable.
4. **Rerank** the top candidates with a cross-encoder reranker (optional but recommended).
5. **Display** – Thumbnail for images, highlighted snippet for documents. Click opens the file.

---

## 3. Indexing Modes

Both modes call the same "index this file" function. Only the trigger differs.

### Initial indexing (on install)

- Runs in the background at low priority. Can pause on battery or when the user is active.
- **Resumable:** every finished file is recorded in SQLite, so a shutdown mid-way resumes from the next file.
- **Prioritized:** user folders first (Documents, Desktop, Pictures), and recently modified files first, so search is useful within minutes.
- **Search works during indexing**, over whatever is already indexed, with a progress indicator.

### Incremental updates (on file changes)

A file system watcher (e.g. `watchdog`) handles events:

- **New file:** index it.
- **Modified file:** compare the hash. If the content did not actually change, do nothing. Otherwise delete the old vectors and re-index.
- **Deleted file:** delete its vectors.
- **Renamed or moved file:** update only the path and name. Do not re-embed the content (the hash matches). Update only the filename vector.
- **Debounce:** wait a few seconds after the last change before indexing, since apps like Word save many times. Ignore temp files (e.g. names starting with `~$`).

### Reconciliation scan

The watcher misses changes made while the app is closed, and sometimes drops events. On every startup and once a day, compare size and modified time for every file against SQLite and send any mismatches to the same index function. No embedding happens during the scan itself, so it takes seconds to minutes.

### Full re-index

Required when the embedding model or vector size changes, because old and new vectors are not comparable. The stored model name and version let the app detect this and re-index in the background using the initial-indexing mechanism.

---

## 4. Model Choices (Commercial Stack)

- **File content (Hebrew + English):** **Qwen3-Embedding-0.6B** (Apache 2.0) or **Nemotron-3-Embed-1B** (commercial use allowed). Pick by the Hebrew evaluation. Nemotron's family scored best in an independent Hebrew retrieval test, but that test used the 8B model.
- **Images:** **EmbeddingGemma 2** (Apache 2.0, 740M). One model for text, images, audio and video in a single 768-dim space, runs on CPU. Fallback: **SigLIP 2** (Apache 2.0).
- **File and folder names:** No separate model. Clean the name (replace `_` and `-` with spaces, split camelCase) and prepend it, with the folder path, to each file's first chunk. For images, store an extra short text vector of name + folder, since the folder name often carries meaning even when the filename is `IMG_2034`. Also index names in BM25.
- **Query:** Same model(s) as indexing, using the query mode (query prefix or `encode_query`). Forgetting this silently hurts accuracy.
- **Hebrew:** No separate Hebrew model. In the Hebrew Semantic Retrieval Challenge (MAFAT), the winning solution was built mainly on multilingual models, with a Hebrew-only model at a low weight.
- **Vector size:** 512 dimensions (Matryoshka truncation), stored as float16.
- **Reranking:** **bge-reranker-v2-m3** (Apache 2.0) on the top 50 candidates.
- **Keyword search:** BM25 at about 15% weight in the hybrid score. Catches exact names, numbers and IDs that vectors miss.
- **Guarding against wrong results:** A minimum score threshold. Below it, show "No results found" instead of the least-bad match.

### Simplest starting option

EmbeddingGemma 2 for both text and images (one model, one space, Apache 2.0). It is the weakest of the text options, so replace only the text model if the evaluation shows a gap.

### Baselines to beat

multilingual-e5-large / multilingual-e5-large-instruct (MIT) and bge-m3 (MIT). Older but proven on Hebrew retrieval.

---

## 5. Jina Models vs Commercial Alternatives

Jina models (jina-embeddings-v5, jina-clip-v2, jina-reranker-v3) are CC-BY-NC 4.0: fine for a personal or portfolio project, not allowed for a commercial product without a paid license. Scores below are from general multilingual benchmarks, not Hebrew-specific ones, so they show direction rather than a final answer.

### Text (reference: jina-embeddings-v5-text-small, MMTEB mean ≈ 67.7)

| Model | License | MMTEB mean | MMTEB retrieval | Notes |
|---|---|---|---|---|
| Qwen3-Embedding-0.6B | Apache 2.0 | 64.3 | 64.6 | About 3 points lower on average, retrieval on par. Larger Qwen was weak in one Hebrew test. |
| multilingual-e5-large-instruct | MIT | 63.2 | 57.1 | Weaker retrieval, but its family underpinned the Hebrew challenge winner. |
| EmbeddingGemma 2 | Apache 2.0 | 61.4 | – | About 6 points lower, but also handles images. |
| Nemotron-3-Embed-1B | Commercial use allowed | – | – | No public MMTEB score found. Strongest family in the Hebrew test. |

### Images (reference: jina-clip-v2)

No direct head-to-head comparison found, so the gap cannot be quantified.

- **EmbeddingGemma 2:** 65.4 on multilingual retrieval (MIEB lite), vs 52.9 for multilingual SigLIP. 65.45 on XM3600 text-to-image. Newer than jina-clip-v2, so it may not be weaker at all.
- **SigLIP 2:** Strong multilingual results with a single model.
- **Qwen3-VL-Embedding-2B:** Strongest image retrieval, but Hebrew is not listed and it is heavy for CPU.

### Reranking (reference: jina-reranker-v3)

| Model | BEIR (mostly English) | MIRACL (multilingual) |
|---|---|---|
| jina-reranker-v3 | 61.94 | 66.83 |
| bge-reranker-v2-m3 | 56.51 | 69.32 |

No loss for Hebrew: bge-reranker-v2-m3 is better on the multilingual benchmark.

**Conclusion:** A fully commercial stack costs about 3 points on the general text average, likely nothing on reranking, and an unknown (possibly zero) amount on images. Choosing the right model for Hebrew matters more than any leaderboard gap.

---

## 6. Hebrew and Keyword Search

Vector search is combined. Only BM25 needs language-aware handling, because Hebrew prefixes make "הכלב", "לכלב" and "וכשהכלב" different tokens. Two options:

- **Language-aware analysis:** Detect each chunk's language and apply a matching analyzer (prefix stripping for Hebrew, stemming for English).
- **Character n-grams:** Index 3-character sequences. Works for both languages without special analysis and tolerates typos, at the cost of a larger index.

Store the detected language of each chunk as metadata. It costs almost nothing and allows a language filter later.

If the image model turns out weaker on Hebrew than English, translate the query to English for image search only, with a small local translation model. Do this only if the evaluation shows it is needed.

---

## 7. Storage Estimate

Vector size = number of vectors × dimensions × bytes per value. At 1024 dimensions in float32, each vector is about 4 KB. Size depends on file types, not raw disk usage.

- **Images:** one vector per image. 100 GB of 4 MB photos ≈ 25,000 images ≈ 100 MB.
- **PDF and Word:** most of the file is images, fonts and layout. About 3 GB of plain text yields roughly 1.5–2 million chunks ≈ 6–8 GB.
- **Plain text or code only:** worst case, can exceed the source size. Rare on a personal computer.
- **Video, archives, executables:** zero (unless sampling video frames).
- **Extra:** HNSW index adds about 5–10%. Stored chunk text (for snippets and BM25) is about the size of the extracted text.

**Final range for 100 GB of typical personal files:** 0.5–10 GB, most likely 2–5 GB (1024 dims, float32, including index and chunk text). With float16: about 0.25–5 GB. At the chosen 512 dims, roughly half again.

Further reductions: int8 quantization (×4 smaller), binary quantization (×32, then rescore top candidates with full vectors), fewer Matryoshka dimensions, larger chunks.

---

## 8. Search Latency

Estimates for a laptop CPU without a GPU, about 2 million vectors:

- **Query embedding:** 20–150 ms (the heaviest step).
- **HNSW vector search:** 1–10 ms. (Brute force without an index: 100–300 ms.)
- **Metadata from SQLite:** a few ms.
- **Merging:** under 1 ms.
- **Thumbnails:** tens of ms, unless cached at indexing time.

**Without reranking:** about 0.1–0.3 s, feels instant.
**With reranking on CPU:** about 1–2 s. Show fast results first and re-order when reranking finishes.

**Important:** loading the models takes several seconds. Keep a background service running with the models loaded, and have the UI send queries to it.

Vector size barely affects search speed. It mainly affects storage and RAM. Speed depends on model size.

---

## 9. Running Fully Offline

All of the above runs locally with no internet and no paid API. All models are open-weight and all other components are open-source libraries.

**Needs internet once:**
- Downloading the models from Hugging Face (e.g. about 1.5 GB for EmbeddingGemma 2 in float16, about 1 GB for the reranker).
- Accepting license terms on Hugging Face for some models (e.g. the Gemma family).
- Installing Python packages with pip.

**To truly run offline:**
- Set `HF_HUB_OFFLINE=1` or load models from a local path, so libraries stop checking for updates.
- Models that need `trust_remote_code` (e.g. Nemotron) download Python code with the weights. Pin a specific revision so the model never changes unexpectedly.
- To distribute DeepSearch to others without internet, bundle the model files with the installer.

**Local components:**
- Vector database: LanceDB or Chroma (file-based, no server). With plain FAISS, keep metadata separately in SQLite.
- Metadata: SQLite.
- BM25: `bm25s` or Tantivy.
- Text extraction: PyMuPDF for PDF, python-docx for Word.
- OCR: Tesseract with the Hebrew language pack.

**Cost:** zero. **Hardware:** runs on a regular CPU. Initial indexing is slow (can take hours). Search is fast.

---

## 10. Evaluation

- Build a test set of a few dozen queries, half Hebrew and half English, covering documents and images, each with its known correct files.
- Measure Recall@10 and nDCG@10 for each model choice and for 256, 512 and full-size vectors.
- Compare against the baselines (multilingual-e5-large, bge-m3).
- Replace only the component that underperforms.
- Leaderboard rankings do not reliably predict Hebrew performance. Measure on your own data.

---

## 11. Build Order

1. **Text only, end to end:** scan, extract, chunk, embed, store, search, with tests.
2. **Images:** add the multilingual image model.
3. **Quality:** hybrid search (BM25), reranking, score threshold.
4. **Incremental updates:** file watcher, debounce, reconciliation scan.

Each phase is a working product and its own commit to `main`.
