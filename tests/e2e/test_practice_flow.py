"""Practice session flow: start, flip, rate, advance, finish."""
import re

from playwright.sync_api import Page, expect


def test_full_practice_session(authenticated_page: Page, default_deck: list[int]):
    page = authenticated_page
    page.goto("/practice/start")
    expect(page).to_have_url(re.compile(r"/practice/session"))
    expect(page.get_by_role("button", name="Show Answer")).to_be_visible()

    # Rate every card "Good" until the session ends
    for _ in range(len(default_deck)):
        page.keyboard.press("Space")
        page.keyboard.press("3")

    expect(page).to_have_url(re.compile(r"/api/session/end"))


def test_practice_back_returns_to_table_view(authenticated_page: Page, default_deck: list[int]):
    page = authenticated_page
    page.goto("/cards?view=table")
    expect(page.locator('[data-testid="cards-table"]')).to_be_visible()

    page.get_by_role("button", name="Practice").click()
    expect(page).to_have_url(re.compile(r"/practice/session"))

    page.get_by_role("link", name="Back").click()
    expect(page).to_have_url(re.compile(r"/cards/\?view=table$"))


def test_practice_back_returns_to_practice_home_on_mobile(authenticated_page: Page, default_deck: list[int]):
    page = authenticated_page
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto("/practice/start")
    expect(page).to_have_url(re.compile(r"/practice/session"))

    page.get_by_role("link", name="Back").click()
    expect(page).to_have_url(re.compile(r"/practice/?$"))


def test_no_cards_redirects_to_practice_home(authenticated_page: Page, clean_user_data):
    page = authenticated_page
    page.goto("/practice/start")
    expect(page).to_have_url(re.compile(r"/practice/?$"))


def test_grade_buttons_fit_inside_card_on_mobile(authenticated_page: Page, default_deck: list[int]):
    page = authenticated_page
    page.set_viewport_size({"width": 375, "height": 667})
    page.goto("/practice/start")
    page.get_by_role("button", name="Show Answer").click()

    card = page.locator('.deck-card[data-top="true"]').bounding_box()
    for name in ("Again", "Hard", "Good", "Easy"):
        button = page.get_by_role("button", name=name).bounding_box()
        assert button["x"] >= card["x"]
        assert button["x"] + button["width"] <= card["x"] + card["width"]
