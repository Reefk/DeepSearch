# ADR-008 — Image search: SigLIP 2 large for photos, a small translator for Hebrew image queries

- **Status:** accepted
- **Date:** 2026-12-20
- **Phase:** 10

## Context
Phase 10 adds search inside photos: a text query ("a dog running in a field") must find the photo
`IMG_2034.jpg` even when its name says nothing. That needs a model that puts text and images in
**one vector space**. Decided at the phase start (owner, 2026-12-20): arctic-embed-l-v2.0 stays the
model for documents, and a separate image model handles photos and, for image search only, the
query (D1); the two result lists are merged by rank (RRF).

Constraints: local and CPU only; runs on ordinary laptops, not only the owner's; no PyTorch needed
(it is optional since ADR-025), so the model must have a working ONNX export; no GPL/AGPL; Hebrew
and English queries. No candidate publishes Hebrew image-search scores, so they were measured here.

## Options considered
All int8 ONNX, laptop CPU, the 58 fixture photos (`tests/fixtures/images/photos/`) and 57 answered
image questions per language (`eval/queries/images-en.jsonl`, `images-he.jsonl`).

| Model | Seconds per photo | EN top-1 | HE top-1 | Download | Notes |
|---|---|---|---|---|---|
| EmbeddingGemma 2 (280 image tokens) | 9.1 | 100% | 77.6% | ~0.5 GB | the best Hebrew without help, far too slow to index |
| EmbeddingGemma 2 (70 image tokens) | 1.9–2.6 | 100% | 77.6% | ~0.5 GB | still ~10× slower than SigLIP 2 |
| jina-clip-v2 | 3.8 | 93.1% | 67.2% | | CC BY-NC 4.0; preprocessing needs code from its page |
| SigLIP 2 base-224 | 0.068 | 89.7% | 60.3% | ~0.38 GB | |
| SigLIP 2 base-256 / base-384 | 0.071 / 0.175 | 91.4% / 87.9% | 51.7% / 53.4% | | no gain over base-224 |
| **SigLIP 2 large-256** | **0.204** | **100%** | 39.7% | ~0.89 GB | weak Hebrew on its own |
| SigLIP 2 so400m-256 | 0.251 | 77.6% | 34.5% | | probably hurt by int8 |

Every SigLIP 2 model is weaker in Hebrew than in English, so the ROADMAP's fallback was tried: the
Hebrew query is translated to English with a small local model, for image search only.
opus-mt-tc-big-he-en (int8 ONNX, greedy decoding, our own ~40-line loop) translates a short query
in a median **154 ms**. With translated Hebrew queries: base-224 top-1 84.5%, **large-256 top-1
96.6%** (nDCG@10 0.969).

Three options were put to the owner:
- **A.** SigLIP 2 large-256 + the translator for Hebrew image queries (~1.25 GB to download).
- **B.** SigLIP 2 base-224 + the translator (~0.75 GB): 3× faster to index, lower quality.
- **C.** EmbeddingGemma 2, no translator (~0.5 GB): best Hebrew alone, ~10–40× slower to index.

## Decision
**A** (owner, 2026-12-20): `onnx-community/siglip2-large-patch16-256-ONNX` embeds photos and image
queries (1024 dims); Hebrew image queries are first translated to English by
`opus-mt-tc-big-he-en` (int8 ONNX). Document search is unchanged. The owner asked for a
Crossmodal-3600 check before this ADR; it confirmed A (below).

## Evidence
**Crossmodal-3600** (3,600 photos from 36 countries, human captions, CC BY 4.0; downloaded for the
check, never committed). Each photo's first caption is the question, all 3,600 photos are the
candidates, so it is much harder than the fixtures. Recall@k = the right photo is in the top k.

| | large-256 R@1 / R@5 / R@10 | base-224 R@1 / R@5 / R@10 |
|---|---|---|
| English captions, all 3,600 | **0.523 / 0.783 / 0.854** | 0.311 / 0.556 / 0.651 |
| Hebrew captions, all 3,600 | 0.045 / 0.114 / 0.152 | 0.084 / 0.186 / 0.249 |
| Hebrew captions, 500-photo sample | 0.050 / 0.120 / 0.162 | 0.086 / 0.200 / 0.254 |
| **Hebrew translated to English**, same 500 | **0.702 / 0.906 / 0.950** | 0.402 / 0.642 / 0.742 |

Only 500 Hebrew captions were translated (a fixed random sample, seed 0): full captions are long
sentences and take a median 4.6 s each, so all 3,600 would have taken hours. The 500 are still
searched against all 3,600 photos. On the same sample, English and Hebrew without translation
score as on the full set (rows 2 and 3), so the sample is representative.

