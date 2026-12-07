"""Card CRUD from the /cards page: create inline, edit inline, delete."""
import io

from PIL import Image
from playwright.sync_api import Page, expect

from src.extensions import db
from src.models import Card
from src.routes.media import save_image


def assert_preview_boxes_align(modal):
    for idx in range(2):
        editor_box = modal.locator("textarea").nth(idx).bounding_box()
        preview_box = modal.locator(".card-form-preview-box").nth(idx).bounding_box()
        assert editor_box is not None
        assert preview_box is not None
        assert abs(editor_box["y"] - preview_box["y"]) < 0.5
        assert abs(editor_box["height"] - preview_box["height"]) < 0.5


def test_create_edit_delete_card(authenticated_page: Page, app, test_user_id, clean_user_data):
    page = authenticated_page
    page.goto("/cards")

    # Empty state: prompt to add first card
    expect(page.get_by_text("No cards found")).to_be_visible()

    # Open the create form via the always-visible "Add" toolbar button
    page.get_by_role("button", name="Add", exact=True).click()
    modal = page.get_by_test_id("card-create-modal")
    expect(modal).to_be_visible()
    # The Front field should be auto-focused so you can type immediately
    expect(modal.get_by_placeholder("Question or prompt…")).to_be_focused()
    modal.get_by_placeholder("Question or prompt…").fill("What is Python?")
    modal.get_by_placeholder("Answer…").fill("A programming language")
    modal.get_by_role("button", name="Save", exact=True).click()

    # Card now visible on the deck front
    expect(page.get_by_text("What is Python?")).to_be_visible()

    # Edit via `e` keystroke
    page.keyboard.press("e")
    edit_modal = page.get_by_test_id("card-edit-modal")
    edit_front = page.get_by_placeholder("Question…")
    expect(edit_front).to_be_visible()
    edit_front.fill("What is Python (edited)?")
    expect(edit_modal.get_by_test_id("card-edit-preview-panel").get_by_text("What is Python (edited)?")).to_be_visible()
    assert_preview_boxes_align(edit_modal)
    edit_modal.get_by_role("button", name="Save", exact=True).click()
    # Save triggers a 600ms delay before the form closes; wait for it.
    expect(edit_front).to_be_hidden()

    with app.app_context():
        card = Card.query.filter_by(user_id=test_user_id).one()
        assert card.front == "What is Python (edited)?"

    # Delete: re-enter edit mode, accept the confirm dialog, click Delete
    page.keyboard.press("e")
    expect(edit_front).to_be_visible()
    page.once("dialog", lambda dialog: dialog.accept())
    edit_modal.get_by_role("button", name="Delete").click()

    expect(page.get_by_text("No cards found")).to_be_visible()
    with app.app_context():
        assert Card.query.filter_by(user_id=test_user_id).count() == 0


def test_table_create_save_and_add_another(authenticated_page: Page, app, test_user_id, clean_user_data):
    page = authenticated_page
    page.goto("/cards?view=table")

    page.get_by_role("button", name="Add", exact=True).click()
    modal = page.get_by_test_id("card-create-modal")
    front = modal.get_by_placeholder("Question or prompt…")
    back = modal.get_by_placeholder("Answer…")
    tags = modal.get_by_placeholder("add a tag…")

    front.fill("First table card")
    back.fill("First table answer")
    expect(modal.locator('[data-card-preview="true"]').get_by_text("First table card")).to_be_visible()
    expect(modal.locator('[data-card-preview="true"]').get_by_text("First table answer")).to_be_visible()
    assert_preview_boxes_align(modal)
    tags.fill("batch")
    tags.press("Enter")
    modal.get_by_role("button", name="Save & add another", exact=True).click()

    expect(modal).to_be_visible()
    expect(front).to_have_value("")
    expect(back).to_have_value("")
    expect(modal.get_by_test_id("tag-field-new").get_by_text("batch")).to_be_visible()

    front.fill("Second table card")
    back.fill("Second table answer")
    modal.get_by_role("button", name="Save", exact=True).click()

    expect(modal).to_be_hidden()
    table = page.get_by_test_id("cards-table")
    expect(table.get_by_text("First table card")).to_be_visible()
    expect(table.get_by_text("Second table card")).to_be_visible()

    with app.app_context():
        cards = Card.query.filter_by(user_id=test_user_id).order_by(Card.front).all()
        assert [card.front for card in cards] == ["First table card", "Second table card"]
        assert all([tag.name for tag in card.tags] == ["batch"] for card in cards)


