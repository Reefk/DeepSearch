# ADR-032 — The Unbury installer takes over from an installed DeepSearch

- **Status:** accepted (owner, 2026-12-28)
- **Date:** 2026-12-28
- **After v1.0**

## Context
From v1.2.0 the app is called Unbury. Its folders, shortcuts and entry in Settings → Apps have the new name, so to
Windows it is another program. Installed beside DeepSearch it would start with an empty index: hours of indexing
again, and two programs watching the same files.

## Options considered
| | For | Against |
|---|---|---|
| Keep the old folders under the new name | no code | the old name stays in Windows for good |
| Two programs side by side | no code | everything is indexed again, on twice the disk space |
| **The installer takes over** | the user sees an update | code for one move, kept as long as DeepSearch may be out there |

## Decision
- **The installer offers "DeepSearch is now Unbury"** when it finds DeepSearch's data or program, and Unbury has not
  been used yet. "Not now" changes nothing.
- **The old program goes last.** The order: install Unbury, move the data, make the shortcuts, remove DeepSearch. If a
  step fails, "Try again" goes on from there, also after the computer went off.
- **The data folder is renamed, not copied:** one step, at once, whatever the size of the index. It works or nothing
  has changed. An index kept somewhere else (`storage:` in `config.yaml`) stays there.
- **Paths inside the old folder are made relative before the move.** A relative path counts from the settings file, so
  it is right before and after.
- **Shortcuts come where the old ones were**, "Start with Windows" included.
- **Two used indexes are both left alone:** choosing between them isn't the installer's decision.
- **With `DEEPSEARCH_HOME` set nothing is taken over**, so a test can't reach the real DeepSearch.
- The Python package, the command and the `DEEPSEARCH_` variables keep their names.

## Consequences
- Claude has to be connected again: its settings name the old program's folder and the old server name. The installer
  says so when it is done.
- The move is only in the installer. Opening `Unbury.exe` from the extracted folder starts with an empty index.
