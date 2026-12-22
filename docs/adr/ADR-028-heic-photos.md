# ADR-028 — HEIC photos: pi-heif, and a license exception for it

- **Status:** accepted (owner's decision, 2026-12-22)
- **Date:** 2026-12-22
- **Phase:** v0.11.1, between Phases 11 and 12

## Context
iPhones save photos as HEIC. DeepSearch kept them by name only: no picture in the results, and not
found by what they show (ADR-008). Pillow can't open the format by itself.

Every free decoder for it is under the GPL family. The policy is "no GPL-family licenses"
(CLAUDE.md §7), enforced in CI, with one exception so far (ADR-013).

## Options considered
| | License | Works on | Time a photo |
|---|---|---|---|
| **pi-heif** (reads only) | BSD-3-Clause; bundles libheif and libde265 (LGPL-3.0) | every system we support | 0.23 s |
| pillow-heif (reads and writes) | as pi-heif, plus x265 (GPL-2.0) | every system | not measured |
| Windows' own decoder | part of Windows | only with Microsoft's HEIF and HEVC extensions | 0.8 s |
| Leave HEIC by name only | - | - | - |

## Decision
**pi-heif, with an exception for it alone.** The app is meant for other people's computers too, and
a decoder that may be missing there, and on CI, can't be relied on or tested.

- The LGPL asks for the license text, a note, and that the user can replace the library. The two
  libraries are separate, unchanged files that Python loads, and the Windows zip has a `licenses`
  folder with the texts and a note (`scripts/portable/licenses/`).
- `check_license_exceptions.py` approves exactly `LGPLv3` inside pi-heif: GPL parts, such as x265,
  still fail CI.
- Our own code keeps its license.

## Evidence
160 HEIC photos taken at random from a real collection (4 to 24 megapixels, 2026-12-22, while the
computer was also indexing): all opened, all upright, median 0.23 s to decode and make a thumbnail,
0.51 s at most. It loads under Smart App Control.

## Consequences
- An existing index reads its HEIC photos at the next check: they were `name_only`, and such files
  are read again once their type is supported.
- If pi-heif can't be loaded on a computer, HEIC photos fail one by one and all else works.
- An update of pi-heif that bundles anything else under the GPL family needs a new decision.
