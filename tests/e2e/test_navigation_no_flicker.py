"""Regression tests ensuring top-navbar navigation has no pre-Alpine or post-load flicker."""
import re
from datetime import UTC, datetime, timedelta

import pytest
from flask import Flask
from playwright.sync_api import Browser, Page, expect

from src.extensions import db
from src.models import Card, Tag
from tests.e2e.conftest import _login


def _seed_cards_with_tags(app: Flask, user_id: int, count: int = 25) -> None:
    now = datetime.now(UTC)
    with app.app_context():
        t_py = Tag(name="python", user_id=user_id)
        t_git = Tag(name="git", user_id=user_id)
        db.session.add_all([t_py, t_git])
        db.session.flush()
        for i in range(count):
            card = Card(
                front=f"Nav card {i} front",
                back=f"Nav card {i} back",
                user_id=user_id,
                next_due=now - timedelta(hours=1) if i < 15 else None,
            )
            card.tags = [t_py] if i % 2 == 0 else [t_git]
            db.session.add(card)
        db.session.commit()


def _new_pre_alpine_page(browser: Browser, base_url: str, source_page: Page) -> tuple:
    """Create a fresh authenticated context with alpine.min.js aborted."""
    ctx = browser.new_context(
        base_url=base_url,
        viewport={"width": 1280, "height": 720},
        storage_state=source_page.context.storage_state(),
    )
    page = ctx.new_page()
    page.route("**/alpine.min.js", lambda route: route.abort())
    return ctx, page


@pytest.mark.parametrize("dark", [False, True], ids=["light", "dark"])
def test_pre_alpine_theme_and_navbar_chrome(
    browser: Browser,
    base_url: str,
    authenticated_page: Page,
    app: Flask,
    test_user_id: int,
    clean_user_data,
    dark: bool,
):
    _seed_cards_with_tags(app, test_user_id, count=5)
    ctx, page = _new_pre_alpine_page(browser, base_url, authenticated_page)
    try:
        page.goto("/practice")
        page.evaluate("dark => localStorage.setItem('darkMode', String(dark))", dark)
        page.goto("/practice", wait_until="load")

        state = page.evaluate("""() => {
            const html = document.documentElement;
            const bodyBg = getComputedStyle(document.body).backgroundColor;
            const nav = document.querySelector('nav');
            const visibleLogos = [...nav.querySelectorAll('a[href="/"] img')]
                .filter(el => getComputedStyle(el).display !== 'none');
            const themeBtn = nav.querySelector('button[aria-label="Toggle dark mode"]');
            const visibleThemeSvgs = [...themeBtn.querySelectorAll('svg')]
                .filter(el => getComputedStyle(el).display !== 'none');
            const menuDropdown = nav.querySelector('button[aria-label="Open menu"] + div');
            const menuDisplay = getComputedStyle(menuDropdown).display;
            return {
                hasDarkClass: html.classList.contains('dark'),
                hasLightClass: html.classList.contains('light'),
                bodyBg,
                visibleLogos: visibleLogos.length,
                visibleThemeSvgs: visibleThemeSvgs.length,
                menuDisplay,
            };
        }""")

        assert state["hasDarkClass"] is dark
        assert state["hasLightClass"] is (not dark)
        if dark:
            assert state["bodyBg"] != "rgb(255, 255, 255)"
        else:
            assert state["bodyBg"] == "rgb(255, 255, 255)"
        assert state["visibleLogos"] == 1
        assert state["visibleThemeSvgs"] == 1
        assert state["menuDisplay"] == "none"
    finally:
        ctx.close()


def test_pre_alpine_macos_shortcut_hint_matches_immediately(
    browser: Browser,
    base_url: str,
    default_deck: list[int],
):
    ctx = browser.new_context(base_url=base_url, viewport={"width": 1280, "height": 720})
    page = ctx.new_page()
    ctx.new_cdp_session(page).send(
        "Emulation.setUserAgentOverride",
        {
            "userAgent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36"
            ),
            "platform": "MacIntel",
            "userAgentMetadata": {
                "platform": "macOS",
                "platformVersion": "",
                "architecture": "",
                "model": "",
                "mobile": False,
            },
        },
    )
    _login(page)
    page.route("**/alpine.min.js", lambda route: route.abort())
    page.goto("/practice", wait_until="load")

    expect(page.get_by_test_id("command-palette-hint")).to_have_text("⌘K")
    expect(page.get_by_test_id("command-palette-button")).to_have_attribute(
        "title", "Command palette (⌘K or /)"
    )
    ctx.close()