Reading: large beats base by ~0.2 R@1 in every comparable row. Without translation both are close
to useless on Hebrew; with it, large on Hebrew is as good as on English. (Translated Hebrew scores
higher than the English captions, but they are different captions written by different people,
so that is not a like-for-like comparison.)

Licences: SigLIP 2 (google/siglip2-large-patch16-256 @ `787800c8990e`) Apache 2.0; the ONNX export
(@ `c03fb63ddd5f`) states none and is built from Google's model. opus-mt-tc-big-he-en
(Helsinki-NLP @ `134c5a850dca`) and its ONNX export (OpenVoiceOS-Model-Exports @ `7e4fa5edaff9`)
CC BY 4.0, credit required. The translator's tokenizer needs `sentencepiece` (Apache 2.0); it
loaded with Smart App Control on.

## Consequences
- Photos are found by what they show, in English and in Hebrew, without PyTorch.
- **Download:** about 1.25 GB more on first use of image search (vision 319 MB, text 568 MB,
  translator ~365 MB). The text half and the translator load only at query time; the
  translator only for Hebrew queries.
- **Indexing:** 0.20 s per photo on a free CPU (decoding a full-size JPEG with Pillow's draft mode
  takes 0.006 s), so 10,000 photos take about 35 minutes. In the benchmark process, which also held
  the translator, it was 0.76 s: likely ONNX Runtime thread pools competing. The extractor task
  measures this again and keeps the translator out of the indexing process.
- **Disk:** one 1024-dim vector per photo (4 KB as float32) plus its thumbnail (10–20 KB).
- **Query time:** about 0.1 s for the image text model, plus ~0.15 s to translate a short Hebrew
  query. Long Hebrew queries take seconds to translate, so the translation length is capped.
- **Translation errors** on ambiguous words: ישנים → "old" (meant: sleeping), מדבר → "talking"
  (meant: desert), קבלה → "reception" (meant: receipt). The image-name text chunk and keyword search
  still match these files by name; a word list for such cases can be added if they hurt.
- Revisit if a multilingual image model with a working ONNX export reaches large-256's English
  quality at a similar speed (e.g. a faster EmbeddingGemma 2 export, or Mistral's multimodal
  embedding model, on the radar), which would drop the translator.

## Amendment (2026-12-20): where photo vectors live and how photos join the results
Approved by the owner with the visual-search task.

- **A second vector file** (`image-vectors.index`, beside the text one), always an exact index,
  keyed by the id of the photo's chunk. The image model's 1024-dim vectors can't share the text
  index (512 dims, another model), and an exact search over a few thousand photos takes
  milliseconds. Not copied into SQLite (ADR-003). Deleting or moving an index takes it along.
- **Photos are embedded during indexing**, in a pass after the text model's
  (`ingest/photos.py`). The image model loads only when a photo needs a vector, and downloads
  then, the first time. What needs a vector is worked out from the database and the file each
  run, so nothing about the pass is stored: a stop or a crash costs only unsaved vectors. A photo
  that can't be decoded is recorded in the `image_failures` table (migration 10) until it changes;
  one that can't be opened now (locked) is tried again next run. A change of image model
  (`meta.image_model`) deletes the file and embeds every photo again.
- **The translator never runs during indexing.** It loads at the first Hebrew photo search: in
  the app in the background (that search reads the Hebrew as it is), in a command or the
  evaluation it waits. Queries are capped at 16 words.
- **Photos join the one result list by rank** (reciprocal rank fusion, k = 60, as the ROADMAP
  decided), since a SigLIP similarity and the hybrid score are on different scales. A file found
  both ways (by its folder name and by what it shows) adds both.
- **A photo threshold of its own** (`images.min_similarity`): below it the image model is guessing
  and a guess would put a photo in every result list. When a photo passes it, the document
  "no answer" rule (ADR-024) doesn't hide the results: a photo's own text ("Photo taken on ...")
  is too short for the meaning cut-off.
- **Settings:** `images.search` (off: photos by name and folder only), `images.model`,
  `images.translate_hebrew`, `images.min_similarity`.

## Amendment (2026-12-20): photo vector size, thumbnails and the photo grid
Decided by the owner from the measurements below.

- **Photo vectors stay at 1024 numbers.** On Crossmodal-3600 (int8 as stored; 1,800 photos
  searched, PCA fitted on the other 1,800), keeping the first 512 numbers dropped English Recall@1
  from 0.613 to 0.523 and Recall@10 from 0.909 to 0.861, and translated-Hebrew Recall@1 from 0.773
  to 0.684. PCA to 512 was no better (0.483). SigLIP 2 isn't trained to be cut (it isn't a
  Matryoshka model). The saving would be 5 MB per 10,000 photos.
