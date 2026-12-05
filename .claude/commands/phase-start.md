---
description: Start a ROADMAP phase — research radar, implementation plan, approval, vault note
argument-hint: <phase number>
---
Start **Phase $ARGUMENTS** of Matmon. Follow CLAUDE.md throughout.

1. **Preconditions**
   - Read `ROADMAP.md` (Phase $ARGUMENTS section + general testing/git sections) and CLAUDE.md §0.
   - Confirm the previous phase is ✅ (or tell the owner what's missing and ask whether to continue).
   - `git status` clean, `git pull --rebase`, latest CI on `main` green. If not, stop and report.
2. **Research radar** for the tools/models this phase uses (CLAUDE.md §10). Append findings to
   `Research Radar.md`. Flag anything that should change the plan.
3. **Implementation plan** — present to the owner in Hebrew:
   - ordered task list (map to ROADMAP checkboxes), files/modules to create or change
   - tests per level (unit / integration / e2e / e2e_ui) and CI workflow changes
   - new dependencies + licenses, expected ADRs
   - risks and how we'll measure success
   - proposed commit checkpoints
   **Wait for explicit approval before writing code.**
4. After approval:
   - Create `Phases/Phase NN - <name>.md` from the template (status in-progress, started today).
   - Update `00 - Overview.md` and the ROADMAP status table to 🚧.
   - Commit: `docs(roadmap): start phase $ARGUMENTS` and push.
5. Begin with the first task.