def test_create_modal_preview_toggle_persists(authenticated_page: Page, clean_user_data):
    page = authenticated_page
    page.goto("/cards")
    page.evaluate("window.localStorage.removeItem('cardCreatePreviewEnabled')")

    page.get_by_role("button", name="Add", exact=True).click()
    modal = page.get_by_test_id("card-create-modal")
    expect(modal.get_by_test_id("card-create-preview-panel")).to_be_visible()

    modal.get_by_test_id("card-create-preview-toggle").click()
    expect(modal.get_by_test_id("card-create-preview-panel")).to_be_hidden()
    assert page.evaluate("window.localStorage.getItem('cardCreatePreviewEnabled')") == "false"

    modal.get_by_role("button", name="Cancel").click()
    page.get_by_role("button", name="Add", exact=True).click()
    expect(modal.get_by_test_id("card-create-preview-panel")).to_be_hidden()

    modal.get_by_test_id("card-create-preview-toggle").click()
    assert page.evaluate("window.localStorage.getItem('cardCreatePreviewEnabled')") == "true"


def test_table_row_shows_thumbnails_and_widget_chips_not_markup(authenticated_page: Page, app, test_user_id, clean_user_data):
    buf = io.BytesIO()
    Image.new("RGB", (40, 30), (200, 40, 40)).save(buf, format="PNG")
    with app.test_request_context():
        sha = save_image(test_user_id, buf.getvalue()).hash
        db.session.add(Card(front=f"![](/media/{sha})\nWhich flag is this?", back="Austria", user_id=test_user_id))
        db.session.add(Card(front=f"![](/media/{sha})", back="Image only", user_id=test_user_id))
        db.session.add(Card(
            front='Where is this?\n<geojson>{"type": "Point", "coordinates": [4.9, 52.4]}</geojson>',
            back="Amsterdam", user_id=test_user_id,
        ))
        db.session.add(Card(front='<fret-board chord="Am"></fret-board>', back="A minor", user_id=test_user_id))
        db.session.commit()

    page = authenticated_page
    page.goto("/cards?view=table")
    rows = page.get_by_test_id("card-row")
    expect(rows).to_have_count(4)
    expect(page.get_by_test_id("row-thumbnail")).to_have_count(2)
    expect(page.get_by_test_id("row-thumbnail").first).to_have_attribute("src", f"/media/{sha}")
    expect(page.get_by_test_id("cards-table").get_by_text("Which flag is this?")).to_be_visible()
    expect(page.get_by_test_id("cards-table")).not_to_contain_text("/media/")
    # Widgets show as chips, not raw markup.
    expect(page.get_by_test_id("row-widget")).to_have_text(["map", "chord Am"])
    expect(page.get_by_test_id("cards-table").get_by_text("Where is this?")).to_be_visible()
    expect(page.get_by_test_id("cards-table")).not_to_contain_text("coordinates")
    expect(page.get_by_test_id("cards-table")).not_to_contain_text("fret-board")
    # Wait for the thumbnail to actually load (the user owns the media).
    page.wait_for_function(
        "() => [...document.querySelectorAll('[data-testid=row-thumbnail]')].every(i => i.complete && i.naturalWidth > 0)"
    )
    page.get_by_test_id("cards-table").screenshot(path="/tmp/table-thumbs.png")