def test_pre_alpine_overlays_hidden_on_cards_table_and_profile(
    browser: Browser,
    base_url: str,
    authenticated_page: Page,
    app: Flask,
    test_user_id: int,
    clean_user_data,
):
    _seed_cards_with_tags(app, test_user_id, count=5)
    ctx, page = _new_pre_alpine_page(browser, base_url, authenticated_page)
    try:
        # Cards deck view
        page.goto("/cards/", wait_until="load")
        expect(page.get_by_test_id("card-create-modal")).to_be_hidden()
        expect(page.get_by_test_id("card-edit-modal")).to_be_hidden()
        # Search tag dropdown hidden
        assert page.evaluate("""() => {
            const dropdowns = [...document.querySelectorAll('[x-cloak]')];
            return dropdowns.length > 0 && dropdowns.every(el => getComputedStyle(el).display === 'none');
        }""")
        # Deck slot reserves height before Alpine mounts
        slot_height = page.locator(".cards-deck-slot").evaluate("el => el.getBoundingClientRect().height")
        assert slot_height >= 496

        # Table view
        page.goto("/cards/?view=table", wait_until="load")
        expect(page.get_by_test_id("card-create-modal")).to_be_hidden()
        expect(page.get_by_test_id("bulk-bar")).to_be_hidden()
        expect(page.get_by_test_id("bulk-tag-dialog")).to_be_hidden()
        assert page.evaluate("""() => {
            const cloaked = [...document.querySelectorAll('[x-cloak]')];
            return cloaked.length > 0 && cloaked.every(el => getComputedStyle(el).display === 'none');
        }""")

        # Profile view: both chart tooltips hidden
        page.goto("/profile", wait_until="load")
        tooltip_count = page.evaluate("""() => {
            const tips = [...document.querySelectorAll('[x-show="tooltip"], [x-show="ratingTip"]')];
            if (tips.length !== 2) return -1;
            return tips.filter(el => getComputedStyle(el).display === 'none').length;
        }""")
        assert tooltip_count == 2
    finally:
        ctx.close()


