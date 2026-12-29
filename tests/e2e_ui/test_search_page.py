"""The search page as a user works it, in a real browser: type, see the right file first with the
words marked, read the passage, open it with the keyboard, filter by type, open Settings."""

import re
from pathlib import Path

import pytest
from model_cache import add_model
from playwright.sync_api import Page, Route, expect
from ui_site import Site, wait_until

from deepsearch.models.registry import get_model
from deepsearch.search import factory
from deepsearch.search.trust import Signals

FIRST_HIT = "#hits .hit >> nth=0"


def test_a_small_green_bar_shows_how_much_is_indexed(page: Page) -> None:
    bar = page.locator("#share progress")
    expect(bar).to_be_visible()
    expect(page.locator("#share")).to_contain_text("%")
    box = bar.bounding_box()
    assert box is not None and box["height"] <= 8 and box["width"] <= 120  # not too big


"""The first row of the list: file names come first, then the best passages."""
FIRST_PASSAGE = "#results .hit >> nth=0"
SOURDOUGH = "recipe-sourdough-bread.txt"


class MissingWord:
    """Stands in for the "No results found" rule (ADR-024): this page searches by words only, so
    there is no cosine to judge; here a query word that is in no file is enough. The real rule
    and its cut-offs are measured by `eval` with the real model."""

    def hides(self, found: Signals) -> bool:
        return found.coverage is not None and found.coverage < 1


def search(page: Page, query: str) -> None:
    page.locator("#q").fill(query)  # fires "input", which htmx listens to


def test_the_page_opens_ready_to_type(page: Page) -> None:
    expect(page.locator("#q")).to_be_focused()
    expect(page.locator("#results")).to_contain_text("Type to search")
    expect(page.locator("#count")).to_have_text(re.compile(r"^\d{2,3} files$"))


def test_the_file_named_like_the_search_comes_first(page: Page) -> None:
    search(page, "sourdough")

    expect(page.locator(FIRST_HIT).locator(".name")).to_have_text(SOURDOUGH)
    expect(page.locator("#took")).to_have_text(re.compile(r"^\d+ ms$"))


def test_a_file_found_by_its_words_shows_them_marked(page: Page) -> None:
    search(page, "hydration autolyse")  # words in the recipe, not in its name

    first = page.locator(FIRST_PASSAGE)
    expect(first.locator(".name")).to_have_text(SOURDOUGH)
    expect(first.locator(".snippet mark").first).to_have_text(
        re.compile("hydration|autolyse", re.I)
    )


def test_a_file_name_is_found_as_it_is_typed(page: Page) -> None:
    search(page, "espresso")

    expect(page.locator("#names")).to_contain_text("espresso-machine-manual.pdf")


def test_clicking_a_result_shows_its_passage(page: Page) -> None:
    search(page, "hydration autolyse")
    page.locator(FIRST_PASSAGE).click()

    preview = page.locator("#preview")
    expect(preview.locator(".name")).to_have_text(SOURDOUGH)
    expect(preview.locator(".passage mark").first).to_have_text(
        re.compile("hydration|autolyse", re.I)
    )
    expect(preview.locator("button.open")).to_be_visible()


def test_details_say_where_and_how_a_file_was_found(page: Page) -> None:
    search(page, "hydration autolyse")
    first = page.locator(FIRST_PASSAGE)
    expect(first.locator(".why-words")).to_be_hidden()  # a quiet list

    first.get_by_text("Details").click()

    expect(first.locator(".place")).to_have_text(re.compile("^lines? "))
    expect(first.locator(".why-words")).to_be_visible()
    expect(first).to_have_attribute("aria-selected", "true")


def test_a_long_passage_stays_on_its_sheet(page: Page) -> None:
    page.set_viewport_size({"width": 880, "height": 560})  # a small window
    search(page, "hydration autolyse")
    page.locator(FIRST_PASSAGE).click()
    expect(page.locator("#preview .passage")).to_be_visible()

    assert page.locator("#preview .sheet").evaluate("s => s.scrollHeight <= s.clientHeight")
    expect(page.locator("#preview button.open")).to_be_in_viewport()


