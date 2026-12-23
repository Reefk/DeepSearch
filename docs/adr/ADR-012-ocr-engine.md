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
1. **The two models** of `Rivok/paddleocr-hebrew` (~80 MB, downloaded when the first scan is found):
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
- Not read yet: photos and screenshots of text, handwriting, pages lying on their side.
- Punctuation inside Hebrew words is the weak spot: a hyphen may be lost and the quote mark of an
  abbreviation read as a letter. Nine common abbreviations are repaired.
- Lines are read across the whole page, so columns are mixed. Words are still found.
- Left out until a test shows the need: page-image vectors and look-alike matching.
