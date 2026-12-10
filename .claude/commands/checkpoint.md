---
description: Run checks, commit, push to main, watch CI, log in vault
argument-hint: [optional commit message]
---
Create a checkpoint. Follow CLAUDE.md §3–4.

1. `git status` + `git diff --stat`. Check nothing forbidden is staged (secrets, weights, data, `*.npy`,
   personal files, `eval/private/`). If found: stop, fix `.gitignore`, tell the owner.
2. Run local checks:
   `uv run ruff check . && uv run ruff format --check . && uv run python -m pyright && uv run python -m pytest -m "unit or integration or e2e or model"`
   (+ `e2e_ui` from Phase 4; + `uv run deepsearch eval` on fixtures from Phase 2 and compare to baseline).
   If anything fails: fix it (never skip/weaken tests) and re-run. Report what you fixed.
3. Tick completed ROADMAP checkboxes. Add a line to `CHANGELOG.md` under "Unreleased" if user-facing.
4. Commit with a Conventional Commit message. Use "$ARGUMENTS" as the basis if provided.
   If the diff mixes unrelated concerns, split into several commits.
5. `git push origin main`, then `gh run watch` (or poll `gh run list`). Report the result.
   If CI is red: diagnose from `gh run view --log-failed` and make fixing it the next task.
6. Append to `Log/<today>.md`: time, what was done, commit hash(es), CI status, anything learned.
7. Tell the owner (2–4 lines): what was committed, CI status, what's next.
