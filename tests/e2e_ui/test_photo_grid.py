"""Photos on the search page (Phase 10): a grid of thumbnails, in a search of all types (v0.11.1)
and in the Images filter, worked with the arrow keys, and the picture in the preview. The test
site's photos are one colour each (red, green, blue) and the fake image model finds them by it
(``conftest.py``)."""

import pytest
from playwright.sync_api import Browser, Page, expect
from ui_site import Site


def search(page: Page, query: str) -> None:
    page.locator("#q").fill(query)


def test_an_image_search_shows_the_right_photo_with_its_thumbnail(page: Page) -> None:
    # "car" is also a word in a travel note: the note and the photo both rank first in their own
    # list, so their order in the merged list isn't what this test checks.
    search(page, "a red car")

    red = page.locator("#results .hit").filter(has_text="IMG_0001.jpg")
    expect(red).to_have_count(1)
    expect(page.locator("#results .hit").filter(has_text="IMG_0002.jpg")).to_have_count(0)
    expect(page.locator("#results .hit").filter(has_text="IMG_0003.jpg")).to_have_count(0)
    expect(red.locator(".why-photo")).to_have_text("picture")
    thumb = red.locator("img.thumb")
    expect(thumb).to_be_visible()
    page.wait_for_function("document.querySelector('#results img.thumb').naturalWidth > 0")
    assert thumb.evaluate("img => img.naturalWidth") == 256  # the stored 256 px thumbnail
    red.click()
    expect(page.locator("#preview img.preview-image")).to_be_visible()
    page.wait_for_function("document.querySelector('#preview img.preview-image').naturalWidth > 0")


def test_a_hebrew_search_shows_what_the_photos_were_searched_for(page: Page) -> None:
    search(page, "מכונית אדומה")

    red = page.locator("#results .hit").filter(has_text="IMG_0001.jpg")
    expect(red).to_have_count(1)
    expect(page.locator("#results .searched-as q")).to_have_text("car red")  # quoted by <q>
    picture = red.locator(".why-photo")
    expect(picture).to_have_attribute("title", "Found by what the photo shows")
    expect(red.locator(".why-meaning")).to_have_count(0)  # its tiny text isn't the reason


def test_an_english_search_has_no_searched_as_line(page: Page) -> None:
    search(page, "a red car")

    expect(page.locator("#results .hit").filter(has_text="IMG_0001.jpg")).to_have_count(1)
    expect(page.locator("#results .searched-as")).to_have_count(0)


def test_the_images_filter_shows_a_grid_the_arrows_move_through(page: Page) -> None:
    page.locator("#type").select_option("images")
    search(page, "white")  # the fake model: every photo is a little white

    grid = page.locator("#results .list.grid")
    expect(grid.locator(".hit")).to_have_count(3)
    expect(grid.locator("img.thumb")).to_have_count(3)
    selected = grid.locator('.hit[aria-selected="true"]')
    expect(selected).to_have_count(1)
    first = selected.get_attribute("data-file") or ""
    tops = grid.locator(".hit").evaluate_all("hits => hits.map(hit => hit.offsetTop)")
    assert len(set(tops)) == 1  # side by side: one row

    page.locator("#q").press("ArrowRight")
    expect(selected).not_to_have_attribute("data-file", first)
    page.locator("#q").press("ArrowLeft")
    expect(selected).to_have_attribute("data-file", first)
    expect(page.locator("#names")).to_be_empty()  # name matches join the grid


def test_a_search_of_all_types_shows_photos_and_documents_in_grids(page: Page) -> None:
    """v0.11.1 (owner): photos as a grid of pictures also without the Images filter. 2026-12-25
    (owner): documents as a grid of large cards, each with the text that matched."""
    search(page, "a red car")

    grid = page.locator("#results .list.grid")
    expect(grid.locator(".hit")).to_have_count(1)
    expect(grid.locator(".hit")).to_contain_text("IMG_0001.jpg")
    documents = page.locator("#results .list.files")
    expect(documents.locator(".hit").first).to_be_visible()
    expect(documents.locator("img.thumb")).to_have_count(0)
    expect(documents.locator(".snippet").first).to_be_visible()
    expect(documents.locator(".snippet mark").first).to_be_visible()
    tops = documents.locator(".hit").evaluate_all("hits => hits.map(hit => hit.offsetTop)")
    assert len(tops) > 1
    assert tops[0] == tops[1]  # side by side
    assert documents.locator(".hit").first.evaluate("hit => hit.offsetWidth") >= 230


@pytest.mark.parametrize("query", ["boarding passenger", "שער העלייה"])
def test_a_photo_found_by_the_text_in_it_shows_that_text(page: Page, query: str) -> None:
    """Phase 12: the card has the matching words marked and says where they were found."""
    search(page, query)

    card = page.locator("#results .list.grid:not(.files) .hit.with-text")
    expect(card).to_have_count(1)
    expect(card).to_contain_text("IMG_0003.jpg")
    expect(card.locator("img.thumb")).to_be_visible()
    expect(card.locator(".place")).to_have_text("text in photo")
    expect(card.locator(".place")).to_be_visible()
    expect(card.locator(".snippet mark").first).to_have_text(query.split()[0], ignore_case=True)
    expect(card.locator(".snippet mark").first).to_be_visible()
    card.click()
    expect(page.locator("#preview .passage mark").first).to_be_visible()


