---
description: Wrap up a work session — commit, log, next steps
---
End the session cleanly:

1. If there are uncommitted changes that pass checks → run the `/checkpoint` flow.
   If work is mid-way and tests fail → don't commit to main; tell the owner and describe the state
   precisely in the log instead (or offer `git stash` with a named message).
2. Today's `Log/` note: summary of the session, commits, CI status, problems, decisions,
   **"Next session starts with:"** — 1–3 concrete tasks.
3. Update the current Phase note's progress and Overview if anything changed.
4. Tell the owner in Hebrew (≤5 lines): what got done, what's next, anything waiting on him.
