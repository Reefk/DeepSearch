# ADR-012 — Text in scans: paddleocr-hebrew's models, run by our own code

- **Status:** accepted (owner's decision, 2026-12-23)
- **Date:** 2026-12-23
- **Phase:** 12

## Context
A scanned PDF holds pictures of pages, so it could be found by its name only. Reading them (OCR) has
to work offline, in Hebrew and English, on an ordinary computer, and install with pip alone.

The owner set a gate before building: at least 85% of the Hebrew words, and under 5 seconds a page.

## Options considered
| | Result |
|---|---|
| Tesseract (tesserocr) | Its Python package is blocked by Smart App Control on the dev machine |
| RapidOCR | No Hebrew model |
| paddleocr-hebrew, its own package | Reads well, but needs OpenCV, whose package holds FFmpeg (LGPL), and pyclipper |
| **paddleocr-hebrew's models, our own code** | Same models (Apache-2.0), with ONNX Runtime, numpy and Pillow, which we have already |

## Decision
1. **The two models** of `Rivok/paddleocr-hebrew` (~80 MB, downloaded when the first scan or photo is found):
   one finds the words on a page, one reads each word. The slower second reading mode is left out:
   it was no better on our pages.
2. **Our own steps around them** (`models/page_reader.py`). OpenCV was used for about ten simple
   functions. The reader needs only a box around each word, so pyclipper isn't needed either.
3. **A page is read when its own text can't be used:** none at all, a few letters on a full-page
   picture (a scanner app's stamp), or mostly nonsense (Hebrew stored under the wrong letters).
4. **Last, and one page at a time.** Scans are read after documents and photos. Each page is saved at
   once, so stopping loses one page at most. At most 200 scanned pages a file.
5. **Text the model wasn't sure of isn't used** (mean probability under 0.7).
6. The text goes only into the index; files are never changed. Results say "page 3 (scan)".

## Evidence
Our code against the original package, same models and pages:

| Words found | Original | Ours |
|---|---|---|
| 10 made-up pages, clean | 83.9% | 86.7% |
| The same as poor scans | 81.7% | 87.2% |
| 6 real Hebrew pages | 90.1% | 92.0% |
| 6 real English pages | 76.7% | 81.3% |

- One made-up page scores 0% with both: its Hebrew is drawn backwards on purpose. In an earlier
  trial some real English pages had broken stored text, which counts against any reader, so real
  English is likely better than shown.
- The made-up Hebrew pages the tests use (without that one): 91% clean, 93% as poor scans.
- **Sureness separates good from bad:** on 13 real scans, pages that came out as nonsense
  scored 0.57 to 0.64 and readable pages 0.91 to 0.94. A noisier run had one page at 0.80. 0.7 is between them.
- **Time:** median 4.6 s a real scan (mean 5.9 s), 12 to 15 s for a page full of text: about 40 ms a
  word. The gate is met for a typical page, not for a full one. Coarser word widths, other batch
  sizes and thread counts were no faster.

## Consequences
- Not read yet: handwriting, pages lying on their side. Photos and screenshots: see the amendment.
- Punctuation inside Hebrew words is the weak spot: a hyphen may be lost and the quote mark of an
  abbreviation read as a letter. Nine common abbreviations are repaired.
- Lines are read across the whole page, so columns are mixed. Words are still found.
- Left out until a test shows the need: page-image vectors and look-alike matching.

## Amendment, 2026-12-23: text in photos and screenshots
Owner's decision: look at every photo, the likeliest to hold text first; at least 5 words.

**Which photos.** Measured on 225 random photos of a real collection, a sample from each score band
of the photo vectors ("a page of text" against "a photo of a landscape"):

| Read | Photos with text missed | Time for 1,000 photos |
|---|---|---|
| **Every photo** | almost none | ~19 min |
| Only those the photo vectors call likely | 9% (3 to 14%) | ~13 min |
| Only the most likely | 27% | ~11 min |

- About 29% of the photos held text (5 words or more, sureness 0.7 or more).
- Finding the words takes ~0.25 s and missed none of the 48 photos with text, so a photo with fewer
  than 5 words isn't read further. Finding them on a smaller copy was quicker but missed 5 of 48.
- A photo with text takes ~2.5 s on average (6.6 s at most), a camera photo without ~0.6 s. Other
  tests ran at the same time, so an idle computer should be a little faster.
- The guess sets the order only: ~90% of the text is there after ~70% of the time.

**How well it reads.** Made-up phone screenshots (light and dark), a computer screen with small
letters and a slanted, unevenly lit phone photo of a page: 96% of the English words and 96% of the
Hebrew ones. Real photos were only counted, so how well those are read isn't measured.

**Storing.** The text becomes chunks after the photo's own chunk (`photo_text`), which stays as it
is, with the photo's vector and thumbnail. No new tables: a photo is page 1 of `scanned_pages`.

**Ranking.** Ranked together with the documents, photo text pushed them down: 1,000 made-up
screenshots beside the test files took nDCG@10 from 0.91 to 0.80 (English) and 0.79 to 0.68 (Hebrew)
with the small test model. So photo text is searched apart (`search/photo_text.py`), and a photo joins
only when its text has every word of the query, or is closer in meaning than the best document by
0.06. With the app's model and 600 screenshots, on the questions about documents and pictures and on
24 questions about a screenshot:

| nDCG@10 | Without photo text | With it | Screenshot in the first 10 |
|---|---|---|---|
| English | 0.883 | 0.882 | 12 of 12 |
| Hebrew | 0.760 | 0.761 | 12 of 12 |

**Cost,** for 5,000 photos with text among 17,500 photos and 80,000 passages (invented data): ~8 MB
of disk, of which 2.6 MB vectors, and ~65 ms more for one search. An index without photo text searches
as fast as before. Indexing the new texts takes ~0.1 s a photo, after the reading.

The 0.06 was chosen on these same questions, so expect a little less on others. Single question types
moved by up to 0.03 either way.

## Amendment, 2026-12-24: several photos at once
Owner's decision: a faster photo text pass with the same reader and no new library.

**Why it was slow.** Reading a word is a small job, and one word batch at a time was split over all
threads, which costs more than it gives. Opening a photo used one core while the others waited.

**Now** (`models/side_by_side.py`): each core gets a job of its own, either opening a photo and
finding its words or reading one batch of words. One thread hands out the jobs and does all the
storing. The words are grouped as before, so the text is the same.

Measured on an i7-13620H with 8 threads, on a quiet computer and beside another indexing run that
used about 6 cores:

| Photos | Computer | One by one | Together | Faster | Same text |
|---|---|---|---|---|---|
| 40 random | quiet | 0.54 s each | 0.39 s | 1.4x | 40 of 40 |
| 16 full of text | quiet | 1.7 s | 1.5 s | 1.1x | 16 of 16 |
| 40 random | busy | 0.93 s | 0.58 s | 1.6x | 40 of 40 |
| 16 full of text | busy | 2.5 s | 1.9 s | 1.3x | 16 of 16 |

On a quiet computer, reading words already used the processor well, so photos full of text gain
little. Smaller word batches (4 or 8) and more threads (10 or 12) changed that by about 5% at most.

- **Memory:** the peak went from 0.9 to 1.3 GB. It was 2.6 GB before ONNX Runtime was told to give
  memory back after each run, and before only half as many photos were searched for words at a time.
  Of the photos that take over a quarter of `images.decode_budget_mb` to open, one is open at once.
- **Crashes:** every photo open at a crash has a mark, so the marked ones are read last, one by one.
  Only the guilty photo gets the second mark, and is given up.
- **Small PCs:** with fewer than 4 threads the photos are read one by one, as before. Scanned PDFs
  are too, on every PC.
- **Not taken:**
  - OpenVINO, an 88 MB download. On a quiet computer, against the new code: 1.2x on random photos and
    1.1x on photos full of text on the processor alone, with the same text. With the graphics chip
    too, 1.4x and 1.2x, but 9-14% of the words came out different. (An early prototype seemed 2.7
    times as fast, but it was measured beside a busy indexing run.)
  - ONNX Runtime's WebGPU add-on, an 18 MB download, with the graphics chip helping the processor:
    1.1x and 1.2x, with the same text. A separate graphics card was not tested.
  - The small reader of the same family: only 74% of the English and 80% of the Hebrew words right.