def shares(page: Page) -> tuple[float, float]:
    """The part of the window's width the results take, and the preview."""
    width = page.evaluate("window.innerWidth")
    boxes = [page.locator(pane).bounding_box() for pane in ("#hits", "#preview")]
    results, preview = (box["width"] / width if box else 0.0 for box in boxes)
    return results, preview


def test_files_and_photos_get_a_large_grid(page: Page) -> None:
    """2026-12-25 (owner): the preview beside the files takes 21% of the window (it was 62%).
    In the Images tab the photos fill the window, until the button brings the preview back."""
    search(page, "vector search")
    expect(page.locator("#results .hit").first).to_be_visible()
    for tab in ("Documents", "All"):
        page.get_by_role("button", name=tab, exact=True).click()
        expect(page.locator("#preview .open")).to_be_visible()
        results, preview = shares(page)
        assert results > 0.7
        assert 0.18 < preview < 0.24
        for button in (".open", ".folder-button"):
            assert page.locator(f"#preview {button}").evaluate(
                "b => b.scrollWidth <= b.clientWidth"
            )
        assert page.locator("#preview").evaluate("p => p.scrollWidth <= p.clientWidth")

    page.locator("#type").select_option("images")
    search(page, "white")
    expect(page.locator("#results .list.grid .hit")).to_have_count(3)
    results, preview = shares(page)
    assert results > 0.95
    assert preview == 0

    page.locator("#side").click()
    results, preview = shares(page)
    assert results > 0.55
    assert 0.25 < preview < 0.4
    expect(page.locator("#preview img.preview-image")).to_be_visible()
    for button in (".open", ".folder-button"):
        assert page.locator(f"#preview {button}").evaluate("b => b.scrollWidth <= b.clientWidth")
    assert page.locator("#preview").evaluate("p => p.scrollWidth <= p.clientWidth")


def test_the_images_tab_shows_square_photos_without_words(page: Page) -> None:
    """2026-12-24 (owner): only the pictures; the name is on the one selected or pointed at."""
    asked: list[str] = []
    page.on("request", lambda request: asked.append(request.url))
    page.get_by_role("button", name="Images", exact=True).click()
    search(page, "white")
    photos = page.locator("#results .list.grid .hit")
    expect(photos).to_have_count(3)
    expect(photos.first).to_have_attribute("aria-selected", "true")

    box = photos.nth(1).bounding_box()
    assert box is not None
    assert abs(box["width"] - box["height"]) < 1
    assert 90 <= box["width"] < 140
    shown = "body => getComputedStyle(body).opacity"
    assert photos.nth(0).locator(".hit-body").evaluate(shown) == "1"
    assert photos.nth(1).locator(".hit-body").evaluate(shown) == "0"
    photos.nth(1).hover()
    assert photos.nth(1).locator(".hit-body").evaluate(shown) == "1"
    expect(photos.nth(1).locator(".how")).to_have_attribute(
        "title", "Found by what the photo shows"
    )
    page.wait_for_timeout(200)  # past the preview's delay
    assert not [url for url in asked if "/ui/preview/" in url]  # hidden, so not loaded


def test_the_preview_button_keeps_its_state_and_is_only_for_photos(page: Page) -> None:
    side = page.locator("#side")
    expect(side).to_be_hidden()
    search(page, "white")
    page.get_by_role("button", name="Images", exact=True).click()
    side.click()
    expect(side).to_have_attribute("aria-pressed", "true")
    expect(page.locator("#preview img.preview-image")).to_be_visible()
    expect(page.locator("#q")).to_be_focused()

    page.get_by_role("button", name="All", exact=True).click()
    expect(side).to_be_hidden()
    expect(page.locator("#preview")).to_be_visible()
    page.get_by_role("button", name="Images", exact=True).click()
    expect(page.locator("#preview")).to_be_visible()

    side.click()
    expect(page.locator("#preview")).to_be_hidden()


def test_a_search_that_starts_with_photo_shows_only_the_photo_grid(page: Page) -> None:
    """2026-12-23 (owner): "photo ..." means photos, without the type menu."""
    search(page, "photo white")

    # Documents that match are apart, under "Outside this filter".
    expect(page.locator("#results .grid:not(.files) .hit")).to_have_count(3)
    expect(page.locator("[data-all-photos]")).to_have_count(0)  # these are all of them


def test_show_all_photos_switches_to_the_images_filter(page: Page) -> None:
    search(page, "white")
    page.locator("[data-all-photos]").click()

    expect(page.locator("#type")).to_have_value("images")
    expect(page.locator("#results .list.grid .hit")).to_have_count(3)
    expect(page.locator("[data-all-photos]")).to_have_count(0)


