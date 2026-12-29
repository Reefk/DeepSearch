"""The Folder, Date and Sort menus on the search page, in a real browser."""

from playwright.sync_api import Page, expect
from ui_site import Site

NEW, OLD = "greenhouse new.md", "greenhouse old.md"


def search(page: Page, query: str) -> None:
    page.locator("#q").fill(query)


def names(page: Page) -> list[str]:
    return page.locator("#hits .hit .name").all_inner_texts()


def test_sorting_reorders_the_list_and_says_so(page: Page) -> None:
    search(page, "greenhouse orchids")
    expect(page.locator("#hits")).to_contain_text(NEW)

    page.get_by_label("Sort by").select_option(label="Newest")
    expect(page.locator("#results h2").first).to_have_text("Newest first")
    assert names(page) == [NEW, OLD]
    expect(page.locator("#results .hit .fact").last).to_have_text("5 May 2020")

    page.get_by_label("Sort by").select_option(label="Name")
    expect(page.locator("#results h2").first).to_have_text("By name")
    assert names(page) == [NEW, OLD]
    expect(page.locator("#names")).to_be_empty()


def test_the_date_menu_keeps_recent_files(page: Page) -> None:
    search(page, "greenhouse orchids")
    expect(page.locator("#hits")).to_contain_text(OLD)

    page.locator("#date").select_option(label="Last 7 days")

    expect(page.locator("#hits")).not_to_contain_text(OLD)
    expect(page.locator("#hits")).to_contain_text(NEW)
    page.locator("#date").select_option(label="Any date")
    expect(page.locator("#hits")).to_contain_text(OLD)


def test_the_folder_menu_keeps_that_folder_only(page: Page, site: Site) -> None:
    search(page, "warranty")
    expect(page.locator("#results .hit").first).to_be_visible()

    page.locator("#folder").select_option(str(site.corpus / "home"))

    expect(page.locator("#results")).not_to_have_class("results htmx-request")
    expect(page.locator("#hits .hit").first).to_be_visible()
    folders = page.locator("#hits .hit .folder").evaluate_all("all => all.map(f => f.title)")
    assert folders
    assert all(folder.startswith(str(site.corpus / "home")) for folder in folders)


def test_the_chosen_folder_stays_after_the_settings_close(page: Page, site: Site) -> None:
    chosen = str(site.corpus / "home")
    page.locator("#folder").select_option(chosen)
    page.locator("#gear").click()
    expect(page.locator("#settings")).to_contain_text("Folders to search")

    with page.expect_response("**/ui/folders*"):
        page.keyboard.press("Escape")

    expect(page.locator("#folder option:checked")).to_have_text("home")
    expect(page.locator("#folder")).to_have_value(chosen)


def test_the_menus_fit_the_window(page: Page) -> None:
    for width, height in ((1100, 700), (880, 560), (760, 560)):
        page.set_viewport_size({"width": width, "height": height})
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        expect(page.get_by_label("Sort by")).to_be_in_viewport(ratio=1)


def test_the_look_changes_at_once_and_stays_after_a_reload(page: Page) -> None:
    def background() -> str:
        return page.evaluate("getComputedStyle(document.documentElement).backgroundColor")

    def choose(name: str) -> None:
        with page.expect_response("**/ui/settings/appearance/*"):
            page.locator("#general").get_by_role("radio", name=name, exact=True).check()

    page.click("#gear")
    page.get_by_role("button", name="General").click()
    assert background() == "rgb(255, 255, 255)"
    try:
        choose("Dark")
        expect(page.locator("html")).to_have_attribute("data-theme", "dark")
        assert background() == "rgb(28, 29, 32)"
        expect(page.get_by_role("radio", name="Dark")).to_be_focused()  # arrow keys go on
        choose("Purple")
        choose("Larger")
        expect(page.locator("html")).to_have_attribute("data-text-size", "larger")
        for width, height in ((1100, 700), (760, 560)):
            page.set_viewport_size({"width": width, "height": height})
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            expect(page.locator("#gear")).to_be_in_viewport(ratio=1)

        page.reload()

        assert background() == "rgb(28, 29, 32)"
        expect(page.locator("html")).to_have_attribute("data-accent", "purple")
        page.click("#gear")
        page.get_by_role("button", name="General").click()
    finally:  # the server is shared with other tests
        choose("Same as Windows")
        choose("Normal")
        choose("Blue")


def test_settings_show_who_made_the_models_and_libraries(page: Page) -> None:
    page.click("#gear")
    page.get_by_role("button", name="About").click()
    about = page.locator("#about")
    expect(about.get_by_text("Helsinki-NLP (OPUS-MT")).to_be_visible()
    expect(about.get_by_text("fastapi")).to_be_hidden()

    about.locator("summary").click()

    expect(about.get_by_text("fastapi")).to_be_visible()
