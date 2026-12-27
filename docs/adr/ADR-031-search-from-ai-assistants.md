# ADR-031 — AI assistants search through a small MCP program of our own

- **Status:** accepted (owner, 2026-12-26)
- **Date:** 2026-12-26
- **Phase:** after v1.0 (v1.1.0)

## Context
The owner wants Claude Code and Claude Desktop to search their files with DeepSearch and answer from
them. Both take tools through MCP, an open protocol. They start a program on the same computer and
exchange JSON messages with it, one per line, over its standard input and output.

Until now nothing left the computer. The text an assistant gets usually goes to its maker's servers.

## Options considered
| | For | Against |
|---|---|---|
| The official library (`mcp` 2.4.1, MIT) | kept up to date by others; all of MCP | `rpds-py`, which it needs to check JSON schemas, is blocked by Smart App Control; about 15 more packages and 30 MB |
| **Our own small part** | standard library only; every line can be explained | we follow changes of the protocol ourselves |
| The program searches by itself | works with the app closed | loads the models a second time (2 GB of memory), and takes seconds |

## Decision
- **`deepsearch mcp` speaks the part of MCP that tools need**: `initialize`, `ping`, `tools/list` and
  `tools/call`. It knows the protocol versions 2024-11-05 to 2025-11-25.
- **It passes each request to the running app**, so the models are loaded once. If the app is closed, the
  assistant is told to ask the user to open DeepSearch.
- **Three read-only tools:** search, read the text around a match, and status.
- **Off by default, and no folder is shared until the user picks one** (`assistants` in `config.yaml`).
- **The app checks the limit, not the program**, on every request: the switch, then the folders. Search
  ranks only files in shared folders. Each path is checked again after resolving `..` and links. A copy
  outside the shared folders is never named. A file that isn't shared gets the same answer as one that
  doesn't exist, so trying numbers tells nothing.
- **Limits:** 10 files a search, about 4,000 characters a reading. Photos are given by name only, also
  when text was read in them.
- Queries and text aren't logged.
- **Claude Desktop is connected with an extension** (`.mcpb`, a zip with a manifest), added on 2026-12-27 after the
  owner's first try: editing Claude's settings file by hand is easy to get wrong, and one mistake stops Claude
  from reading any of its settings. The button in Settings writes the extension and starts Claude with it; Claude
  asks the user to confirm. It holds no program, only how to start the installed one, so updates keep it.
  DeepSearch doesn't edit Claude's file itself: its place differs between PCs, and Claude writes to it too.

## Consequences
- The limit covers what DeepSearch gives. An assistant that can read files or run commands by itself
  (Claude Code) is limited by its own permissions, not by this.
- A file may hold text written to mislead an assistant. The tools can't change anything, and results
  are marked as content of files, not instructions.
- Claude on the web and ChatGPT connect from the internet. They would need DeepSearch to be reachable
  from there, against ADR-019, so they are left out.

## Evidence
2026-12-26, on Windows 11 with Smart App Control on: importing `rpds` (and `jsonschema`, which needs it)
fails with "An Application Control policy has blocked this file". A trial server of 25 lines passed a
session with the official client: connect, list the tools, call one with a Hebrew query.

2026-12-27: Claude Desktop 20.3155.1 (the Store-style app) doesn't link `.mcpb` files to itself in Windows, so
opening one does nothing useful; started with the file's path as its argument, it took the extension.