def test_the_arrows_go_from_the_photos_to_the_documents_and_back(page: Page) -> None:
    search(page, "a red car")
    expect(page.locator("#results .grid:not(.files) .hit")).to_have_count(1)
    selected = page.locator('#hits .hit[aria-selected="true"]')
    expect(selected).to_have_count(1)
    ids = page.locator("#hits .hit").evaluate_all("hits => hits.map(hit => hit.dataset.file)")
    assert len(ids) > 2
    for _ in ids:
        page.locator("#q").press("ArrowLeft")
    expect(selected).to_have_attribute("data-file", ids[0])

    for file_id in ids[1:]:  # across the grids, from the photo to every file
        page.locator("#q").press("ArrowRight")
        expect(selected).to_have_attribute("data-file", file_id)
    for file_id in reversed(ids[:-1]):
        page.locator("#q").press("ArrowLeft")
        expect(selected).to_have_attribute("data-file", file_id)


def test_left_and_right_move_between_documents_and_with_ctrl_edit_the_search(page: Page) -> None:
    """2026-12-25 (owner): documents are a grid too, so the keys work as they do on photos."""
    search(page, "vector search")
    selected = page.locator('#hits .files .hit[aria-selected="true"]')
    expect(selected).to_have_count(1)
    first = selected.get_attribute("data-file") or ""

    page.locator("#q").press("ArrowRight")
    expect(selected).not_to_have_attribute("data-file", first)
    page.locator("#q").press("ArrowLeft")
    expect(selected).to_have_attribute("data-file", first)
    assert page.locator("#q").evaluate("q => q.selectionStart") == len("vector search")

    page.locator("#q").press("Control+ArrowLeft")
    assert page.locator("#q").evaluate("q => q.selectionStart") == len("vector ")


def test_the_tabs_switch_between_all_documents_and_images(page: Page) -> None:
    everything, documents, images = (
        page.get_by_role("button", name=name, exact=True) for name in ("All", "Documents", "Images")
    )
    expect(everything).to_have_attribute("aria-pressed", "true")
    search(page, "a red car")
    expect(page.locator("#results .grid .hit")).to_have_count(1)  # the photo, then the files
    expect(page.locator("#results .files .hit").first).to_be_visible()

    documents.click()

    expect(page.locator("#type")).to_have_value("files")
    expect(documents).to_have_attribute("aria-pressed", "true")
    expect(everything).to_have_attribute("aria-pressed", "false")
    expect(page.locator("#results .grid")).to_have_count(0)  # no photos
    expect(page.locator("#results .files .hit").first).to_be_visible()
    search(page, "white")

    images.click()

    expect(page.locator("#type")).to_have_value("images")
    expect(images).to_have_attribute("aria-pressed", "true")
    expect(documents).to_have_attribute("aria-pressed", "false")
    expect(page.locator("#results .list.grid .hit")).to_have_count(3)
    expect(page.locator("#q")).to_be_focused()

    everything.click()

    expect(page.locator("#type")).to_have_value("")
    page.locator("#type").select_option("pdf")  # the menu moves the tab too
    expect(documents).to_have_attribute("aria-pressed", "true")
    page.locator("#type").select_option("images")
    expect(images).to_have_attribute("aria-pressed", "true")


def test_a_photo_without_text_shows_only_its_picture(page: Page) -> None:
    page.locator("#type").select_option("images")
    search(page, "white")
    page.locator("#side").click()
    page.locator("#results .hit").filter(has_text="IMG_0001.jpg").click()

    expect(page.locator("#preview .name")).to_have_text("IMG_0001.jpg")
    expect(page.locator("#preview img.preview-image")).to_be_visible()
    expect(page.locator("#preview .sheet")).to_have_count(0)


@pytest.mark.parametrize("width", [760, 1000, 1280, 1600])
def test_up_and_down_go_one_row_at_a_time_through_every_grid(page: Page, width: int) -> None:
    """However many cards fit in a row, also from one grid to the next (names, photos, files)."""
    page.set_viewport_size({"width": width, "height": 700})
    search(page, "a red car")
    expect(page.locator("#results .grid:not(.files) .hit")).to_have_count(1)
    expect(page.locator('#hits .hit[aria-selected="true"]')).to_have_count(1)
    top = (
        "hit => Math.round(hit.getBoundingClientRect().top"
        " + document.querySelector('#hits').scrollTop)"
    )
    rows = sorted(set(page.locator("#hits .hit").evaluate_all(f"hits => hits.map({top})")))
    assert len(rows) > 2

    def selected_row() -> int:
        return rows.index(page.locator('#hits .hit[aria-selected="true"]').evaluate(top))

    for _ in rows:
        page.locator("#q").press("ArrowUp")
    passed = [selected_row()]
    for _ in rows[1:]:
        page.locator("#q").press("ArrowDown")
        passed.append(selected_row())
    page.locator("#q").press("ArrowUp")

    assert passed == list(range(len(rows)))
    assert selected_row() == len(rows) - 2


def test_a_thumbnail_needs_the_token_and_a_photo(page: Page, browser: Browser, site: Site) -> None:
    base = site.url.split("/?")[0]

    assert page.request.get(f"{base}/ui/thumb/999999").status == 404
    stranger = browser.new_context()
    try:
        assert stranger.request.get(f"{base}/ui/thumb/1").status == 401
    finally:
        stranger.close()
