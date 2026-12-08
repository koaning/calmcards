"""Multiple choice: the one-tag checkbox rule and answering in a session."""
import io
import re
import time

from PIL import Image
from playwright.sync_api import Page, expect

from src.extensions import db
from src.models import Card, Review, ReviewMode, Tag
from src.routes.media import media_json, save_image

COUNTRIES = ["Romania", "Chad", "Indonesia", "Monaco", "Poland", "Ireland"]


def _seed(app, user_id):
    with app.app_context():
        flags = Tag(name="flags", user_id=user_id)
        spanish = Tag(name="spanish", user_id=user_id)
        db.session.add_all([flags, spanish])
        db.session.flush()
        for name in COUNTRIES:
            card = Card(front=f"flag of {name}", back=name, user_id=user_id)
            card.tags = [flags]
            db.session.add(card)
        for word in ["perro", "gato", "casa", "mesa"]:
            card = Card(front=word, back=f"{word} (en)", user_id=user_id)
            card.tags = [spanish]
            db.session.add(card)
        db.session.commit()


def _add_tag(page: Page, name: str):
    page.get_by_label("Add tag").fill(name)
    page.get_by_label("Add tag").press("Enter")


def _wait_for(predicate, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return
        time.sleep(0.05)
    raise AssertionError("condition not met in time")


def test_choice_checkbox_needs_exactly_one_tag(
    authenticated_page: Page, app, test_user_id, clean_user_data,  # noqa: ARG001
):
    _seed(app, test_user_id)
    page = authenticated_page
    page.evaluate("localStorage.removeItem('practicePrefs')")
    page.goto("/practice")

    checkbox = page.get_by_role("checkbox", name=re.compile("Include multiple choice"))
    expect(checkbox).to_be_disabled()

    _add_tag(page, "flags")
    expect(checkbox).to_be_enabled()
    checkbox.check()
    expect(checkbox).to_be_checked()

    # A second tag disables and unticks it.
    _add_tag(page, "spanish")
    expect(checkbox).to_be_disabled()
    expect(checkbox).not_to_be_checked()
    expect(page.get_by_text("Pick exactly one tag to use multiple choice.")).to_be_visible()

    # Back to one tag: available again, but stays unticked.
    page.get_by_role("button", name="Remove tag").last.click()
    expect(checkbox).to_be_enabled()
    expect(checkbox).not_to_be_checked()


def test_start_with_one_tag_sends_choice(
    authenticated_page: Page, app, test_user_id, clean_user_data,  # noqa: ARG001
):
    _seed(app, test_user_id)
    page = authenticated_page
    page.evaluate("localStorage.removeItem('practicePrefs')")
    page.goto("/practice")
    _add_tag(page, "flags")
    page.get_by_role("checkbox", name=re.compile("Include multiple choice")).check()

    page.get_by_role("button", name="Start flashcards").click()

    expect(page).to_have_url(re.compile(r"/practice/session\?.*choice=1"))
    expect(page.locator('[data-testid="choice-actions"]').first).to_be_visible()


def test_answering_multiple_choice(
    authenticated_page: Page, app, test_user_id, clean_user_data,  # noqa: ARG001
):
    _seed(app, test_user_id)
    page = authenticated_page
    page.goto("/practice/start?tags=flags&choice=1")
    expect(page).to_have_url(re.compile(r"/practice/session"))

    top = page.locator('.deck-card[data-top="true"]')
    choices = top.locator('[data-testid="choice-actions"]')

    # Card 1 is multiple choice: pick a wrong option with its number key.
    expect(choices).to_be_visible()
    expect(page.get_by_role("button", name="Show Answer")).to_be_hidden()
    first_answer = top.locator('[data-face="prompt"]').inner_text().removeprefix("flag of ").strip()
    options = choices.locator(".choice-btn")
    expect(options).to_have_count(4)
    labels = [options.nth(i).locator(".choice-content").inner_text().strip() for i in range(4)]
    assert first_answer in labels
    wrong_index = next(i for i, label in enumerate(labels) if label != first_answer)
    page.keyboard.press(str(wrong_index + 1))

    expect(options.nth(wrong_index)).to_have_class(re.compile("choice-wrong"))
    expect(choices.locator('[data-correct="true"]')).to_have_text(re.compile(first_answer))
    expect(choices.get_by_role("button", name="Continue")).to_be_visible()
    page.keyboard.press("Space")

    # Card 2 is a plain flashcard.
    expect(page.get_by_role("button", name="Show Answer")).to_be_visible()
    page.keyboard.press("Space")
    page.keyboard.press("3")

    # Card 3 is multiple choice again: click the right answer; it moves on by itself.
    expect(choices).to_be_visible()
    answer = top.locator('[data-face="prompt"]').inner_text().removeprefix("flag of ").strip()
    choices.locator(".choice-btn", has_text=answer).click()
    expect(top.locator('[data-face="prompt"]')).not_to_have_text(f"flag of {answer}")

    def logged():
        with app.app_context():
            return Review.query.filter_by(user_id=test_user_id).count() == 3

    _wait_for(logged)
    with app.app_context():
        # {card back: (rating, review mode or None)}
        modes = {}
        for review in Review.query.filter_by(user_id=test_user_id):
            mode = ReviewMode.query.filter_by(review_id=review.id).one_or_none()
            modes[db.session.get(Card, review.card_id).back] = (review.rating, mode and mode.mode)
        assert modes.pop(first_answer) == ("Again", "choice")
        assert modes.pop(answer) == ("Hard", "choice")
        assert list(modes.values()) == [("Good", None)]


def _upload_png(app, user_id: int, colour: str) -> str:
    """Store a small PNG for the user and return the Markdown that embeds it.

    Goes through the app's own upload code rather than HTTP: Playwright's
    request API sends a different User-Agent, which Flask-Login's strong
    session protection treats as a stolen session.
    """
    buf = io.BytesIO()
    Image.new("RGB", (30, 20), colour).save(buf, "PNG")
    with app.app_context():
        return media_json(save_image(user_id, buf.getvalue()))["markdown"]


def test_image_answers_become_image_options(
    authenticated_page: Page, app, test_user_id, clean_user_data,  # noqa: ARG001
):
    """Reversed flag cards offer the uploaded flag images as options, alt text or not."""
    page = authenticated_page
    colours = {"Romania": "#002B7F", "Chad": "#FECB00", "Ireland": "#169B62", "Italy": "#CE2B37"}
    fronts = {}
    for i, (name, colour) in enumerate(colours.items()):
        markdown = _upload_png(app, test_user_id, colour)
        # Alt text makes the Markdown longer than the 80-character limit for text.
        fronts[name] = markdown.replace("![]", f"![Flag of {name}]") if i % 2 else markdown
    with app.app_context():
        tag = Tag(name="flags", user_id=test_user_id)
        db.session.add(tag)
        db.session.flush()
        for name, front in fronts.items():
            card = Card(front=front, back=name, user_id=test_user_id)
            card.tags = [tag]
            db.session.add(card)
        db.session.commit()

    # Reverse cards on: card 1 is forward choice, card 2 reverse choice.
    page.goto("/practice/start?tags=flags&choice=1&direction=mixed")
    top = page.locator('.deck-card[data-top="true"]')
    choices = top.locator('[data-testid="choice-actions"]')

    expect(choices).to_be_visible()
    expect(top.locator('[data-face="prompt"] img')).to_be_visible()
    src = top.locator('[data-face="prompt"] img').get_attribute("src")
    name = next(n for n, front in fronts.items() if src in front)
    choices.locator(".choice-btn", has_text=name).click()

    expect(top.locator('.face-label').first).to_have_text("Back")
    expect(choices).to_be_visible()
    images = choices.locator(".choice-btn img")
    expect(images).to_have_count(4)
    for i in range(4):
        expect(images.nth(i)).to_be_visible()
        assert images.nth(i).evaluate("img => img.complete && img.naturalWidth > 0")
    prompt = top.locator('[data-face="prompt"]').inner_text().strip()
    correct_src = re.search(r"\((/media/[0-9a-f]+)\)", fronts[prompt]).group(1)
    choices.locator(f'.choice-btn:has(img[src="{correct_src}"])').click()
    expect(choices.locator('[data-correct="true"] img')).to_have_attribute("src", correct_src)


def test_choice_buttons_match_their_card_after_load(
    authenticated_page: Page, app, test_user_id, clean_user_data,  # noqa: ARG001
):
    """One fetch per page load, so the rendered options and the answer key agree.

    `init()` used to run twice (Alpine's automatic call plus `x-init`), and the
    second payload's reshuffled options were checked against the first one's
    button texts: the right answer could be marked wrong.
    """
    _seed(app, test_user_id)
    page = authenticated_page
    fetches = []
    page.on("request", lambda r: "/api/session/cards" in r.url and fetches.append(r.url))

    page.goto("/practice/start?tags=flags&choice=1")
    top = page.locator('.deck-card[data-top="true"]')
    choices = top.locator('[data-testid="choice-actions"]')
    expect(choices).to_be_visible()
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(500)
    assert len(fetches) == 1

    labels = choices.locator(".choice-content").all_inner_texts()
    state = page.evaluate(
        "() => Alpine.$data(document.querySelector('[x-data^=practiceSession]'))"
        ".currentCard.options.map(o => ({content: o.content, correct: o.correct}))"
    )
    assert [label.strip() for label in labels] == [o["content"] for o in state]

    answer = top.locator('[data-face="prompt"]').inner_text().removeprefix("flag of ").strip()
    assert [o["content"] for o in state if o["correct"]] == [answer]
    choices.locator(".choice-btn", has_text=answer).click()
    expect(choices.locator(".choice-wrong")).to_have_count(0)

    def logged():
        with app.app_context():
            return Review.query.filter_by(user_id=test_user_id).count() == 1

    _wait_for(logged)
    with app.app_context():
        assert Review.query.filter_by(user_id=test_user_id).one().rating == "Hard"
