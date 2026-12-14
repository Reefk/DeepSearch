---
description: Close a ROADMAP phase — verify Definition of Done, release, document everything
argument-hint: <phase number>
---
Close **Phase $ARGUMENTS**. Follow CLAUDE.md.

1. **Definition of Done check** — go through every checkbox and the DoD of Phase $ARGUMENTS in
   ROADMAP.md. List anything incomplete and ask the owner: finish now, or move to a later phase
   (then note it in ROADMAP explicitly).
2. **Full verification**
   - `uv run pytest` (all markers except `slow`), plus `slow` if feasible locally.
   - From Phase 2: full eval on fixtures and (if `eval/private/` exists) on the private corpus.
     Compare to the previous phase. Add rows to `Metrics.md`.
   - Kol-Zchut benchmark on GitHub, before the release: `gh workflow run kolzchut.yml`, then
     `gh run watch` in the background (minutes if its index is still cached, else hours; if it ran
     out of time, start it again and it goes on). Compare NDCG@20 with the last row in `Metrics.md`.
   - Coverage report; flag modules under targets.
3. **Docs**
   - README: update features, usage, metrics/ablation table, screenshots if UI changed.
   - ADRs for every decision made in this phase (repo `docs/adr/` + vault `Decisions/`).
   - `CHANGELOG.md`: move "Unreleased" to `v0.$ARGUMENTS.0` with date.
   - `THIRD_PARTY.md` current.
4. **Release**: set `version = "0.$ARGUMENTS.0"` in `pyproject.toml` and run `uv lock`; check that
   `uv run python -m deepsearch --version` prints `0.$ARGUMENTS.0` →
   checkpoint commit → push → CI green → `git tag v0.$ARGUMENTS.0` → push tag →
   `gh release create v0.$ARGUMENTS.0 --title "Phase $ARGUMENTS — <name>" --notes <changelog section>`.
5. **Vault**
   - Phase note: fill every section, status done, finished date, version.
   - Learnings notes for concepts introduced in this phase (if missing).
   - `Interview Prep.md`: STAR story, 3 likely questions + answers, the key numbers.
   - `00 - Overview.md`: status ✅, latest metrics, link to release.
6. ROADMAP status table → ✅. Commit `docs: close phase $ARGUMENTS`, push.
7. Summarize to the owner: what was built, numbers, what's next (Phase $ARGUMENTS+1 preview).
