# Installing Unbury

| You are | Use | Takes |
|---|---|---|
| Anyone on Windows 10 or 11 | **[The portable zip](#the-portable-zip-windows)**: unzip, double-click | a few minutes, plus a one-time model download |
| A developer (Windows, Linux, macOS) | **[`uv tool install`](#developers-uv-tool-install)** | one command |
| A contributor | [From the source](../README.md#quick-start) | `git clone` + `uv sync` |

Everything runs on your computer. Your files and searches never leave it; the internet is used
only to download the search model once. The one exception is off until you turn it on: letting an
[AI assistant](ai-assistants.md) such as Claude search folders you choose.

## The portable zip (Windows)

**You need:** Windows 10 or 11 (64-bit), about 0.4 GB for the app, about 0.6 GB for the search
model (downloaded on the first start), about 1.3 GB more if your folders have photos (the
picture model and the Hebrew translator, downloaded when first needed), and the Microsoft Edge
WebView2 Runtime, which is part of Windows 11 and of Windows 10 with current updates.
**16 GB of memory is recommended:** while it indexes, Unbury can use about 4.5 GB
([measured](performance.md)).

1. Download `Unbury-<version>-windows-x64.zip` from the
   [latest release](https://github.com/Reefk/DeepSearch/releases/latest) (the first one with the
   zip is v0.9.0).
2. Right-click the zip → **Extract All…** → choose a folder you own, such as `Documents` or
   `Downloads` (not `Program Files`). You get one folder, `Unbury`.
3. Open it and double-click **`Unbury Installer.exe`**.
4. Choose **Install**. Unbury is installed for you only, without an administrator, and a tick
   box puts a shortcut on the Desktop. Then you can delete the zip and the extracted folder.
   **Just try it without installing** uses the extracted folder as it is; keep that folder then.

If Windows asks whether to run it, the publisher shown is the **Python Software Foundation**:
`Unbury Installer.exe` is Python's own program, signed by them, renamed. Choose **Run**.
([Why it is built this way](adr/ADR-025-portable-build.md).)

### The first start
- The window opens on **Settings**. Add a folder to search; `Documents` is a good first choice.
- The search model downloads once, with a progress bar (about 0.6 GB; a minute or a few,
  depending on your connection). Meanwhile you can already search by file names and words.
  Then Unbury reads your folder in the background; you can keep searching while it does.
  On a laptop, this pauses while it runs on battery and goes on when plugged in (a switch in
  Settings → Index).
- If the folder has photos (JPEG, PNG, WebP), the picture model downloads the first time they are
  read (about 0.9 GB), so a photo can be found by what it shows ("a dog on the beach"). The first
  Hebrew search that looks for photos downloads a small translator (about 365 MB): the picture
  model reads English, so the photo part of a Hebrew search is translated. To find photos by
  their name only, set `images: search: false` in `%LOCALAPPDATA%\Unbury\config.yaml`.
- Unbury is in the Start menu. It waits in the tray (by the
  clock): press **Ctrl+Shift+Space** anywhere to open the search window.
- To have it ready each time you sign in, turn on **Settings (the gear) → Window → Start with
  Windows**. It starts without opening its window, and uses memory all the time it runs.

### Smart App Control
Windows 11's Smart App Control blocks programs it doesn't trust. It should not block Unbury:
every program in the zip is signed (by the Python Software Foundation or Microsoft), and the zip
was tested with Smart App Control on. If Windows still blocks a file, please
[open an issue](https://github.com/Reefk/DeepSearch/issues) with the file's name. As a last
resort, Smart App Control can be turned off in **Settings → Privacy & security → Windows
Security → App & browser control → Smart App Control settings**.

### Where things are
| What | Where | Size |
|---|---|---|
| The app | `%LOCALAPPDATA%\Programs\Unbury` (or the folder you extracted, if not installed) | ~0.3 GB |
| The index and your settings | `%LOCALAPPDATA%\Unbury` | roughly 1.7 GB per GB of plain *text* (an estimate; documents hold much less text than their file size, so the index is usually far smaller than your folders) |
| The search model | `%USERPROFILE%\.cache\huggingface\hub` | ~0.6 GB |
| The picture model and the translator (only with photos) | `%USERPROFILE%\.cache\huggingface\hub` | ~1.3 GB |
| Photo thumbnails | inside the index | ~6 KB per photo, at most 500 MB (`images.thumbnails_mb`) |

**Settings → Disk use** shows these sizes on your computer. *Clean up the index* gives back space the
index no longer uses, and *Remove old models* deletes models Unbury no longer needs.

The index holds the text of your files and isn't encrypted. On a laptop, Windows' own protection
covers it: **Settings → Privacy & security → Device encryption** (or BitLocker).

### Updating
Download the new zip, extract it, and open `Unbury Installer.exe` in it. It offers to update the installed
version, closes it, and replaces it. Your index and settings stay, and if something goes wrong the
old version is put back. If you already have that version, it says so. If Claude is
connected ([guide](ai-assistants.md)), start it again after an update. Unbury doesn't look for new versions by itself.

Versions up to 0.13.2 can't be closed by the update: quit Unbury first (tray icon → Quit). If you
used one of those from an extracted folder, choose **Install** in the new version, then delete the
old folder.

**From DeepSearch.** Up to v1.1.0 the app was called DeepSearch. The Unbury installer finds it and takes its place:
your index, folders and settings move with it and nothing is indexed again, then the old program and its icons are
removed. Two things to know:
- If you connected Claude, connect it again in **Settings → AI assistants**.
- Use the installer, not **Unbury.exe** in the `app` folder: opened directly, Unbury starts with an empty index.

### Uninstalling
Windows' **Settings → Apps → Installed apps → Unbury → Uninstall**. This removes the program and
its shortcuts. Tick the box to delete the index, the settings and the search models too.

If you ran it without installing: turn off **Settings → Window → Start with Windows**, quit
Unbury (tray icon → Quit), and delete the extracted folder and the two Unbury icons. The
index and settings are in `%LOCALAPPDATA%\Unbury`, the models in
`%USERPROFILE%\.cache\huggingface\hub`.

Your own files are never changed, so nothing else needs cleaning up.

## Developers: `uv tool install`
With [uv](https://docs.astral.sh/uv/) (it brings Python 3.14 itself):

```bash
uv tool install git+https://github.com/Reefk/DeepSearch
deepsearch app                       # the desktop app (Windows); or: deepsearch index / search / serve
uv tool upgrade deepsearch           # later: the newest version
uv tool uninstall deepsearch
```

This installs the default ONNX engine only. The optional PyTorch engine (close to 1 GB more) is the
`torch` extra: `uv tool install "deepsearch[torch] @ git+https://github.com/Reefk/DeepSearch"`.

**On Windows with Smart App Control on**, the `deepsearch.exe` launcher that uv makes is blocked
(it isn't signed). Run Unbury with the tool's own Python instead (PowerShell):

```powershell
& "$(uv tool dir)\deepsearch\Scripts\python.exe" -m deepsearch app
```

The model downloads on the first `deepsearch app`, or ahead of time with
`deepsearch models download`.
