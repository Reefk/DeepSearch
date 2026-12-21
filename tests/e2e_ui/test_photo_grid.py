"""Photos on the search page (Phase 10): a thumbnail in the results and the preview, and the
Images filter's grid, worked with the arrow keys. The test site's photos are one colour each
(red, green, blue) and the fake image model finds them by it (``conftest.py``)."""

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


def test_other_types_stay_a_list(page: Page) -> None:
    search(page, "a red car")

    expect(page.locator("#results .hit").filter(has_text="IMG_0001.jpg")).to_have_count(1)
    expect(page.locator("#results .list.grid")).to_have_count(0)


def test_a_thumbnail_needs_the_token_and_a_photo(page: Page, browser: Browser, site: Site) -> None:
    base = site.url.split("/?")[0]

    assert page.request.get(f"{base}/ui/thumb/999999").status == 404
    stranger = browser.new_context()
    try:
        assert stranger.request.get(f"{base}/ui/thumb/1").status == 401
    finally:
        stranger.close()
