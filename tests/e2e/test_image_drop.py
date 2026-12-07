"""Drag-and-drop image upload in the card editors.

Real OS drag-and-drop can't be automated, so these tests dispatch synthetic
dragenter/drop events carrying a DataTransfer with a File, which is exactly
what the browser hands static/js/image-drop.js for a real drop.
"""
import base64
import io
import re

from PIL import Image
from playwright.sync_api import Locator, Page, expect

from src.extensions import db
from src.models import Card, Media

MEDIA_MD = re.compile(r"!\[\]\(/media/[0-9a-f]{64}\)")


def png_b64(size=(120, 80), color=(30, 120, 220)) -> str:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()


DRAG_JS = """
(el, payload) => {
  const dt = new DataTransfer();
  const bytes = Uint8Array.from(atob(payload.b64), c => c.charCodeAt(0));
  dt.items.add(new File([bytes], payload.name, { type: payload.type }));
  for (const type of payload.events) {
    el.dispatchEvent(new DragEvent(type, { bubbles: true, cancelable: true, dataTransfer: dt }));
  }
}
"""


def drop_file(textarea: Locator, b64: str, name="diagram.png", mime="image/png", events=None) -> None:
    payload = {"b64": b64, "name": name, "type": mime, "events": events or ["dragenter", "dragover", "drop"]}
    textarea.evaluate(DRAG_JS, payload)


def open_create_modal(page: Page) -> Locator:
    page.goto("/cards")
    page.get_by_role("button", name="Add", exact=True).click()
    modal = page.get_by_test_id("card-create-modal")
    expect(modal).to_be_visible()
    return modal


def test_drop_image_into_create_modal(authenticated_page: Page, app, test_user_id, clean_user_data):
    page = authenticated_page
    modal = open_create_modal(page)
    front = modal.get_by_placeholder("Question or prompt…")
    front.fill("Which colour is this?")

    # Hovering a file over the field highlights it as a drop target.
    drop_file(front, png_b64(), events=["dragenter", "dragover"])
    expect(front).to_have_class(re.compile(r"\bimage-drop-active\b"))

    drop_file(front, png_b64(), events=["drop"])
    expect(front).not_to_have_class(re.compile(r"\bimage-drop-active\b"))
    expect(front).to_have_value(re.compile(r"^Which colour is this\?\n!\[\]\(/media/[0-9a-f]{64}\)$"))
    url = MEDIA_MD.search(front.input_value()).group(0)[4:-1]

    # The live preview renders the hosted image (and it actually loads).
    img = modal.get_by_test_id("card-create-preview-panel").locator(f'img[src="{url}"]')
    expect(img).to_be_visible()
    page.wait_for_function("img => img.complete && img.naturalWidth === 120", arg=img.element_handle())

    modal.get_by_placeholder("Answer…").fill("Blue")
    modal.get_by_role("button", name="Save", exact=True).click()
    expect(modal).to_be_hidden()
    with app.app_context():
        card = Card.query.filter_by(user_id=test_user_id).one()
        assert card.front.endswith(f"![]({url})")
        assert Media.query.filter_by(user_id=test_user_id).count() == 1


def test_drop_image_into_edit_modal(authenticated_page: Page, app, test_user_id, clean_user_data):
    with app.app_context():
        db.session.add(Card(front="Front text", back="Back text", user_id=test_user_id))
        db.session.commit()
    page = authenticated_page
    page.goto("/cards")
    expect(page.get_by_text("Front text")).to_be_visible()
    page.keyboard.press("e")
    edit_modal = page.get_by_test_id("card-edit-modal")
    back = edit_modal.get_by_placeholder("Answer…")
    expect(back).to_be_visible()
    back.evaluate("el => { el.focus(); el.setSelectionRange(0, 0); }")
    drop_file(back, png_b64(color=(10, 200, 10)))
    expect(back).to_have_value(re.compile(r"^!\[\]\(/media/[0-9a-f]{64}\)\nBack text$"))


def test_drop_image_on_add_card_page(authenticated_page: Page, clean_user_data):
    page = authenticated_page
    page.goto("/cards/add")
    front = page.locator('textarea[name="front"]')
    drop_file(front, png_b64())
    expect(front).to_have_value(MEDIA_MD)
    expect(page.locator('[x-ref="frontPreview"] img[src^="/media/"]')).to_be_visible()


def test_rejected_upload_removes_placeholder_and_shows_error(authenticated_page: Page, clean_user_data):
    page = authenticated_page
    modal = open_create_modal(page)
    front = modal.get_by_placeholder("Question or prompt…")
    front.fill("Keep me")
    # Claims to be a PNG, but the server can't decode it.
    drop_file(front, base64.b64encode(b"not an image at all").decode(), name="fake.png")
    error = modal.get_by_test_id("image-drop-error")
    expect(error).to_contain_text("Couldn't upload fake.png")
    expect(front).to_have_value("Keep me")


def test_non_image_file_is_refused_client_side(authenticated_page: Page, clean_user_data):
    page = authenticated_page
    modal = open_create_modal(page)
    front = modal.get_by_placeholder("Question or prompt…")
    drop_file(front, base64.b64encode(b"hello").decode(), name="notes.txt", mime="text/plain")
    expect(modal.get_by_test_id("image-drop-error")).to_contain_text("only PNG, JPEG, WebP and GIF")
    expect(front).to_have_value("")


def test_drop_image_into_practice_edit_form(authenticated_page: Page, app, test_user_id, default_deck):  # noqa: ARG001
    page = authenticated_page
    page.goto("/practice/start")
    expect(page.get_by_role("button", name="Show Answer")).to_be_visible()
    page.keyboard.press("e")
    modal = page.locator('[data-testid="practice-edit-modal"]')
    front = modal.get_by_placeholder("Question…")
    expect(front).to_be_visible()
    drop_file(front, png_b64())
    expect(front).to_have_value(re.compile(r"^Card \d+ front\n!\[\]\(/media/[0-9a-f]{64}\)$"))
    modal.get_by_role("button", name=re.compile(r"^\s*Save\s*$")).click()
    expect(modal).to_be_hidden()
    with app.app_context():
        assert Card.query.filter(Card.user_id == test_user_id, Card.front.like("%/media/%")).count() == 1
