# Git cheat sheet

## Everyday commands

| Command | What it does |
|---|---|
| `git status` | Show changed and staged files |
| `git add -p` | Stage changes hunk by hunk |
| `git commit -m "message"` | Record the staged changes |
| `git log --oneline --graph` | Compact history with branches |
| `git diff --staged` | Show what is about to be committed |

## Undoing things

- Unstage a file: `git restore --staged file.txt`
- Discard local changes to a file: `git restore file.txt`
- Change the last commit message (before pushing): `git commit --amend`
- Undo a pushed commit safely: `git revert <sha>` creates a new commit that reverses it.

## Branches

```bash
git switch -c feature/login   # create a branch and switch to it
git rebase main               # replay your commits on top of main
git push -u origin feature/login
```

Never force-push a shared branch: other people's history would no longer match yours.
