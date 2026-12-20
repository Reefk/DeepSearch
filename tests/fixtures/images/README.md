# Fixture photos (Phase 10: image search)

58 small photos for the image questions in `eval/queries/images-en.jsonl` and `images-he.jsonl`
(the same 57 needs in English and Hebrew, so the two languages can be compared pair by pair).

- **Source:** Wikimedia Commons. Every photo is **CC0 (46) or public domain (12)**; `sources.json`
  lists each one's Commons page, file title, licence and a one-line description.
- **Changed from the originals:** scaled to at most 512 px (448 px for the PNGs), re-saved as JPEG,
  PNG or WebP, and all metadata (EXIF) removed.
- **Names:** phone-style (`Camera Roll/2024/IMG_2034.jpg`), so a search has to see the picture,
  not read the file name. A few folders carry meaning (`Trips/2025-04 Dead Sea/`, `Hanukkah 2024/`,
  `Birthday party/`) for the image-name task.
- **Chosen by hand:** no identifiable people, nothing private or political; every photo was looked
  at before it was committed.
- The evaluation corpus is the `photos/` folder; this README and `sources.json` stay outside it
  so they are not indexed.
