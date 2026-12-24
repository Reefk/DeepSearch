# ADR-019 — Security of the local service

- **Status:** accepted
- **Date:** 2026-12-12
- **Phase:** 4
- **Decided by:** the owner approved the Phase 4 plan, which set out these checks

## Context
`deepsearch serve` runs a web service on the user's computer: the search window talks to it, and
so does `deepsearch search` while it runs. It can read the index (file names, snippets of the
user's private files) and open files. Listening on 127.0.0.1 keeps other computers out, but not
everything on this one:
- **Any website** open in the browser can send requests to `http://127.0.0.1:<port>`. With **DNS
  rebinding**, a site points its own domain at 127.0.0.1, so the browser treats the answers as the
  site's own and lets its scripts read them.
- **Other programs and users** on the computer can connect too.
- **Paths:** a request that names a file could try to reach outside the indexed folders.

## Decision
Checks run in a middleware, before any endpoint (`api/security.py`, `api/app.py`):
1. **Bind to 127.0.0.1 only.** Not `0.0.0.0`, never configurable.
2. **Host header** must be `127.0.0.1:<port>` or `localhost:<port>`, otherwise 403. This stops DNS
   rebinding: the browser sends the attacker's domain as the Host.
3. **Origin header**, when a browser sends one, must be the service's own address, otherwise 403. A
   page on another site can't make the service act, for example open a file.
4. **A secret token,** new at every start (32 random bytes), required on every `/api` request, in
   the `X-DeepSearch-Token` header (CLI, window) or the `deepsearch_token` cookie (the search page).
   It's compared in constant time. `/healthz` needs no token and tells nothing about the index.
   Local clients find the token in `service.json` in the per-user folder (ADR-020), which only
   this user can read.
5. **No paths from requests:**
   - files are named by their database id, never by a path;
   - a file is opened only if it is inside `index.roots` after resolving `..` and links, and
     still exists;
   - a preview's passage must belong to the file asked for;
   - previews come from the stored text, never by opening the file. (PDF pages do, since
    Phase 14: see the last amendment.)
6. **Privacy:** uvicorn's request log is off (a URL can hold query text), and the OpenAPI page
   (`/docs`), which loads scripts from the internet, is off; the description stays at
   `/api/openapi.json`, behind the token.
7. **Opening a file is a POST**, not the roadmap's GET, because it does something: the Origin check
   covers it, and a link or image on another site can't trigger it.

## Options not taken
- **CORS rules alone:** CORS only limits what a script may read from an answer. The request still
  reaches the service, and DNS rebinding gets around CORS entirely.
- **A fixed token in config.yaml:** it would be one more secret on disk that never changes. A
  per-start token dies with the service.
- **HTTPS on localhost:** it needs a local certificate authority and adds nothing against these
  attacks once the Host, Origin and token checks are in place.

## Consequences
- Tests: unit tests for each check (`tests/unit/test_api_security.py`), and every endpoint without
  the token, with the wrong Host and from another Origin (`tests/integration/test_api.py`).
- The search page (task 4) gets the token as a cookie set when the desktop window first loads it.
- Adding folders (task 6) will check the folder exists and is a folder; it adds to `index.roots`,
  which then limits what can be opened.

## Amendment (2026-12-13, Phase 4 task 4): the search page
The page and its HTML pieces (`/`, `/ui/*`) hold the same private data as `/api`, so:
- **Everything needs the token** except `/healthz` and `/static/*` (the page's own CSS and
  scripts, which hold no data). A request without it gets 401: JSON for `/api`, a short page
  saying how to open DeepSearch for the rest.
- **Logging in:** the window (task 5) opens `/?token=...` once. The answer stores the token in
  a cookie (`HttpOnly`: scripts can't read it; `SameSite=Strict`: never sent with a request from
  another site) and redirects to `/`, so the token doesn't stay in the address. A wrong token gets
  401 and no cookie. Until the window exists, `deepsearch serve` prints this link.
- **Content-Security-Policy** on every answer: scripts, styles and requests only from the
  service itself; no inline scripts or styles, no `eval`; no other page may frame it. The page is
  written to need none of those (HTMX's own inline style and `eval` are turned off in its
  config). Even if a file name or passage got past Jinja2's escaping, the browser wouldn't run it.
- **No caching** (`Cache-Control: no-store`) of anything but `/static`, `Referrer-Policy:
  no-referrer`, `X-Content-Type-Options: nosniff`.
- **Opening a file** from the page is `POST /ui/open/{id}`, with the same checks as the API.
- **Known limit:** browsers keep cookies per host, not per port, so a browser would also send
  the cookie to another service on `127.0.0.1`. The window (task 5) has its own cookie store; in an
  ordinary browser the token still dies when the service stops.

## Amendment (2026-12-13, Phase 4 task 5): the desktop app
- **Show in folder** (`POST /api/files/{id}/reveal`, `POST /ui/reveal/{id}`) opens the file
  manager on the file's folder. Same checks as opening: the file must be inside `index.roots`
  and still exist; the path goes to Explorer as one argument, never through a shell.
- **`POST /ui/window/hide`** exists only inside `deepsearch app`. It needs the token and passes
  the Origin check like every POST, so another website can't hide the window (the worst it could
  do anyway).
