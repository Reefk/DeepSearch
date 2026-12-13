# ADR-022 — The desktop app starts from an icon; one app per data folder

- **Status:** accepted
- **Date:** 2026-12-13
- **Phase:** 4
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
   blocked by Smart App Control; left for Phase 12.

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
  "DeepSearch" needs an AppUserModelID, left for later.
- Two data folders can run two apps at once. That's rare, and each uses its own index.
- Moving the project or its environment means running `deepsearch desktop-icon` again.
