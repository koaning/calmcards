"""Command palette: Ctrl+K, the `/` fallback and the navbar button (issue #12)."""
import re

import pytest
from playwright.sync_api import Page, expect

from src.extensions import db
from src.models import Card, Tag
from tests.e2e.conftest import _login


@pytest.fixture
def practice_page(app, test_user_id, default_deck: list[int], authenticated_page: Page) -> Page:
    """Logged-in practice page with a tagged deck, so the tag input renders."""
    with app.app_context():
        tag = Tag(name="python", user_id=test_user_id)
        db.session.add(tag)
        db.session.flush()
        Card.query.filter_by(id=default_deck[0]).one().tags = [tag]
        db.session.commit()
    authenticated_page.goto("/practice")
    return authenticated_page


def _palette_input(page: Page):
    return page.get_by_placeholder("Type a command...")


def test_ctrl_k_opens_palette(practice_page: Page):
    page = practice_page
    palette = _palette_input(page)
    expect(palette).to_be_hidden()
    page.keyboard.press("Control+k")
    expect(palette).to_be_visible()
    expect(palette).to_be_focused()
    page.keyboard.press("Escape")
    expect(palette).to_be_hidden()
    # Still on the practice page: Escape only closed the palette.
    expect(page).to_have_url(re.compile(r"/practice/?$"))


def test_ctrl_k_default_is_prevented(practice_page: Page):
    """preventDefault() keeps the browser's own Ctrl+K binding out of it."""
    page = practice_page
    prevented = page.evaluate(
        """() => {
            const ev = new KeyboardEvent('keydown', {
                key: 'k', code: 'KeyK', ctrlKey: true, bubbles: true, cancelable: true,
            });
            document.body.dispatchEvent(ev);
            return ev.defaultPrevented;
        }"""
    )
    assert prevented is True
    expect(_palette_input(page)).to_be_visible()


def test_slash_opens_palette(practice_page: Page):
    page = practice_page
    page.locator("body").click(position={"x": 5, "y": 300})
    page.keyboard.press("/")
    palette = _palette_input(page)
    expect(palette).to_be_visible()
    expect(palette).to_be_focused()
    # The `/` itself must not end up in the query.
    expect(palette).to_have_value("")


def test_slash_ignored_while_typing(practice_page: Page):
    page = practice_page
    tag_input = page.get_by_label("Add tag")
    tag_input.click()
    page.keyboard.type("a/b")
    expect(tag_input).to_have_value("a/b")
    expect(_palette_input(page)).to_be_hidden()


def test_slash_keeps_cards_view_search(practice_page: Page):
    """Pages with their own `/` shortcut keep it; the palette doesn't steal it."""
    page = practice_page
    page.goto("/cards?view=table")
    page.locator("body").click(position={"x": 5, "y": 300})
    page.keyboard.press("/")
    expect(_palette_input(page)).to_be_hidden()
    page.keyboard.press("Control+k")
    expect(_palette_input(page)).to_be_visible()


def test_navbar_button_opens_palette_and_shows_hint(practice_page: Page):
    page = practice_page
    hint = page.get_by_test_id("command-palette-hint")
    expect(hint).to_have_text(re.compile(r"^(⌘K|Ctrl K)$"))
    page.get_by_test_id("command-palette-button").click()
    expect(_palette_input(page)).to_be_visible()


def test_ctrl_k_from_inside_an_input(practice_page: Page):
    page = practice_page
    page.get_by_label("Add tag").click()
    page.keyboard.press("Control+k")
    expect(_palette_input(page)).to_be_visible()


MAC_CHROME_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36"
)


@pytest.mark.parametrize(
    ("ua_platform", "platform", "expected"),
    [
        # Chrome on Mac reports "macOS" (lowercase m) via userAgentData.
        ("macOS", "MacIntel", "⌘K"),
        ("Linux", "Linux x86_64", "Ctrl K"),
    ],
)
def test_navbar_hint_matches_platform(
    browser, base_url, default_deck, ua_platform, platform, expected
):
    context = browser.new_context(base_url=base_url)
    page = context.new_page()
    # Emulate before logging in: the session is tied to the user agent.
    context.new_cdp_session(page).send(
        "Emulation.setUserAgentOverride",
        {
            "userAgent": MAC_CHROME_UA,
            "platform": platform,
            "userAgentMetadata": {
                "platform": ua_platform,
                "platformVersion": "",
                "architecture": "",
                "model": "",
                "mobile": False,
            },
        },
    )
    _login(page)
    page.goto("/cards?view=table")
    expect(page.get_by_test_id("command-palette-hint")).to_have_text(expected)
    context.close()
