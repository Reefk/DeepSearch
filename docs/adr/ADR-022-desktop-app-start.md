# ADR-022 — The desktop app starts from an icon; one app per data folder

- **Status:** accepted
- **Date:** 2026-12-13
- **Phase:** 4
- **Phase numbers updated 2026-12-14 (roadmap reorder).**
- **Decided by:** the owner (asked for a desktop app to start from, and a start banner; chose
  "Per data folder")

## Context
`deepsearch app` ran from a terminal only. The owner wanted to start it like any app, see that it
runs, and click it again to bring the window back. Smart App Control blocks unsigned launcher
`.exe` files on the owner's PC, so a packaged `.exe` is out for now.

A Windows smoke test also has to start a real app while the developer's own app may be running,
without blocking it or opening its window.

## Options considered
**The icon**
1. **A shortcut (`.lnk`) to `pythonw.exe -m deepsearch app`** (chosen): no console window, no new
   executable to sign. Made through the Windows API (`IShellLinkW` + `IPersistFile`, ctypes).
2. **The same shortcut made by `WScript.Shell`** (first version): simpler, but it saves only paths
   that fit the PC's code page. A Hebrew folder failed on the English CI runner, and a Greek one
   on the Hebrew PC.
3. **A packaged `.exe` (PyInstaller and similar):** one file to double-click, but unsigned, so
   blocked by Smart App Control; left for Phase 14.

**One app at a time**
1. **One per data folder** (chosen): the lock and the "open your window" message are named after
   the per-user folder (a hash of its path).
2. **One per Windows user:** simpler, but the smoke test could then only run when no app is open.

## Decision
`deepsearch desktop-icon` writes the tray icon as a multi-size `.ico` and puts a shortcut on the
Desktop and in the Start menu. Starting the app while it runs (the icon or `deepsearch app`) sends
the running app a registered window message that opens its window; this is checked before the
model loads, so a second click is instant. On start, a Windows notification says the app runs
and how to open it (`desktop.start_banner`). The lock and the message are per data folder.

## Evidence
- `tests/integration/test_desktop.py`: a real shortcut with a Hebrew and a Greek folder name,
  read back; the open message reaches a running tray.
- `tests/e2e/test_desktop_smoke.py`: the real app on its own folder shows its window, takes its
  shortcut and answers on its port, about 2 s, also with the owner's app open.
- On the owner's PC, `pythonw` runs under Smart App Control.

## Consequences
- Running from a terminal still shows errors; from the icon they go to the crash log (ADR-021).
- The notification's header may read "Python", since Windows names it after the program; showing
  "DeepSearch" needs an AppUserModelID, left for later. (Done, see the amendment below.)
- Two data folders can run two apps at once. That's rare, and each uses its own index.
- Moving the project or its environment means running `deepsearch desktop-icon` again.

## Amendment (2026-12-13, after v0.4.0): a taskbar button
The owner asked to see DeepSearch with the running apps on the taskbar, and chose **always
there, on by default** over "only while the window is open". So `desktop.taskbar: true` gives
the window a taskbar button and its own icon, and "hide" (Esc, a click elsewhere, Alt+F4)
minimizes it instead. Off, it is the tray-only app above, and a switch in Settings changes it
at once (the window is hidden and shown, so the taskbar notices). Details:
- Pressing the window's own taskbar button takes the focus first, which the page reads as a
  click elsewhere. If DeepSearch minimized then, the end of the click would restore it, so
  while the taskbar has the focus the app waits half a second and minimizes only if Windows
  hasn't and the window didn't get the focus back.
- The user minimizes and restores it from the taskbar too; pywebview reports that on threads
  of its own, out of order, so the app reads the window's real state from Windows each time.
- The owner saw Python's logo on the button: Windows groups a window under the program that
  runs it (`pythonw.exe`). So the app sets its own AppUserModelID, `DeepSearch.App`, before it
  makes any window, and `deepsearch desktop-icon` writes the same ID into the shortcuts
  (`System.AppUserModel.ID`, through the shortcut's `IPropertyStore`). The taskbar then shows
  the shortcut's name and icon, and pinning pins DeepSearch.

## Amendment (2026-12-18, Phase 9): Smart App Control now blocks the venv's `pythonw.exe`
The shortcut's `.venv\Scripts\pythonw.exe` (and uv's own `pythonw.exe`) are not signed, and on
2026-12-18 Smart App Control blocked them on the owner's PC, though they ran on 2026-12-13: their
reputation verdict changed. `deepsearch desktop-icon` still works on PCs without Smart App
Control. The portable build (ADR-025) starts from Python's own signed `pythonw.exe` instead.

## Amendment (2026-12-24): Esc closes the window
Owner's decision. Esc (one press, also with text in the search box), a new ✕ button and Alt+F4 take
the window off the screen **and** the taskbar; the app keeps running in the tray. A click elsewhere,
opening a file and the minimize button still minimize it. Before, Esc cleared the text first and then
minimized. With no tray icon, closing only minimizes, so the window can always be reached. In a
browser Esc still clears the search. Opening Settings or the list of file types: Esc closes those first.