- The window keeps its cookie in memory only (pywebview's private mode), so the token never
  reaches the disk.

## Amendment (2026-12-13, Phase 4 task 6): settings and background indexing
- New endpoints change the folder lists and the index: `GET/POST /api/folders`,
  `/api/folders/remove`, `/exclude`, `/include`, `POST /api/index`, `/api/index/stop`,
  `DELETE /api/index`, and the page's `/ui/settings*`, `/ui/index/*`, `/ui/progress`. They need
  the token like everything else, and every change is a POST (or DELETE), so the Origin check
  stops another website from adding a folder or deleting the index.
- A folder must be an existing, absolute folder; it's resolved before it's saved. Files are still
  opened only inside `index.roots`, which is now the list the user set. Deleting the index removes
  only the index's own files, never the user's.
- The folder lists are written to `config.yaml` only (`index.roots`, `index.exclude_folders`),
  through a temporary file and an atomic replace, with a `.bak` copy of the previous file.
- Progress shows the current file's name on the page only (the user's own screen); it's never
  logged.

## Amendment (2026-12-24, Phase 14): security review
Checked on a test copy with made-up files, by attacking it and by reading the code:
- **Forged requests:** every address in the API description, without a token, with a wrong one, from another host name
  and from another website. All 200 were refused. Tricks with `..` in `/static` reach nothing.
- **Pages:** a file whose text is a script is shown as text; the browser rule above is on.
- **Logs:** a search and a file's content did not appear in the console output; the crash log keeps no
  messages or values at all (its own tests check that).
- **Office files** that point at another file on the disk, or multiply their own text, read
  nothing they shouldn't.
- **The installer** deletes only files on its own list, refuses a list that names anything outside
  the folder, and refuses a folder that is a link.
- **Libraries:** `pip-audit` found one known hole, CVE-2026-137940 in Pillow 13.0.0 (no fixed
  version yet). It is in `ImageMath`, which DeepSearch never uses.

Fixed: a Word file wasn't checked for its unpacked size (a 0.7 MB one took 2.2 GB of memory);
Pillow could open a "photo" as any format it knows, now only common ones; an id over 64 bits gave
an internal error instead of 404.

**Accepted limits:** another program the same user runs can read `service.json`, and also the
files themselves. The index holds the text of the files unencrypted, in the user's own folder.

## Amendment (2026-12-24, Phase 14): the PDF page in the preview
`GET /ui/page/{id}` draws the page a passage is on from the PDF itself, so a preview now reads the
user's file. Reviewed after it was added:
- the same checks as opening a file (inside `index.roots` after resolving `..` and links, still
  there), and the passage must belong to the file;
- not for a file that changed since it was indexed, or whose content is only in the cloud (reading
  it would download it);
- the file is only read, and the picture is never stored. The answer needs the token and isn't cached.

**Accepted limit:** the page is drawn inside the app, while indexing reads PDFs in a process of its
own. A damaged PDF that crashes PDFium while drawing would close the app. Only PDFs that indexing
already read get this far, which makes it unlikely.
