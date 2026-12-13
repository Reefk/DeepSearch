# ADR-015 — The desktop window uses pywebview

- **Status:** accepted
- **Date:** 2026-12-12
- **Phase:** 4
- **Decided by:** the owner ("ok do pywebview"), after asking which option looks best and works on
  every PC

## Context
Phase 4 adds a small floating search box that a global shortcut (Ctrl+Shift+Space) opens. The
search engine is Python, and the UI is our own HTML (Jinja2 + HTMX), which Playwright tests. The
owner's PC runs Smart App Control, which blocks unsigned native code.

## Options considered
| | pywebview | Tauri | Electron | Browser only |
|---|---|---|---|---|
| Draws the window with | the system's web engine (WebView2 on Windows, WebKit on Mac, WebKitGTK on Linux) | the same system engines | its own Chromium | the user's browser |
| Look | set by our HTML/CSS | the same | the same | the same, but inside a browser tab |
| Programs to install | one (Python) | two: a Rust shell plus the Python service | two: Node/Chromium plus the Python service | one |
| Extra size | small | small | ~150 MB | none |
| Build toolchain | none beyond Python | Rust | Node.js | none |
| Floating box + global shortcut | yes (frameless, transparent, on top; shortcut via the Windows API) | yes | yes | no |

Every option draws the window as a web page, so the look depends on our design, not on the
framework. On Windows, pywebview and Tauri even use the same engine.

## Decision
pywebview 6.2 (BSD-3-Clause, with pythonnet and clr_loader under MIT).

**Measured on the owner's PC (2026-12-12):** it passed Smart App Control. A window opened, ran
JavaScript and showed Hebrew. The first start took 7.4 s (the .NET runtime and WebView2 load
cold), the next 1.2 s.

So the app **runs in the background with a tray icon**. The window is created once, hidden, and
the shortcut only shows it, which keeps the target of under 300 ms from shortcut to window.

The global shortcut and the tray icon use the Windows API through ctypes (`RegisterHotKey`,
`Shell_NotifyIcon`), with no extra library. The usual tray library, pystray, is LGPL, against the
license policy.

## Consequences
- **One Python program:** the desktop app, the local service and the model share one process,
  and the model loads once.
- **Mac and Linux:** pywebview uses their own engines (Linux needs the WebKitGTK system package).
  The global shortcut and tray are Windows-only at first; the search page also works in any
  browser through `deepsearch serve`.
- **Windows 11 frosted-glass blur** isn't built into pywebview. If the design wants it, it's one
  Windows API call (`DwmSetWindowAttribute`), tested when the window is built.
- **Tests:** the pages are tested in Edge (locally) and Chromium (CI) with Playwright. The window
  itself gets a Windows smoke test.

## Amendment (2026-12-13, Phase 4 task 5): the window as built
- `deepsearch app` (`desktop/app.py`) runs the service (uvicorn) on a background thread, makes
  the window once (frameless, hidden), and gives the main thread to pywebview's GUI loop. A tray
  thread (`desktop/winapi.py`) owns a hidden window that receives the tray icon's clicks and the
  shortcut (`RegisterHotKey`, `Shell_NotifyIcon`, through ctypes).
- **Measured on the owner's PC:** from the shortcut to a visible window in front, 2.6-10.8 ms
  (6 tries); hiding about 1 ms. Target: under 300 ms.
- **The page asks the app to hide** through its own service (`POST /ui/window/hide`, token and
  Origin checked, and only present inside the app) instead of pywebview's JavaScript bridge: the
  bridge builds its functions with `new Function`, which the page's CSP (no `eval`) refuses.
  Loosening the CSP for it wasn't worth it.
- No taskbar or Alt+Tab entry (`WS_EX_TOOLWINDOW`), rounded corners on Windows 11
  (`DwmSetWindowAttribute`), centred on the main screen. Alt+F4 hides; Quit is in the tray menu.
  A named mutex keeps it to one app per user. The tray icon is drawn in code at the size Windows
  asks for (`desktop/icon.py`), so the repository holds no image file.
- Frosted glass wasn't added: the page's own cream background was the chosen look (owner,
  2026-12-13: "more in cream color").
- On macOS and Linux, `deepsearch app` says to use `deepsearch serve` and a browser for now.
