# ADR-021 — The crash log holds no data; purge deletes only what DeepSearch made

- **Status:** accepted
- **Date:** 2026-12-13
- **Phase:** 4
- **Decided by:** the owner ("No message", "Keep settings + icon")

## Context
Started from its desktop icon, the app has no console, so an error vanished without a trace. A
log file fixes that, but the owner's files and searches are private (CLAUDE.md §5: never log file
contents or query text), and an error's message often holds a file name, a path or the search
("No such file: '...'").

A way to start again from zero was also missing: the index lives in a per-user folder (ADR-020),
which users don't open, and the models sit in the Hugging Face cache, which other programs share.

## Options considered
**Crash log content**
1. **Template, error type and place only** (chosen): the log call's fixed text ("Tray message %#x
   failed", never the values filled in), the error's type, and file/line/function for each step,
   with code paths starting at their package. No error message, no source lines, no variables.
2. **Also the error's message:** easier debugging, but it can hold a file name or a search.

**What `purge` deletes**
1. **The index, the crash log and a stale `service.json`; keep `config.yaml` and the desktop
   icon** (chosen). `--models` adds DeepSearch's own models.
2. **The same, plus `--all`** for the config and the icons: a full uninstall, but more ways to
   lose the folder choices by mistake.

## Decision
`crash.log` in the per-user folder, written by `app` and `serve` (crashes on any thread, and logged
errors), capped at 1 MB plus one older copy, with no data in it. `deepsearch purge` lists what it
will delete with sizes and asks first; it refuses while the app, the service or an indexing run
uses the index; `--models` deletes only the folders of the models in `models/registry.py` from
the Hugging Face cache, never another program's.

## Evidence
- `tests/unit/test_crash_log.py`: a "secret" value in the log call, in the error's message and in
  the error that caused it never reaches the file; nor does the home folder's path.
- `tests/integration/test_purge.py`: the user's files, `config.yaml`, the icon and another
  program's model stay; a running app and an indexing run make purge refuse.
- On the owner's PC, purge refused while the app ran (nothing deleted).

## Consequences
- A crash report can be shared as it is; it says where it broke, not what was being searched.
- Some bugs will need a repro, since the message is missing. If that hurts, a later option is a
  scrubbed message (paths and quoted text removed), decided again then.
- A full uninstall still means deleting `config.yaml` and the icon by hand.
