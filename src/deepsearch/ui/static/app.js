// Unbury search page: keyboard and selection. HTMX does the requests and swaps; this file
// only moves the selection, loads the preview of the selected result and opens files.
// Keys: Up/Down select, Enter opens, Ctrl+Enter shows in folder, Esc clears the search
// (in the desktop app it closes the window). Focus stays in the search box.
// Files and photos are grids of cards: Left/Right move one card and Up/Down one row; Ctrl
// or Shift with Left/Right still edit the search text.
// In the Images tab the photos fill the window; the button beside "Sort by" adds the preview.
// The tabs (All, Documents, Images) set the file type menu, which is what the server reads.
// In the desktop app (body[data-window]) it also hides the window: a click on another window, a file
// opened, the minimize button (POST /ui/window/hide). Esc and the close button close it (POST
// /ui/window/close): it leaves the taskbar too, and the app keeps running in the tray. F11, like the full screen button, switches the window to full screen and back.
// Settings (the gear, or at once when no folder is set yet) replace the results while open; Esc
// closes them. While they're open, a click on another window doesn't hide this one: the user may be
// copying a folder's path from Explorer. Nor while a search runs: a slow one would look like a crash.
"use strict";

(function () {
  const input = document.getElementById("q");
  const hits = document.getElementById("hits");
  const side = document.getElementById("side"); // the preview beside the photos, on or off
  const PREVIEW_DELAY_MS = 80; // holding an arrow key doesn't fire a preview per step
  let previewTimer = null;
  const inWindow = document.body.dataset.window === "1";
  const hideOnBlur = document.body.dataset.hideOnBlur === "1";
  const gear = document.getElementById("gear");

  function settingsOpen() {
    return document.body.classList.contains("settings-open");
  }

  function openSettings() {
    document.body.classList.add("settings-open");
  }

  function closeSettings() {
    leaveSettings();
    input.focus();
  }

  // Every action in the settings swaps the whole panel: show the page the user was on again.
  let settingsPage = "folders";
  function showSettingsPage(name) {
    settingsPage = name;
    for (const part of document.querySelectorAll(".settings-page")) part.hidden = part.id !== name;
    for (const button of document.querySelectorAll("[data-settings-page]")) {
      if (button.dataset.settingsPage === name) button.setAttribute("aria-current", "page");
      else button.removeAttribute("aria-current");
    }
  }

  function leaveSettings() {
    settingsPage = "folders";
    document.body.classList.remove("settings-open");
    htmx.trigger("#folder", "folders-changed"); // a folder may have been added or removed
  }

  function hideWindow() {
    if (inWindow) fetch("/ui/window/hide", { method: "POST" });
  }

  function closeWindow() {
    fetch("/ui/window/close", { method: "POST" });
  }

  function searching() {
    // HTMX marks a section while its request runs, also until one that fails has ended.
    return Boolean(hits.querySelector("#names.htmx-request, #results.htmx-request"));
  }

  function allHits() {
    // Not the folded "closest matches" under "No results found": the arrows skip what isn't shown.
    return Array.from(hits.querySelectorAll(".hit")).filter(
      (hit) => !hit.closest("details:not([open])"),
    );
  }

  function selected() {
    return hits.querySelector('.hit[aria-selected="true"]');
  }

  function select(hit) {
    const current = selected();
    if (current === hit) return;
    if (current) current.setAttribute("aria-selected", "false");
    if (!hit) {
      input.removeAttribute("aria-activedescendant");
      return;
    }
    hit.setAttribute("aria-selected", "true");
    input.setAttribute("aria-activedescendant", hit.id);
    hit.scrollIntoView({ block: "nearest" });
    clearTimeout(previewTimer);
    previewTimer = setTimeout(() => showPreview(hit), PREVIEW_DELAY_MS);
  }

  function previewShown() {
    return document.body.dataset.view !== "images" || side.getAttribute("aria-pressed") === "true";
  }

  function showPreview(hit) {
    if (!previewShown()) return; // the photos fill the window
    const params = new URLSearchParams({ q: input.value });
    if (hit.dataset.chunk) params.set("chunk", hit.dataset.chunk);
    htmx.ajax("GET", `/ui/preview/${hit.dataset.file}?${params}`, {
      target: "#preview",
      swap: "innerHTML",
    });
  }

  function openSelected(action) {
    const hit = selected();
    if (!hit) return;
    htmx.ajax("POST", `/ui/${action}/${hit.dataset.file}`, { target: "#toast", swap: "innerHTML" });
  }

  function move(step) {
    const list = allHits();
    if (!list.length) return;
    const at = list.indexOf(selected());
    const next = at < 0 ? 0 : Math.min(Math.max(at + step, 0), list.length - 1);
    select(list[next]);
  }

  function inGrid() {
    const hit = selected() || allHits()[0];
    return Boolean(hit && hit.closest(".list.grid, .list.cards"));
  }

  function moveRow(step) {
    // Up or Down: to the card above or below, also from one grid to the next (names, photos, files).
    const list = allHits();
    const at = list.indexOf(selected());
    if (at < 0 || !inGrid()) return move(step);
    const from = list[at].getBoundingClientRect();
    const ahead = (step > 0 ? list.slice(at + 1) : list.slice(0, at).reverse()).filter(
      (hit) => Math.sign(hit.getBoundingClientRect().top - from.top) === step,
    );
    if (!ahead.length) return;
    const row = ahead[0].getBoundingClientRect().top;
    const distance = (hit) => Math.abs(hit.getBoundingClientRect().left - from.left);
    select(
      ahead
        .filter((hit) => hit.getBoundingClientRect().top === row)
        .reduce((best, hit) => (distance(hit) < distance(best) ? hit : best)),
    );
  }

  // A PDF's page takes a moment to draw: the text is there first. These events don't bubble.
  document.getElementById("preview").addEventListener(
    "load",
    (event) => {
      if (event.target.matches(".page-picture")) event.target.classList.add("drawn");
    },
    true,
  );

  function clearPreview() {
    document.getElementById("preview").innerHTML =
      '<div class="empty">Select a result to preview it here.</div>';
  }

  // Typing a search closes the settings: the results come back.
  input.addEventListener("input", () => {
    if (settingsOpen()) leaveSettings();
  });

  // The filters read in the query (the chips under the search box): ✕ removes one, "+" puts it
  // back. A new search starts with all of them: when the box was emptied or typed over.
  const ignore = document.getElementById("ignore");

  function setIgnored(kinds) {
    ignore.value = kinds.join(" ");
    ignore.dispatchEvent(new Event("change", { bubbles: true }));
  }

  document.addEventListener("click", (event) => {
    const chip = event.target.closest("[data-remove-filter], [data-restore-filter]");
    if (!chip) return;
    const kinds = ignore.value.split(" ").filter(Boolean);
    const { removeFilter, restoreFilter } = chip.dataset;
    setIgnored(removeFilter ? [...kinds, removeFilter] : kinds.filter((k) => k !== restoreFilter));
    input.focus();
  });
  input.addEventListener("input", () => {
    if (input.value.trim().length <= 1) ignore.value = "";
    if (!input.value.trim()) document.getElementById("filters").replaceChildren();
  });

  // The tabs: All is every type, Images only photos; Documents is every other file, or the one type
  // chosen in the menu.
  const type = document.getElementById("type");
  const tabs = Array.from(document.querySelectorAll(".tab"));

  function showTab() {
    const view = ["", "images"].includes(type.value) ? type.value : "files";
    document.body.dataset.view = view || "all";
    for (const tab of tabs) tab.setAttribute("aria-pressed", String(tab.dataset.tab === view));
  }

  side.addEventListener("click", () => {
    const shown = side.getAttribute("aria-pressed") !== "true";
    side.setAttribute("aria-pressed", String(shown));
    document.body.classList.toggle("with-preview", shown);
    const hit = selected();
    if (shown && hit) showPreview(hit);
    if (hit) hit.scrollIntoView({ block: "nearest" }); // the rows have another length now
    input.focus();
  });

  function chooseType(value) {
    if (type.value !== value) {
      type.value = value;
      type.dispatchEvent(new Event("change", { bubbles: true }));
    }
    input.focus();
  }

  type.addEventListener("change", showTab);
  for (const tab of tabs) {
    tab.addEventListener("click", () => {
      if (tab.getAttribute("aria-pressed") !== "true") chooseType(tab.dataset.tab);
    });
  }
  showTab(); // a reloaded page may keep the menu's last choice

  input.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && settingsOpen()) return; // the settings close (below)
    const sideways = event.key === "ArrowLeft" || event.key === "ArrowRight";
    if (sideways && inGrid() && !event.ctrlKey && !event.shiftKey && !event.metaKey) {
      event.preventDefault();
      // In a right-to-left page the first photo is on the right: Left then moves forward.
      const forward = (event.key === "ArrowRight") !== (getComputedStyle(hits).direction === "rtl");
      move(forward ? 1 : -1);
    } else if (event.key === "ArrowDown") {
      event.preventDefault();
      moveRow(1);
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      moveRow(-1);
    } else if (event.key === "Enter") {
      event.preventDefault();
      openSelected(event.ctrlKey || event.metaKey ? "reveal" : "open");
    } else if (event.key === "Escape" && !inWindow) {
      event.preventDefault();
      input.value = "";
      input.dispatchEvent(new Event("input", { bubbles: true }));
      clearPreview();
    }
  });

  // F11: full screen and back, as the button does (the answer is the button in its new state).
  document.addEventListener("keydown", (event) => {
    if (event.key !== "F11" || !inWindow) return;
    event.preventDefault();
    htmx.ajax("POST", "/ui/window/full-screen", { target: "#full-screen", swap: "outerHTML" });
  });
  // The window's buttons don't take the focus: typing goes on in the search box.
  const windowButtons = document.querySelector(".window-buttons");
  if (windowButtons) windowButtons.addEventListener("mousedown", (event) => event.preventDefault());

  // The window coming back (shortcut, tray): ready to type, the last search selected.
  window.addEventListener("focus", () => {
    if (settingsOpen()) return;
    input.focus();
    input.select();
  });
  window.addEventListener("blur", () => {
    if (hideOnBlur && !settingsOpen() && !searching()) hideWindow();
  });

  // Copies the text beside the button; if the browser refuses, selects it for Ctrl+C.
  async function copyText(button) {
    const text = button.parentElement.querySelector("pre");
    try {
      await navigator.clipboard.writeText(text.textContent);
      button.textContent = "Copied";
      setTimeout(() => { button.textContent = "Copy"; }, 2000);
    } catch {
      getSelection().selectAllChildren(text);
    }
  }

  if (gear) {
    // The gear loads the panel (hx-get); a second press closes it instead.
    gear.addEventListener("htmx:confirm", (event) => {
      if (settingsOpen()) {
        event.preventDefault();
        closeSettings();
      }
    });
    document.addEventListener("click", (event) => {
      if (event.target.closest("[data-close-settings]")) closeSettings();
      const menu = event.target.closest("[data-settings-page]");
      if (menu) {
        // The note is about something done on the page left behind.
        document.querySelector(".settings-body > .message")?.remove();
        showSettingsPage(menu.dataset.settingsPage);
        document.getElementById("settings").scrollTop = 0;
      }
      const copy = event.target.closest("[data-copy]");
      if (copy) copyText(copy);
    });
    document.addEventListener("change", (event) => {
      const look = { theme: "theme", text_size: "textSize", accent: "accent" }[event.target.name];
      if (look) document.documentElement.dataset[look] = event.target.value;
    });
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && settingsOpen()) {
        event.preventDefault();
        closeSettings();
      }
    });
    // No folder yet: open the settings at once. (Not gear.click(): this script runs before
    // HTMX has set up the page's elements.)
    if (document.body.dataset.firstRun === "1") {
      htmx.ajax("GET", "/ui/settings", { target: "#settings", swap: "innerHTML" });
    }
  }

  hits.addEventListener("click", (event) => {
    if (event.target.closest("[data-all-photos]")) {
      chooseType("images");
      return;
    }
    const hit = event.target.closest(".hit");
    if (hit) select(hit);
    input.focus();
  });

  hits.addEventListener("dblclick", (event) => {
    const hit = event.target.closest(".hit");
    if (!hit) return;
    select(hit);
    openSelected("open");
  });

  // Esc closes the desktop app's window, wherever the focus is. Not when it already did something
  // else (closed the settings, above), nor while it closes the open list of file types.
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || !inWindow || event.defaultPrevented || event.isComposing) return;
    if (CSS.supports("selector(select:open)") && document.querySelector("select:open")) return;
    event.preventDefault(); // the search text stays, selected when the window comes back
    closeWindow();
  });

  // After new results arrive: keep the selection if its section wasn't replaced, else select the
  // first result. Names arrive first, so the first name match is previewed at once.
  document.body.addEventListener("htmx:afterSwap", (event) => {
    const swapped = event.detail.target;
    if (swapped.id === "settings") {
      openSettings();
      showSettingsPage(settingsPage);
      // HTMX gives a switch its focus back (by its id); else start at the page's first field.
      if (swapped.contains(document.activeElement)) return;
      const first = document.getElementById(settingsPage).querySelector("input");
      if (first) first.focus({ preventScroll: true });
      return;
    }
    if (swapped.id === "toast") {
      // Only opening a file or its folder answers into the toast.
      if (!swapped.querySelector(".error")) hideWindow();
      return;
    }
    if (swapped.id !== "names" && swapped.id !== "results") return;
    if (selected()) return;
    const first = allHits()[0];
    if (first) select(first);
    else clearPreview();
  });
})();
