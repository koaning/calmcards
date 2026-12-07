"""Profile activity: heatmap + rating-mix chart render with seeded data."""
import re
from datetime import UTC, datetime

from playwright.sync_api import Page, expect

from src.extensions import db
from src.models import Review


def test_profile_activity_renders_with_seeded_reviews(
    authenticated_page: Page, app, test_user_id, default_deck: list[int],
):
    with app.app_context():
        for rating in ("Again", "Hard", "Good", "Easy"):
            db.session.add(Review(
                user_id=test_user_id,
                card_id=default_deck[0],
                rating=rating,
                reviewed_at=datetime.now(UTC),
            ))
        db.session.commit()

    page = authenticated_page
    page.goto("/profile")

    expect(page.get_by_role("heading", name="Your profile")).to_be_visible()
    expect(page.get_by_text("Practice activity")).to_be_visible()
    expect(page.get_by_text("Rating mix by week")).to_be_visible()

    # Legend confirms the chart rendered (each rating swatch is in a span)
    for rating in ("Again", "Hard", "Good", "Easy"):
        expect(page.get_by_text(rating, exact=True).first).to_be_visible()


def test_profile_activity_renders_when_empty(authenticated_page: Page, clean_user_data):
    page = authenticated_page
    page.goto("/profile")
    expect(page.get_by_role("heading", name="Your profile")).to_be_visible()
    expect(page.get_by_text("Practice activity")).to_be_visible()


def test_old_dashboard_url_redirects_to_profile(authenticated_page: Page):
    page = authenticated_page
    page.goto("/dashboard-overview")
    expect(page).to_have_url(re.compile(r"/profile$"))
    expect(page.get_by_text("Practice activity")).to_be_visible()