- **Thumbnails in the index database** (`thumbnails` table, migration 11), keyed by the photo's
  chunk: one file to move, delete or back up; copies share one; a thumbnail goes with its photo.
  A folder of small files was rejected: thousands of tiny files are slow on Windows, antivirus
  scans each, and each takes at least 4 KB.
- **256 px WebP, quality 70**: 5.9 KB average on the fixture photos (192 px: 3.6 KB but soft in
  the preview; 256 px JPEG: 8.8 KB). Made by the photo pass from the same decode as the vector,
  also when photo search is off. All thumbnails stay under `images.thumbnails_mb` (500 MB, about
  85,000 photos): past it the oldest photos' thumbnails are dropped and not made again until the
  photo changes. Served by `GET /ui/thumb/<file id>` from the database, never from the photo,
  behind the same token, and not cached, like every answer with the user's data.
- **The Images filter shows a grid** of thumbnails; Left/Right move one photo and Up/Down one row
  (Ctrl or Shift with Left/Right still edit the search text). Photos found by name join the grid.
- Thumbnails and vectors take ~70 MB per 10,000 photos (~60 MB thumbnails, ~10 MB vectors).

## Amendment (2026-12-21): photos must not push documents down

**Problem.** Merging the photo list by plain RRF put the best photo level with the best document,
and the 0.08 cut-off had been set on photo questions only. On the owner's private sets nDCG@10
fell from 0.894 to 0.776 (English) and from 0.739 to 0.661 (Hebrew), with 7 photos in the index.
The best photo for a question *about documents* also scores higher the more photos there are
(median 0.085 among 58 photos, 0.101 among 1,000, 0.110 among 3,600), so with 3,658 photos a
photo came first for all 70 English document questions. CI's quality gate couldn't see it: its
corpus had no photos.

**Decision (owner, 2026-12-21).**
- In the results of all types, a photo joins only from `images.list_min_similarity` (0.11) up.
- When the documents clearly match (meaning search's best score at least a per-model value,
  `trust.SURE`: 0.28 for arctic at 512 dims, 0.84 for the CI model), the first
  `images.keep_documents` (3) results stay documents. The photos' ranks then count from 4.
- A search for photos only (the Images filter, or any type filter with a photo extension) gets
  every photo from `images.min_similarity` (0.08) up, merged by rank as before.
- The quality gate indexes the test photos with the documents and asks the photo questions too.

**Measured** (English test files + photos; nDCG@10; arctic, the release model):

| | Documents | Photo questions |
|---|---|---|
| 58 photos, plain RRF / new rule | 0.684 / **0.970** (0.970 without photos) | 0.947 / 0.818 |
| 3,658 photos, plain RRF / new rule | 0.587 / **0.935** (0.956 without photos) | 0.754 / 0.646 |
| Private sets, new rule | English 0.892 (0.894), Hebrew 0.738 (0.739) | — |

Rejected: a floor alone (0.10 kept 58 of 70 photos first at 3,658 photos; 0.14 halved photo
questions), weighting the photo list down in RRF, how far the best photo stands out from the
rest, and how much a question reads like a caption. None separated photo questions from document
questions at scale. Photos only under Images would have undone the "one result list" decision.

**Limit.** The gate compares the score over all questions, so a small loss on documents could be
hidden by a gain on photos; the reports keep the scores by question type to look.

## Amendment (2026-12-22): a folder's name and what to see in it (v0.11.2)
"שוויץ שלג" over a folder "שוויץ" listed the folder's photos by file name: by name they all match the
same, and the image model, asked for both words, answers mostly to the country.

**Decision (owner, 2026-12-22).** When some words of a query name a photo folder (whole words, one of
the two closest folders) and others are left, the image model gets only the words left, and ranks
only that folder's photos (`search/photo_folders.py`). They come before other photos; the folder's
photos that don't match, or aren't read yet, follow by name. In the results of all types this needs
one photo of the folder at `images.list_min_similarity`, and documents that clearly match stay first.

**Measured** on a folder of 161 photos, for one photo with snow: 158th by name, 123rd with both words
given to the model, 29th with "snow" alone, after others that nearly all show snow (26th in the real
search, where copies are one result). The three quality gates didn't change (+0.000).

**Limit.** The folder's name must be in the language of the query: "Switzerland snow" doesn't find
the folder "שוויץ".
