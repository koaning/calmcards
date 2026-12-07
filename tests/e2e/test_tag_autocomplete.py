"""Tag autocomplete on the new-card chip input."""
from playwright.sync_api import Page, expect

from src.extensions import db
from src.models import Card, Tag


def test_autocomplete_suggests_existing_tag(
    authenticated_page: Page, app, test_user_id, default_deck: list[int],
):
    # Tag the first card so /api/tags returns "python"
    with app.app_context():
        card = Card.query.filter_by(user_id=test_user_id, id=default_deck[0]).one()
        tag = Tag(name="python", user_id=test_user_id)
        db.session.add(tag)
        db.session.flush()
        card.tags = [tag]
        db.session.commit()

    page = authenticated_page
    page.goto("/cards")

    page.get_by_role("button", name="Add", exact=True).click()
    new_tag_field = page.locator('[data-testid="tag-field-new"]')
    expect(new_tag_field).to_be_visible()
    new_tag_field.get_by_placeholder("add a tag…").fill("py")

    suggestion = page.locator('[data-testid="tag-suggestion"]', has_text="python")
    expect(suggestion).to_be_visible()
    suggestion.click()

    expect(new_tag_field.locator("text=python")).to_be_visible()
