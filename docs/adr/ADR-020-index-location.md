# ADR-020 — The index and config live in a per-user folder

- **Status:** accepted
- **Date:** 2026-12-12
- **Phase:** 4
- **Decided by:** the owner, at the Phase 4 start ("Per-user folder")

## Context
Until v0.3.0 the index was in `data/` under the folder a command ran from, and `config.yaml` was
read from that folder too. So:
- running `deepsearch` from another folder found no index, or quietly started a second one;
- the Phase 4 service and desktop window don't start from the project folder, so they couldn't
  find the index at all.

## Options considered
1. **A per-user folder** (chosen): `%LOCALAPPDATA%\DeepSearch` on Windows, `$XDG_DATA_HOME/deepsearch`
   or `~/.local/share/deepsearch` elsewhere. These are the systems' own places for an app's data.
2. **Keep `data/` next to the command:** no change, but the window and service would need a fixed
   working folder.
3. **`~/.deepsearch`:** simple and visible, but not the Windows convention, and it clutters the
   home folder.

## Decision
- `core/paths.py` gives the per-user folder; `$DEEPSEARCH_HOME` overrides it (tests, portable
  installs). It is read from the process environment, never from a config file, because the
  config file may itself live there.
- `storage.db_path` and `storage.vectors_path` default to that folder.
- `config.yaml` is looked for in this order: `--config`, `$DEEPSEARCH_CONFIG`, `./config.yaml`,
  then the per-user folder. The current folder comes first so a project or test setup can still
  override everything.
- A relative `storage:` path in a config file counts from that file's folder, not from where the
  command runs. Otherwise the same file would point at different places from different folders.
  Paths given through environment variables stay as given.
- An index from before v0.4.0 in `./data/` is reported on every command and moved only by
  `deepsearch move-index`. That command first folds the write-ahead log into the database, moves
  every file (nothing is deleted), and refuses if an index is already at the new place.

## Consequences
- Every command, the service and the window share one index.
- `config.yaml.example` no longer sets `storage:` paths; the defaults are right for most users.
- Tests: every test gets its own per-user folder through an autouse fixture, so no test can read or
  write a developer's real index or config.
- The owner's own index is in `~/.deepsearch`, through a config file with absolute paths. It keeps
  working; moving it to the per-user folder is optional.