def test_enter_opens_the_selected_file_and_ctrl_enter_its_folder(page: Page, site: Site) -> None:
    search(page, "sourdough")
    expect(page.locator(FIRST_HIT).locator(".name")).to_have_text(SOURDOUGH)
    expect(page.locator("#took")).not_to_be_empty()  # both sections are in, nothing moves
    opened_before, revealed_before = len(site.recorded.opened), len(site.recorded.revealed)

    page.locator("#q").press("ArrowDown")
    expect(page.locator(FIRST_HIT)).to_have_attribute("aria-selected", "true")
    page.locator("#q").press("Enter")
    expect(page.locator("#toast")).not_to_be_empty()
    page.locator("#q").press("Control+Enter")

    assert wait_until(lambda: len(site.recorded.revealed) == revealed_before + 1)
    assert site.recorded.opened[opened_before:] == [site.corpus / "home" / "recipes" / SOURDOUGH]


def test_the_type_filter_keeps_only_that_type(page: Page) -> None:
    search(page, "warranty")
    expect(page.locator(FIRST_PASSAGE)).to_be_visible()

    page.locator("#type").select_option("pdf")

    badges = page.locator("#results .hit .badge")
    expect(badges.first).to_have_text("PDF")
    for text in badges.all_inner_texts():
        assert text == "PDF"


def test_escape_clears_the_search(page: Page) -> None:
    search(page, "sourdough")
    expect(page.locator(FIRST_HIT)).to_be_visible()

    page.locator("#q").press("Escape")

    expect(page.locator("#q")).to_have_value("")
    expect(page.locator("#results")).to_contain_text("Type to search")


def test_settings_show_the_folder_that_is_searched(page: Page, site: Site) -> None:
    page.locator("#gear").click()

    expect(page.locator("#settings")).to_contain_text(str(site.corpus))


def test_the_settings_show_one_page_at_a_time_and_start_at_the_folders(page: Page) -> None:
    menu = page.get_by_role("navigation", name="Settings pages")
    shown = page.locator(".settings-page:visible")
    page.locator("#gear").click()
    expect(page.get_by_role("textbox", name="Folder to search")).to_be_focused()

    for name in ("AI assistants", "General", "Storage", "About", "Folders"):
        menu.get_by_role("button", name=name).click()
        expect(shown).to_have_count(1)
        expect(menu.locator("[aria-current]")).to_have_text(name)
        footer = page.locator(".status").bounding_box()
        assert footer and footer["y"] + footer["height"] == 700  # at the bottom of the window

    menu.get_by_role("button", name="Storage").click()
    page.get_by_role("button", name="Delete index…").click()
    expect(page.get_by_text("Delete the whole index?")).to_be_visible()  # still on this page
    page.get_by_role("button", name="Cancel").click()
    expect(page.get_by_text("Delete the whole index?")).to_have_count(0)
    expect(menu.locator("[aria-current]")).to_have_text("Storage")

    page.keyboard.press("Escape")
    page.locator("#gear").click()
    expect(menu.locator("[aria-current]")).to_have_text("Folders")


def test_settings_show_disk_use_and_clean_up_the_index(page: Page) -> None:
    page.locator("#gear").click()
    page.get_by_role("button", name="Storage").click()
    disk = page.locator("#disk")
    expect(disk).to_contain_text("Index in all")
    expect(disk.locator("table")).to_have_count(1)  # no models on this computer

    disk.get_by_role("button", name="Clean up the index").click()

    note = page.locator("#settings .message")
    expect(note).to_contain_text(re.compile("given back to the disk|already tidy"))
    expect(page.locator("#disk")).to_contain_text("Index in all")  # added up again


def test_old_models_go_after_a_confirmation(page: Page, model_cache: Path) -> None:
    name = "intfloat/multilingual-e5-small"
    old = add_model(model_cache, name, get_model(name).revision, {"model.onnx": b"0" * 4096})
    page.locator("#gear").click()
    page.get_by_role("button", name="Storage").click()
    disk = page.locator("#disk")

    disk.get_by_role("button", name="Remove old models…").click()
    expect(disk).to_contain_text("Delete the old model in this list, 4.0 KB?")
    disk.get_by_role("button", name="Cancel").click()
    expect(disk).not_to_contain_text("Delete the old model")
    assert old.exists()

    disk.get_by_role("button", name="Remove old models…").click()
    disk.get_by_role("button", name="Delete old models").click()

    expect(page.locator("#settings .message")).to_contain_text("Removed 1 old model")
    expect(page.locator("#disk")).to_contain_text("Index in all")
    expect(page.locator("#disk")).not_to_contain_text("Old models")
    assert not old.exists()


