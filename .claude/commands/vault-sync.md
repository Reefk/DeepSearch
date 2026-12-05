---
description: Bring the Obsidian vault up to date with the current repo state
---
Sync the vault (CLAUDE.md §9) with reality:

1. Read ROADMAP status, `git log` since the last Log entry, `docs/adr/`, latest `eval/reports/`, CHANGELOG.
2. Update/create as needed: `00 - Overview.md` (status table, latest metrics, links),
   the current Phase note, `Decisions/` (one note per ADR missing), `Metrics.md` (missing eval rows),
   today's `Log/` entry (commits not yet logged).
3. Check for broken `[[wikilinks]]` within the project folder and fix them.
4. Report in Hebrew what changed (list of notes touched).
Do not write outside `<VAULT_PATH>/<VAULT_PROJECT_DIR>/`. No secrets or personal file contents.