def test_pre_alpine_practice_defaults_and_saved_prefs_match_post_alpine(
    browser: Browser,
    base_url: str,
    authenticated_page: Page,
    app: Flask,
    test_user_id: int,
    clean_user_data,
):
    _seed_cards_with_tags(app, test_user_id, count=25)

    def read_practice_dom(p: Page) -> dict:
        return p.evaluate("""() => {
            const root = document.getElementById('practice-form-root');
            const runCount = root.querySelector('[x-text="runCount"]').textContent.trim();
            const startBtn = root.querySelector('button[type="submit"]');
            const countInput = document.getElementById('card_count_input');
            const decBtn = root.querySelector('button[aria-label="Decrease"]');
            const incBtn = root.querySelector('button[aria-label="Increase"]');
            const revLabel = root.querySelector('[data-testid="reverse-cards-option"]');
            const revCb = revLabel.querySelector('input[type="checkbox"]');
            const mcLabel = root.querySelector('[data-testid="multiple-choice-option"]');
            const mcCb = mcLabel.querySelector('input[type="checkbox"]');
            const textLabel = root.querySelector('[data-testid="text-mode-option"]');
            const textCb = textLabel ? textLabel.querySelector('input[type="checkbox"]') : null;
            const tagDropdown = root.querySelector('[x-show*="matches.length"]');
            return {
                runCount,
                startDisabled: startBtn.disabled,
                countValue: countInput.value,
                decDisabled: decBtn.disabled,
                incDisabled: incBtn.disabled,
                revChecked: revCb.checked,
                revDisabled: revCb.disabled,
                revDimmed: revLabel.classList.contains('opacity-60'),
                revHint: revLabel.querySelector('[x-text]').textContent.trim(),
                mcChecked: mcCb.checked,
                mcDisabled: mcCb.disabled,
                mcDimmed: mcLabel.classList.contains('opacity-60'),
                mcHint: mcLabel.querySelector('[x-text]').textContent.trim(),
                textChecked: textCb ? textCb.checked : null,
                tagDropdownHidden: tagDropdown ? getComputedStyle(tagDropdown).display === 'none' : true,
            };
        }""")

    # 1. Default (no saved prefs) with > 20 cards
    pre_ctx, pre_page = _new_pre_alpine_page(browser, base_url, authenticated_page)
    try:
        pre_page.goto("/practice", wait_until="load")
        pre_default = read_practice_dom(pre_page)
        assert pre_default["runCount"] == "20"
        assert pre_default["countValue"] == "20"
        assert pre_default["mcDisabled"] is True
        assert pre_default["mcDimmed"] is True
        assert pre_default["tagDropdownHidden"] is True

        authenticated_page.goto("/practice", wait_until="load")
        post_default = read_practice_dom(authenticated_page)
        assert pre_default == post_default

        # 2. Saved prefs with single tag, custom count at min, reverse + multipleChoice enabled
        prefs_single_tag = {
            "selectedTags": ["python"],
            "cardCount": 5,
            "reverseCards": True,
            "multipleChoice": True,
            "textMode": False,
        }
        pre_page.evaluate("p => localStorage.setItem('practicePrefs', JSON.stringify(p))", prefs_single_tag)
        pre_page.goto("/practice", wait_until="load")
        pre_saved = read_practice_dom(pre_page)
        assert pre_saved["runCount"] == "5"
        assert pre_saved["countValue"] == "5"
        assert pre_saved["decDisabled"] is True
        assert pre_saved["revChecked"] is True
        assert pre_saved["mcDisabled"] is False
        assert pre_saved["mcChecked"] is True
        assert pre_saved["mcDimmed"] is False

        authenticated_page.evaluate("p => localStorage.setItem('practicePrefs', JSON.stringify(p))", prefs_single_tag)
        authenticated_page.goto("/practice", wait_until="load")
        post_saved = read_practice_dom(authenticated_page)
        assert pre_saved == post_saved

        # 3. Saved prefs with textMode enabled (disables reverse + multipleChoice)
        prefs_text_mode = {
            "selectedTags": ["python"],
            "cardCount": 12,
            "reverseCards": True,
            "multipleChoice": True,
            "textMode": True,
        }
        pre_page.evaluate("p => localStorage.setItem('practicePrefs', JSON.stringify(p))", prefs_text_mode)
        pre_page.goto("/practice", wait_until="load")
        pre_text = read_practice_dom(pre_page)
        assert pre_text["textChecked"] is True
        assert pre_text["revDisabled"] is True
        assert pre_text["revChecked"] is False
        assert pre_text["mcDisabled"] is True
        assert pre_text["mcChecked"] is False

        authenticated_page.evaluate("p => localStorage.setItem('practicePrefs', JSON.stringify(p))", prefs_text_mode)
        authenticated_page.goto("/practice", wait_until="load")
        post_text = read_practice_dom(authenticated_page)
        assert pre_text == post_text
    finally:
        pre_ctx.close()


def test_navbar_navigation_bootstraps_without_api_fetch_or_nav_shift(
    authenticated_page: Page,
    app: Flask,
    test_user_id: int,
    clean_user_data,
):
    _seed_cards_with_tags(app, test_user_id, count=25)
    page = authenticated_page

    api_requests: list[str] = []

    def track_request(req):
        if "/api/cards" in req.url or "/api/tags" in req.url:
            api_requests.append(req.url)

    page.on("request", track_request)

    def nav_inner_box() -> dict:
        return page.locator("body > nav > div").evaluate("""el => {
            const r = el.getBoundingClientRect();
            return { x: Math.round(r.x), width: Math.round(r.width) };
        }""")

    # Start on Practice
    page.goto("/practice", wait_until="networkidle")
    practice_box = nav_inner_box()

    # Click Cards View
    page.get_by_role("link", name="Cards View").click()
    page.wait_for_url(re.compile(r"/cards/?$"))
    expect(page.locator('[x-ref="cardFront"]')).to_contain_text("Nav card 24 front")
    cards_box = nav_inner_box()

    # Click Table View
    page.get_by_role("link", name="Table View").click()
    page.wait_for_url(re.compile(r"/cards/\?view=table"))
    expect(page.get_by_test_id("card-row")).to_have_count(15)
    table_box = nav_inner_box()

    # Click Practice again
    page.get_by_role("link", name="Practice").click()
    page.wait_for_url(re.compile(r"/practice/?$"))
    expect(page.locator('[x-text="runCount"]')).to_have_text("20")
    practice_return_box = nav_inner_box()

    # Also check tall scrollable pages (/profile and /docs) keep navbar alignment
    page.goto("/profile", wait_until="networkidle")
    profile_box = nav_inner_box()
    page.goto("/docs", wait_until="networkidle")
    docs_box = nav_inner_box()

    assert api_requests == [], f"Unexpected initial API requests during navigation: {api_requests}"
    assert practice_box == cards_box == table_box == practice_return_box == profile_box == docs_box
