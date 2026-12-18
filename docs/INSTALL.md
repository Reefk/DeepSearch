# Installing DeepSearch

| You are | Use | Takes |
|---|---|---|
| Anyone on Windows 10 or 11 | **[The portable zip](#the-portable-zip-windows)**: unzip, double-click | a few minutes, plus a one-time model download |
| A developer (Windows, Linux, macOS) | **[`uv tool install`](#developers-uv-tool-install)** | one command |
| A contributor | [From the source](../README.md#quick-start) | `git clone` + `uv sync` |

Everything runs on your computer. Your files and searches never leave it; the internet is used
only to download the search model once.

## The portable zip (Windows)

**You need:** Windows 10 or 11 (64-bit), about 0.4 GB for the app, about 0.6 GB for the search
model (downloaded on the first start), and the Microsoft Edge WebView2 Runtime, which is part of
Windows 11 and of Windows 10 with current updates.

1. Download `DeepSearch-<version>-windows-x64.zip` from the
   [latest release](https://github.com/Reefk/DeepSearch/releases/latest) (the first one with the
   zip is v0.9.0).
2. Right-click the zip → **Extract All…** → choose a folder you own, such as `Documents` or
   `Downloads` (not `Program Files`). You get one folder, `DeepSearch`.
3. Open it and double-click **`DeepSearch.exe`**.

If Windows asks whether to run it, the publisher shown is the **Python Software Foundation**:
`DeepSearch.exe` is Python's own program, signed by them, renamed. Choose **Run**.
([Why it is built this way](adr/ADR-025-portable-build.md).)

### The first start
- The window opens on **Settings**. Add a folder to search; `Documents` is a good first choice.
- The search model downloads once, with a progress bar (about 0.6 GB; a minute or a few,
  depending on your connection). Meanwhile you can already search by file names and words.
  Then DeepSearch reads your folder in the background; you can keep searching while it does.
  On a laptop, this pauses while it runs on battery and goes on when plugged in (a switch in
  Settings → Index).
- An icon is added to the Desktop and to the Start menu. DeepSearch waits in the tray (by the
  clock): press **Ctrl+Shift+Space** anywhere to open the search window.

### Smart App Control
Windows 11's Smart App Control blocks programs it doesn't trust. It should not block DeepSearch:
every program in the zip is signed (by the Python Software Foundation or Microsoft), and the zip
was tested with Smart App Control on. If Windows still blocks a file, please
[open an issue](https://github.com/Reefk/DeepSearch/issues) with the file's name. As a last
resort, Smart App Control can be turned off in **Settings → Privacy & security → Windows
Security → App & browser control → Smart App Control settings**.

### Where things are
| What | Where | Size |
|---|---|---|
| The app | the `DeepSearch` folder you extracted | ~0.4 GB |
| The index and your settings | `%LOCALAPPDATA%\DeepSearch` | roughly 1.7 GB per GB of plain *text* (an estimate; documents hold much less text than their file size, so the index is usually far smaller than your folders) |
| The search model | `%USERPROFILE%\.cache\huggingface\hub` | ~0.6 GB |

### Updating
Quit DeepSearch (tray icon → Quit), extract the new zip, and delete the old `DeepSearch` folder.
Your index and settings stay; the icons are made again for the new folder on its first start.

### Uninstalling
1. Quit DeepSearch (tray icon → Quit).
2. Delete the `DeepSearch` folder you extracted.
3. Delete `%LOCALAPPDATA%\DeepSearch` (the index and settings).
4. Delete the model: `%USERPROFILE%\.cache\huggingface\hub\models--Snowflake--snowflake-arctic-embed-l-v2.0`.
5. Delete the DeepSearch icons on the Desktop and in the Start menu.

Your own files are never changed, so nothing else needs cleaning up.

## Developers: `uv tool install`
With [uv](https://docs.astral.sh/uv/) (it brings Python 3.12 itself):

```bash
uv tool install git+https://github.com/Reefk/DeepSearch
deepsearch app                       # the desktop app (Windows); or: deepsearch index / search / serve
uv tool upgrade deepsearch           # later: the newest version
uv tool uninstall deepsearch
```

This installs the default ONNX engine only. The optional PyTorch engine (close to 1 GB more) is the
`torch` extra: `uv tool install "deepsearch[torch] @ git+https://github.com/Reefk/DeepSearch"`.

**On Windows with Smart App Control on**, the `deepsearch.exe` launcher that uv makes is blocked
(it isn't signed). Run DeepSearch with the tool's own Python instead (PowerShell):

```powershell
& "$(uv tool dir)\deepsearch\Scripts\python.exe" -m deepsearch app
```

The model downloads on the first `deepsearch app`, or ahead of time with
`deepsearch models download`.
