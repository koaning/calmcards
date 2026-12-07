"""Edit-during-practice modal: `e` opens modal, save persists."""
import re

from playwright.sync_api import Page, expect

from src.extensions import db
from src.models import Card


def test_edit_modal_save_updates_card(authenticated_page: Page, app, test_user_id, default_deck):  # noqa: ARG001
    page = authenticated_page
    page.goto("/practice/start")
    expect(page).to_have_url(re.compile(r"/practice/session"))
    expect(page.get_by_role("button", name="Show Answer")).to_be_visible()

    modal = page.locator('[data-testid="practice-edit-modal"]')
    expect(modal).to_be_hidden()

    page.keyboard.press("e")
    expect(modal).to_be_visible()

    front_input = modal.get_by_placeholder("Question…")
    front_input.fill("Edited front")
    modal.get_by_role("button", name=re.compile(r"^\s*Save\s*$")).click()

    expect(modal).to_be_hidden()

    with app.app_context():
        edited = Card.query.filter_by(user_id=test_user_id, front="Edited front").one()
        assert re.fullmatch(r"Card \d+ back", edited.back)


def test_edit_modal_cancel_via_escape(authenticated_page: Page, default_deck):  # noqa: ARG001
    page = authenticated_page
    page.goto("/practice/start")
    expect(page.get_by_role("button", name="Show Answer")).to_be_visible()

    page.keyboard.press("e")
    modal = page.locator('[data-testid="practice-edit-modal"]')
    expect(modal).to_be_visible()

    page.keyboard.press("Escape")
    expect(modal).to_be_hidden()


def test_edit_modal_shows_markdown_and_keeps_widgets(
    authenticated_page: Page, app, test_user_id, clean_user_data,  # noqa: ARG001
):
    """Widgets render in practice, the editor gets the raw Markdown, and an
    edit re-renders the widget rather than its source."""
    source = '<terminal title="Shell">\ngit init\n</terminal>'
    with app.app_context():
        db.session.add(Card(front=source, back=source, user_id=test_user_id))
        db.session.commit()

    page = authenticated_page
    page.goto("/practice/start")
    face = page.locator('.deck-card[data-top="true"] .face-body[data-face="prompt"]')
    expect(face.locator(".terminal-widget")).to_have_count(1)

    page.keyboard.press("e")
    modal = page.locator('[data-testid="practice-edit-modal"]')
    front_input = modal.get_by_placeholder("Question…")
    expect(front_input).to_have_value(source)

    front_input.fill(source.replace("git init", "git status"))
    modal.get_by_role("button", name=re.compile(r"^\s*Save\s*$")).click()
    expect(modal).to_be_hidden()
    expect(face.locator(".terminal-widget")).to_contain_text("git status")

    page.keyboard.press("e")
    expect(front_input).to_have_value(source.replace("git init", "git status"))
