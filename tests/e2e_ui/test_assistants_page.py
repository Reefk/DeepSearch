"""Settings, AI assistants (ADR-031), in a real browser: turn it on, share a folder, copy the
command, turn it off again."""

from playwright.sync_api import Page, expect
from ui_site import Site


def test_the_user_shares_a_folder_and_copies_the_command(page: Page, site: Site) -> None:
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    page.get_by_role("button", name="Settings").click()
    page.get_by_role("button", name="AI assistants").click()
    part = page.locator("#assistants")
    switch = part.get_by_role("checkbox")
    expect(switch).not_to_be_checked()
    expect(part).to_contain_text("sent to the assistant")
    expect(part.locator("pre")).to_have_count(0)

    switch.check()
    try:
        expect(switch).to_be_focused()  # the panel was swapped: same page, same place
        expect(part).to_contain_text("None yet, so they can't see anything.")
        folder = next(path for path in sorted(site.corpus.iterdir()) if path.is_dir())
        part.get_by_role("textbox").fill(str(folder))
        part.get_by_role("button", name="Share").click()
        expect(part.locator(".folder-list li")).to_have_count(1)
        expect(part.locator(".folder-list")).to_contain_text(folder.name)

        expect(part).to_contain_text("MCP server")
        assert part.locator("h4").all_text_contents() == ["Claude Desktop", "Claude Code"]
        part.get_by_role("button", name="Copy the command for Claude Code").click()
        expect(part.get_by_text("Copied")).to_be_visible()
        copied = page.evaluate("navigator.clipboard.readText()")
        assert copied == part.locator("#connect-code pre").text_content()
        assert copied.startswith("claude mcp add --scope user unbury")

        part.get_by_role("button", name="Remove").click()
        expect(part.locator(".folder-list li")).to_have_count(0)
    finally:
        part.get_by_role("checkbox").uncheck()  # the server is shared with other tests
    expect(part.locator("pre")).to_have_count(0)
