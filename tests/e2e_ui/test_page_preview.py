"""The preview of a PDF shows its real page, in a real browser."""

from playwright.sync_api import Page, Route, expect

PDF = "home-insurance-policy.pdf"


def choose(page: Page, name: str) -> None:
    page.locator("#q").fill("insurance policy subsidence")
    page.locator("#hits .hit").filter(has_text=name).first.click()
    expect(page.locator("#preview .preview-file .name")).to_contain_text(name)


def test_a_pdf_shows_its_page_with_the_text_under_it(page: Page) -> None:
    choose(page, PDF)

    picture = page.locator("#preview .page-picture")
    expect(picture).to_be_visible()
    assert picture.evaluate("img => img.naturalWidth") > 1000
    expect(page.locator("#preview .sheet mark").first).to_have_text("Insurance")
    area = page.locator("#preview .sheet-area")
    assert area.evaluate("e => e.scrollTop") == 0
    assert area.evaluate("e => e.scrollWidth <= e.clientWidth")


def test_a_page_that_cant_be_drawn_leaves_the_text(page: Page) -> None:
    def fail(route: Route) -> None:
        route.fulfill(status=404)

    page.route("**/ui/page/**", fail)
    with page.expect_response("**/ui/page/**"):
        choose(page, PDF)

    expect(page.locator("#preview .sheet")).to_be_visible()
    expect(page.locator("#preview .page-picture")).to_be_hidden()


def test_a_word_document_has_only_its_text(page: Page) -> None:
    choose(page, "travel-insurance-certificate.docx")

    expect(page.locator("#preview .sheet")).to_be_visible()
    expect(page.locator("#preview .page-picture")).to_have_count(0)
