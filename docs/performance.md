# Performance

How fast the released app is, and how fast it should stay. How search *quality* is measured is in
[evaluation.md](evaluation.md).

## Targets and results

Measured on 2026-12-26 with the public v0.15.1 download, on a laptop (Intel i7-13620H, 24 GB of
memory, Windows 11, plugged in). Three rounds; the middle one is shown. The targets leave room for
slower computers.

| What | Measured | Target |
|---|---|---|
| The app opens | 4.7 s | under 6 s |
| The very first start of a new download (one try) | 9.8 s | under 15 s |
| From opening the app to the first result | about 5 s | under 7 s |
| A search over all files, p50 / p95 | 186 / 265 ms | p95 under 400 ms |
| A search for photos, p50 / p95 | 137 / 190 ms | p95 under 400 ms |
| A search while indexing, p50 / p95 | 106 / 204 ms | p95 under 500 ms |
| A new file, until a search finds it | 4.2 s | under 10 s |
| First indexing, every file found by its words | 13 s | under 30 s |
| First indexing, everything done | 88 s | under 2.5 min |
| Memory, the app after many searches | 2.15 GB | under 2.5 GB |
| Memory, the indexing worker, only while it indexes | 2.4 GB | under 3 GB |

p95: 95 of 100 searches are faster than this. A new file waits 3 seconds on purpose
(`index.settle_seconds`), because programs often save a file several times in a row.

## Where the time goes

`deepsearch index --profile` on the same files:

| Step | Share of the time |
|---|---|
| Embedding: the model turns text and photos into vectors | 89.5% |
| Reading the files | 9.2% |
| Everything else: scanning, cutting, writing | 1.4% |

So faster code around the model would hardly be noticed. A smaller model would, but none of those tried
was good enough to become the default ([ADR-026](adr/ADR-026-fast-indexing-model.md)).

## Limits of these numbers

- **The set is small:** 128 documents and 58 photos, all made up or public. Long documents and
  thousands of files take longer, both to index and to search.
- **One computer.** A slower processor makes every number here larger.
- **Memory:** app and worker together need about 4.5 GB during indexing, so 16 GB of memory is
  recommended. After 10 minutes without a search the app gives back about 0.6 GB
  (`images.unload_minutes`).

## Measure it yourself

With DeepSearch closed, on a plugged-in PC that nobody uses for ten minutes:

```bash
uv run python scripts/bench_app.py --program "<the unpacked zip>/DeepSearch/app" --name my-pc
```

It starts the packaged app itself on a temporary index of the test files. Your own index, settings
and shortcuts aren't touched.
