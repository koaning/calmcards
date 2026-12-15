"""<geojson> maps without a `height` fill the review card (issue #8)."""
import re

import pytest
from playwright.sync_api import Page, expect

from src.extensions import db
from src.models import Card, Tag

CITIES = {
    "Amsterdam": [4.9041, 52.3676],
    "Lisbon": [-9.139, 38.722],
    "Oslo": [10.752, 59.913],
    "Rome": [12.496, 41.903],
}

# Map height, its face-body's height and whether that face-body scrolls.
MEASURE_JS = """face => {
  const map = face.querySelector('.geojson-map');
  return {
    map: map.getBoundingClientRect().height,
    body: face.clientHeight,
    scrolls: face.scrollHeight > face.clientHeight + 1,
    canvas: map.querySelector('canvas')?.clientHeight ?? 0,
  };
}"""


def _seed(app, user_id, height_attr=""):
    with app.app_context():
        tag = Tag(name="geo", user_id=user_id)
        db.session.add(tag)
        db.session.flush()
        for name, coords in CITIES.items():
            card = Card(
                front=f'Which city is this?\n\n<geojson{height_attr}>{{"type": "Point", "coordinates": {coords}}}</geojson>',
                back=name,
                user_id=user_id,
            )
            card.tags = [tag]
            db.session.add(card)
        db.session.commit()


def _measure(page: Page, face):
    expect(face.locator(".geojson-map canvas")).to_be_visible()
    # Let the ResizeObserver settle the canvas to the final size.
    page.wait_for_function(
        """face => {
          const map = face.querySelector('.geojson-map');
          const canvas = map.querySelector('canvas');
          return canvas && Math.abs(canvas.clientHeight - map.clientHeight) <= 1;
        }""",
        arg=face.element_handle(),
    )
    return face.evaluate(MEASURE_JS)


@pytest.mark.parametrize(
    "viewport",
    [{"width": 1280, "height": 900}, {"width": 390, "height": 760}],
    ids=["desktop", "mobile"],
)
def test_map_fills_card_in_choice_and_flip_mode(
    authenticated_page: Page, app, test_user_id, clean_user_data, viewport,  # noqa: ARG001
):
    _seed(app, test_user_id)
    page = authenticated_page
    page.set_viewport_size(viewport)
    page.goto("/practice/start?tags=geo&choice=1")
    expect(page).to_have_url(re.compile(r"/practice/session"))

    top = page.locator('.deck-card[data-top="true"]')
    prompt = top.locator('[data-face="prompt"]')

    # Card 1: multiple choice. The map fits above the four buttons, no scrolling.
    expect(top.locator('[data-testid="choice-actions"]')).to_be_visible()
    choice = _measure(page, prompt)
    assert not choice["scrolls"], choice
    assert choice["map"] >= 100, choice

    # Answer it, then card 2 is a plain flashcard with a larger map.
    next_prompt = page.locator('.deck-card[data-top="true"] [data-face="prompt"]')
    first = top.get_attribute("data-card-id")
    with app.app_context():
        name = db.session.get(Card, int(first)).back
    top.locator(".choice-btn", has_text=name).click()
    expect(page.locator('.deck-card[data-top="true"]')).not_to_have_attribute("data-card-id", first)
    expect(page.get_by_role("button", name="Show Answer")).to_be_visible()
    flip = _measure(page, next_prompt)
    assert not flip["scrolls"], flip
    assert flip["map"] > choice["map"] + 40, (flip, choice)
    assert flip["map"] >= flip["body"] - 50, flip  # only the question text above it


def test_explicit_height_is_kept(
    authenticated_page: Page, app, test_user_id, clean_user_data,  # noqa: ARG001
):
    _seed(app, test_user_id, height_attr=' height="130"')
    page = authenticated_page
    page.set_viewport_size({"width": 1280, "height": 900})
    page.goto("/practice/start?tags=geo")
    prompt = page.locator('.deck-card[data-top="true"] [data-face="prompt"]')
    size = _measure(page, prompt)
    assert round(size["map"]) == 130, size
