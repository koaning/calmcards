"""Smoke: pages load, login works, authenticated routes are reachable."""
import re

from playwright.sync_api import Page, expect


def test_homepage_redirects_to_login(page: Page):
    page.goto("/")
    expect(page).to_have_url(re.compile(r"/login$"))
    expect(page).to_have_title("Login | CalmCards")
    expect(page.get_by_role("heading", name="Login to CalmCards")).to_be_visible()


def test_login_page_renders(page: Page):
    page.goto("/login")
    expect(page.get_by_placeholder("Username")).to_be_visible()
    expect(page.get_by_placeholder("Password")).to_be_visible()
    expect(page.get_by_role("button", name="Login")).to_be_visible()


def test_cards_requires_auth(page: Page):
    page.goto("/cards")
    expect(page).to_have_url(re.compile(r"/login"))


def test_authenticated_user_reaches_practice_and_profile(authenticated_page: Page):
    expect(authenticated_page).to_have_url(re.compile(r"/practice/?$"))
    authenticated_page.goto("/profile")
    expect(authenticated_page.get_by_role("heading", name="Your profile")).to_be_visible()
