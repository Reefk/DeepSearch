"""The search page in Hebrew, in a real browser: Hebrew text reads right to left with the searched
words marked, file names keep their extension last, and a mixed passage takes the direction of
most of its letters (ROADMAP Phase 5, "UI: RTL checks")."""

import re

from playwright.sync_api import Locator, Page, expect

FIRST_PASSAGE = "#results .hit >> nth=0"
LEASE = "חוזה-שכירות.pdf"
RESERVE_DUTY = "אישור-מילואים.docx"
MARKED_IDF = re.compile('^[ובהלמשכ]{0,3}צה"ל$')
"""The searched word as marked: whole, with any prefix the text gives it (בצה"ל)."""


def search(page: Page, query: str) -> None:
    page.locator("#q").fill(query)


def direction(element: Locator) -> str:
    """The direction the browser lays the element out in (after ``dir`` and CSS)."""
    return str(element.evaluate("e => getComputedStyle(e).direction"))


def test_a_hebrew_snippet_reads_right_to_left_with_the_word_marked(page: Page) -> None:
    search(page, 'צה"ל')

    first = page.locator(FIRST_PASSAGE)
    expect(first.locator(".name")).to_have_text(RESERVE_DUTY)
    snippet = first.locator(".snippet")
    expect(snippet.locator("mark").first).to_have_text(MARKED_IDF)
    assert direction(snippet) == "rtl"


def test_the_passage_reads_right_to_left_with_the_word_marked(page: Page) -> None:
    search(page, 'צה"ל')
    page.locator(FIRST_PASSAGE).click()

    passage = page.locator("#preview .passage")
    expect(passage.locator("mark").first).to_have_text(MARKED_IDF)
    assert direction(passage) == "rtl"


def test_a_hebrew_file_name_keeps_its_extension_last(page: Page) -> None:
    search(page, "שכירות")

    name = page.locator("#names .name", has_text=LEASE).first
    expect(name).to_be_visible()
    assert direction(name) == "ltr"  # like File Explorer: ".pdf" on the right
    assert direction(name.locator("bdi")) == "rtl"  # the Hebrew part still reads right to left
    expect(name.locator("bdi")).to_have_text("חוזה-שכירות")


def test_an_english_search_finds_a_hebrew_passage_that_mentions_it(page: Page) -> None:
    """The mixed meeting summary is mostly Hebrew: right to left, whatever word it starts with."""
    search(page, "Salesforce")

    first = page.locator(FIRST_PASSAGE)
    expect(first.locator(".snippet mark").first).to_have_text("Salesforce")
    assert direction(first.locator(".snippet")) == "rtl"


def test_a_search_typed_in_hebrew_is_shown_right_to_left(page: Page) -> None:
    search(page, "דמי שכירות")

    assert direction(page.locator("#q")) == "rtl"