def test_a_search_nothing_answers_says_so_and_shows_the_closest_matches_on_a_click(
    page: Page, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(factory, "no_answer_rule", lambda settings, embedder: MissingWord())
    search(page, "hydration xylophone")  # "hydration" is in the recipe; "xylophone" in no file

    results = page.locator("#results")
    expect(results).to_contain_text("No results found")
    hidden = results.locator(".closest .hit").filter(has_text=SOURDOUGH)
    expect(hidden).to_be_hidden()
    page.locator("#q").press("ArrowDown")  # the arrows skip what is folded away
    expect(results.locator('.hit[aria-selected="true"]')).to_have_count(0)

    results.get_by_text("Show closest matches").click()

    expect(hidden).to_be_visible()


def in_the_window(page: Page, site: Site) -> list[str]:
    """Open the page as the desktop window shows it, hiding when it loses the focus. Returns the
    requests to hide the window, a list that grows as they come."""
    hidden: list[str] = []

    def as_window(route: Route) -> None:
        answer = route.fetch()
        body = answer.text().replace("<body", '<body data-window="1" data-hide-on-blur="1"', 1)
        route.fulfill(response=answer, body=body)

    def hide(route: Route) -> None:
        hidden.append(route.request.url)
        route.fulfill(status=204)

    page.route(site.url.split("?")[0], as_window)
    page.route("**/ui/window/hide", hide)
    page.reload()
    expect(page.locator("body")).to_have_attribute("data-hide-on-blur", "1")
    return hidden


def click_another_window(page: Page) -> None:
    with_answer = (
        "async () => { window.dispatchEvent(new Event('blur')); await fetch('/healthz'); }"
    )
    page.evaluate(with_answer)  # a request to hide is sent before this one, so it has been seen


@pytest.mark.parametrize("section", ["names", "results"])
def test_the_window_stays_open_while_a_search_runs(page: Page, site: Site, section: str) -> None:
    hidden = in_the_window(page, site)
    waiting: list[Route] = []
    page.route(f"**/ui/{section}?*", waiting.append)  # a slow search: no answer yet

    other = "results" if section == "names" else "names"
    with page.expect_response(f"**/ui/{other}?*"):
        search(page, "sourdough")
    expect(page.locator(f"#{other}")).not_to_have_class(re.compile("htmx-request"))
    expect(page.locator(f"#{section}")).to_have_class(re.compile("htmx-request"))  # still running
    click_another_window(page)
    assert hidden == []

    waiting[0].continue_()
    expect(page.locator(f"#{section}")).not_to_have_class(re.compile("htmx-request"))
    click_another_window(page)
    assert len(hidden) == 1  # the search is done: it hides as before


def test_the_window_hides_after_a_search_that_failed(page: Page, site: Site) -> None:
    hidden = in_the_window(page, site)
    page.route("**/ui/results?*", lambda route: route.abort())

    with page.expect_event("requestfailed"):
        search(page, "sourdough")
    expect(page.locator("#results")).not_to_have_class(re.compile("htmx-request"))
    click_another_window(page)

    assert len(hidden) == 1


def closing(page: Page) -> list[str]:
    """The requests to close the window, a list that grows as they come."""
    closed: list[str] = []

    def close(route: Route) -> None:
        closed.append(route.request.url)
        route.fulfill(status=204)

    page.route("**/ui/window/close", close)
    return closed


def test_esc_closes_the_window_at_once_and_keeps_the_search(page: Page, site: Site) -> None:
    in_the_window(page, site)
    closed = closing(page)
    search(page, "sourdough")
    expect(page.locator(FIRST_HIT)).to_be_visible()

    page.locator("#q").press("Escape")

    assert wait_until(lambda: page.evaluate("1") == 1 and len(closed) == 1)
    expect(page.locator("#q")).to_have_value("sourdough")


def test_esc_closes_the_window_from_the_file_types_too(page: Page, site: Site) -> None:
    in_the_window(page, site)
    closed = closing(page)

    page.locator("#type").focus()
    page.keyboard.press("Escape")

    assert wait_until(lambda: page.evaluate("1") == 1 and len(closed) == 1)


def test_esc_closes_the_settings_before_the_window(page: Page, site: Site) -> None:
    in_the_window(page, site)
    closed = closing(page)
    page.locator("#gear").click()
    expect(page.locator("body")).to_have_class(re.compile("settings-open"))

    page.keyboard.press("Escape")
    expect(page.locator("body")).not_to_have_class(re.compile("settings-open"))
    page.evaluate("fetch('/healthz').then(() => 1)")  # a request to close would come before it
    assert closed == []

    page.keyboard.press("Escape")
    assert wait_until(lambda: page.evaluate("1") == 1 and len(closed) == 1)
