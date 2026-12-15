"""Interacting with a map on a card must not flip the card."""
import re

from playwright.sync_api import Page, expect

from src.extensions import db
from src.models import Card

EMPTY_STYLE = '{"version": 8, "sources": {}, "layers": []}'


def test_map_zoom_does_not_flip_card(authenticated_page: Page, app, test_user_id, clean_user_data):
    with app.app_context():
        db.session.add(Card(
            front='Where is this?\n<geojson>{"type": "Point", "coordinates": [4.9, 52.4]}</geojson>',
            back="Amsterdam", user_id=test_user_id,
        ))
        db.session.commit()

    page = authenticated_page
    # Don't depend on the remote base map in tests.
    page.route(re.compile(r"tiles\.openfreemap\.org/styles/"),
               lambda route: route.fulfill(content_type="application/json", body=EMPTY_STYLE))
    page.goto("/practice/start")
    expect(page).to_have_url(re.compile(r"/practice/session"))

    card = page.locator('.deck-card[data-top="true"]')
    show_answer = card.get_by_role("button", name="Show Answer")
    expect(show_answer).to_be_visible()

    zoom_in = card.locator(".maplibregl-ctrl-zoom-in")
    zoom_out = card.locator(".maplibregl-ctrl-zoom-out")
    expect(zoom_in).to_be_visible()
    zoom_in.click()
    zoom_out.click()
    card.locator(".geojson-map canvas").first.dblclick()

    # Still on the question side.
    expect(show_answer).to_be_visible()
    expect(card.get_by_role("button", name="Good")).to_be_hidden()
