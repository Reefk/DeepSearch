# ADR-030 — DeepSearch installs, updates and uninstalls itself from the zip

- **Status:** accepted (owner, 2026-12-24)
- **Date:** 2026-12-24
- **Phase:** 14

## Context
The portable zip (ADR-025) works with Smart App Control, but the user had to pick a folder, keep it
where it was, replace it by hand for each update, and delete things in five places to uninstall. A
usual installer (`.exe` or `.msi`) needs a paid signature, or Smart App Control blocks it.

## Options considered
| | For | Against |
|---|---|---|
| An installer program (Inno Setup, MSI) | what people know | unsigned, so blocked by Smart App Control; a new build tool |
| **The app in the zip installs itself** | nothing unsigned: Python's signed program runs our code | the zip still has to be extracted first |
| Stay with the portable folder | nothing to build | updating and uninstalling by hand |

## Decision
- **The zip shows one program, `DeepSearch Installer.exe`**, beside a read-me and an `app` folder with
  everything else, which is all that gets installed. The installer is a second copy of Python's signed
  program. Three files that Windows wants beside it are there too, marked hidden (7 MB, twice).
- **It offers to install DeepSearch**, for this user only, in
  `%LOCALAPPDATA%\Programs\DeepSearch`: no administrator. A tick box, on at first, puts a shortcut
  on the Desktop. A small link, "Just try it without installing", keeps the portable way.
- **A newer version opened from its zip offers to update** the installed one. The same or an older
  one says that there is nothing to update, and offers to open the installed app (since v1.0.0: before,
  it opened the app without a word, which looked like an update that failed).
- **Settings → Apps lists it** (a key in the user's own registry). Uninstalling removes the program
  and its shortcuts. The index, settings and models stay unless a box, off at first, is ticked.
- **All or nothing:** a new version is copied next to the old one, checked by size, and swapped in by
  renaming. If that fails, the old version comes back.
- **Only its own files are deleted.** The build writes `files.txt`, a list of the program's files.
  Replacing and uninstalling go by that list, refuse a path that leads outside the folder and a
  folder that is a link, and leave every other file.
- **The running app is asked to close** by a window message, as the second start already does to open
  the window. Versions up to 0.13.2 don't know it, so the user is asked to quit those from the tray.
- The setup window is a page in the app's own window library (pywebview), in the app's style.

## Evidence
The real zip, marked as downloaded and with Smart App Control on, in a sandbox folder: installed in
9 s (290 MB), updated in 12 s, uninstalled in 5 s; the app opened after the first two, and nothing
of the program was left after the third.

Trying it for real found three faults that the unit tests, and pictures of the page alone, had not:
- pywebview's `on_top`, switched off while the page loads, froze the window;
- Python keeps `lib.zip` open after looking up a package's version, so the program couldn't delete
  itself until that was closed;
- .NET crashed when the uninstaller ended normally, with its files already gone.

## Consequences
- DeepSearch doesn't look for updates by itself: it goes online only to download models.
- A running program can't be deleted on Windows, only moved: the uninstaller moves its own last files
  to a new folder in Temp, which is deleted 20 seconds after it ends.
- Installing needs the disk space twice until the user deletes the extracted folder.
