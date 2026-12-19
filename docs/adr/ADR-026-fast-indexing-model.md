# ADR-026 — Fast-indexing model: measured, not offered for now

- **Status:** accepted
- **Date:** 2026-12-19
- **Phase:** 9
- **Decided by:** the owner (the candidates on 2026-12-14 and 2026-12-18; "drop it for now and
  keep it as a future option" on 2026-12-19, after seeing that the one model that passed doubles
  the vectors' size on disk)

## Context
The default model, arctic-embed-l-v2.0 (ONNX int8, 512 numbers per vector, ADR-005), makes a
first index slow on an ordinary PC. The external review (2026-12-14) asked for a smaller model as
an option, so a first index takes minutes. ADR-011 keeps it apart from the storage profiles: it
would be a choice of model, not a profile.

The roadmap set three rounds:
- **Round 0:** the Hugging Face file list and model card only: a ready-made ONNX file, an int8
  file that runs on any CPU, a tokenizer that works offline, no `trust_remote_code`, a pinned
  revision and a license we may use.
- **Round 1:** at least **2x faster** than arctic (`scripts/bench_engines.py`).
- **Round 2:** Phase 2's pass rule on the 268 graded questions of the four test sets: at most
  ~**0.02 lower nDCG@10**, and **no real drop** on the owner's Hebrew questions or on
  cross-language ones. arctic-m had already failed it (ADR-005), so a smaller model could only be
  an option, never the default.

## Options considered
Candidates from the radar (2026-12-12 and 2026-12-18): granite-embedding-97m-multilingual-r2
(IBM, Apache-2.0), bekko-embedding-v1-a25m and -a8m (MIT), Horizon-Labs
multilingual-embedding-small (Apache-2.0), harrier-oss-v1-270m (MIT) and PrismEmbed-Small.

1. **Offer the model that passes** as a "faster indexing" choice in Settings.
2. **Offer none for now**; keep the measurements and the registry entries so it can be picked up
   again quickly.

## Decision
**None for now (option 2).** arctic stays the only model the app offers. The four candidates stay
in the model registry (pinned, with their ONNX settings) and their evaluation settings stay in
`eval/configs/fast/`, so a new candidate, or a decision to offer Horizon after all, needs no new
code to measure. The choice in Settings moves to the roadmap's Future additions.

## Evidence
**Round 0** (2026-12-18). Pass: granite, bekko-a25m, bekko-a8m, Horizon; every tokenizer reads
Hebrew with no unknown pieces, none needs remote code or prefixes. Fail: harrier (no ONNX file of
its own; a third-party copy needs last-token pooling) and PrismEmbed-Small (removed; its successor
has no real int8 file and no Hebrew in training). granite's int8 file was only 6% faster than its
32-bit one and its vectors drifted (cosine 0.95-0.97), so it ran 32-bit.

**Round 1** (speed against arctic ONNX int8; dev laptop i7-13620H / GitHub Windows / GitHub
Ubuntu): all four pass the 2x rule.

| Model | Laptop | GitHub Windows | GitHub Ubuntu |
|---|---|---|---|
| granite-97m | 3.3x | 3.5x | 5.1x |
| bekko-a25m | 3.8x | 4.0x | 5.8x |
| bekko-a8m | 13.9x | 13.0x | 18.1x |
| Horizon small | 2.2x | 2.5x | 3.5x |

**Round 2** (nDCG@10, change against arctic, paired bootstrap with the 95% range; the "no results"
rule off for both, since its cut-off is tuned to arctic's scores; settings in
`eval/configs/fast/`, compared with `eval/configs/cross/arctic-norule.yaml`):

| Model | All 268 | Owner's Hebrew (62) | Cross-language (28) | Private index time |
|---|---|---|---|---|
| arctic (default) | 0.886 | 0.742 | 0.786 | |
| granite-97m | −0.066 [−0.095, −0.037] | −0.140 [−0.239, −0.042] | −0.155 | 11.0 min |
| bekko-a8m | −0.031 [−0.054, −0.009] | −0.095 [−0.177, −0.014] | −0.045 | 3.5 min |
| bekko-a25m | −0.014 [−0.035, +0.007] | −0.080 [−0.157, −0.004] | −0.035 | 10.6 min |
| Horizon small | −0.018 [−0.037, +0.001] | −0.045 [−0.101, +0.016] | −0.021 | 16.4 min |

- granite and bekko-a8m lose too much overall; bekko-a25m passes overall but drops for real on
  the owner's Hebrew questions (the range stays below zero).
- **Horizon is the only one that passes** (its Hebrew range includes zero), but with the smallest
  speed gain (2.2-3.5x) and the slowest private index of the four.
- **Horizon doubles the vectors on disk:** it makes 1,024 numbers per vector and isn't trained
  for shorter ones (no Matryoshka), so about **740 MB per GB of text instead of 375 MB** (int8,
  Metrics 2026-12-10). The owner keeps the index small (ADR-003, ADR-011).

## Consequences
- One model for everyone: no model choice to explain, test or support, and no full re-embedding
  when someone switches.
- A first index stays as slow as today on an ordinary PC. The portable build, the pause on battery
  and incremental indexing (ADR-023) soften that; it is a one-time cost.
- **Revisit when** a small model passes round 2 **and** stores no more than arctic does (512
  numbers or fewer), or when Phase 13's Economy profile needs a smaller model. The three rounds
  take an afternoon (this time: round 2's eval 46 min, plus indexing the private corpus once per
  model): round 0 by hand, then `bench_engines.py` and `deepsearch eval` with a
  config like those in `eval/configs/fast/`. If built later, switching needs no new indexing code:
  a changed model already re-embeds every file while search goes on (ADR-023 step 9).
