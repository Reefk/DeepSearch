"""A search with a type or a date in it (Phase 11): the page shows the filters it read, each can
be removed and put back, and good matches they leave out are shown apart."""

import re

from playwright.sync_api import Page, expect

NEW, OLD = "greenhouse new.md", "greenhouse old.md"
DATE_CHIP = '[data-remove-filter="date"]'
TYPE_CHIP = '[data-remove-filter="type"]'


def search(page: Page, query: str) -> None:
    page.locator("#q").fill(query)


def inside(page: Page) -> list[str]:
    """The names listed for the filters: everything above "Outside this filter"."""
    names = page.locator("#names .hit .name, #results h2:not(.outside) + ol .hit .name")
    return names.all_inner_texts()


def test_a_date_in_the_search_keeps_only_files_in_range_and_says_so(page: Page) -> None:
    search(page, "greenhouse orchids from yesterday")

    expect(page.locator(DATE_CHIP)).to_have_text(re.compile(r"^Date: \d{1,2} \w+ \d{4}✕$"))
    expect(page.locator("#hits")).to_contain_text(NEW)
    assert inside(page) == [NEW]
    outside = page.locator("#results h2.outside + ol")
    expect(outside).to_contain_text(OLD)


def test_a_filter_can_be_removed_and_put_back(page: Page) -> None:
    search(page, "orchids from yesterday")
    expect(page.locator(DATE_CHIP)).to_be_visible()

    page.locator(DATE_CHIP).click()

    expect(page.locator(DATE_CHIP)).to_have_count(0)
    expect(page.locator("#results h2.outside")).to_have_count(0)
    assert {NEW, OLD} <= set(inside(page))
    expect(page.locator("#q")).to_be_focused()

    page.locator('[data-restore-filter="date"]').click()

    expect(page.locator(DATE_CHIP)).to_be_visible()
    expect(page.locator("#results h2.outside")).to_be_visible()


def test_a_new_search_has_its_filters_again(page: Page) -> None:
    search(page, "orchids from yesterday")
    page.locator(DATE_CHIP).click()
    expect(page.locator("[data-restore-filter]")).to_be_visible()

    page.locator("#q").press("Escape")
    expect(page.locator("#filters")).to_be_empty()
    search(page, "greenhouse from yesterday")

    expect(page.locator(DATE_CHIP)).to_be_visible()


def test_a_type_shows_first_and_related_types_after_it(page: Page) -> None:
    search(page, "pdf about warranty")

    expect(page.locator(TYPE_CHIP)).to_have_text("Type: PDF✕")
    badges = page.locator("#results h2:not(.outside) + ol .hit .badge").all_inner_texts()
    pdfs = [badge == "PDF" for badge in badges]
    assert pdfs == sorted(pdfs, reverse=True)  # no PDF after another type
    assert set(badges) <= {"PDF", "DOCX", "DOC", "ODT", "RTF", "TXT", "MD"}


def test_a_hebrew_search_shows_its_filters_too(page: Page) -> None:
    search(page, "קבצי PDF מאתמול")

    expect(page.locator(TYPE_CHIP)).to_have_text("Type: PDF✕")
    expect(page.locator(DATE_CHIP)).to_be_visible()


def test_a_search_without_filters_shows_no_chips(page: Page) -> None:
    search(page, "greenhouse")

    expect(page.locator("#hits")).to_contain_text(NEW)
    expect(page.locator("#filters")).to_be_empty()
