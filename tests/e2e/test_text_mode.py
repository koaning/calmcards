"""Text mode: type the answer; the judge's verdict grades the card.

The e2e server runs with ``JUDGE_PROVIDER=fake`` (see conftest), an offline
judge that string-matches, so nothing external is called.
"""
import json
import re
from pathlib import Path

from playwright.sync_api import Page, expect

from src.extensions import db
from src.judge import Judge, JudgeError
from src.judge_log import read_judgements
from src.models import Card, Review, ReviewMode, Tag


def _log_lines(app):
    path = Path(app.config["JUDGE_LOG_PATH"])
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_text_mode_checkbox_starts_text_session(authenticated_page: Page, default_deck: list[int]):
    page = authenticated_page
    page.goto("/practice")
    page.get_by_role("checkbox", name=re.compile("Type your answers")).check()
    page.get_by_role("button", name="Start flashcards").click()

    expect(page).to_have_url(re.compile(r"/practice/session\?.*text=1"))
    expect(page.get_by_test_id("text-answer-input").first).to_be_visible()

    # Reset the saved preference so other tests start from plain flashcards.
    page.goto("/practice")
    page.get_by_role("checkbox", name=re.compile("Type your answers")).uncheck()


def test_text_mode_checkbox_nullifies_reverse_and_multiple_choice(
    authenticated_page: Page, app, test_user_id, clean_user_data,  # noqa: ARG001
):
    with app.app_context():
        flags = Tag(name="flags", user_id=test_user_id)
        db.session.add(flags)
        db.session.flush()
        for name in ("Romania", "Chad", "Indonesia", "Monaco", "Poland"):
            card = Card(front=f"flag of {name}", back=name, user_id=test_user_id)
            card.tags = [flags]
            db.session.add(card)
        db.session.commit()

    page = authenticated_page
    page.evaluate("localStorage.removeItem('practicePrefs')")
    page.goto("/practice")

    page.get_by_label("Add tag").fill("flags")
    page.get_by_label("Add tag").press("Enter")

    reverse_cb = page.get_by_role("checkbox", name=re.compile("Include reverse cards"))
    choice_cb = page.get_by_role("checkbox", name=re.compile("Include multiple choice"))
    text_cb = page.get_by_role("checkbox", name=re.compile("Type your answers"))

    reverse_cb.check()
    choice_cb.check()
    expect(reverse_cb).to_be_checked()
    expect(choice_cb).to_be_checked()

    # Ticking Type your answers unticks and disables both other checkboxes.
    text_cb.check()
    expect(reverse_cb).not_to_be_checked()
    expect(reverse_cb).to_be_disabled()
    expect(choice_cb).not_to_be_checked()
    expect(choice_cb).to_be_disabled()
    expect(page.get_by_test_id("reverse-cards-option")).to_contain_text("Off while typing your answers.")
    expect(page.get_by_test_id("multiple-choice-option")).to_contain_text("Off while typing your answers.")

    page.get_by_role("button", name="Start flashcards").click()
    expect(page).to_have_url(re.compile(r"/practice/session\?.*text=1"))
    assert "choice=1" not in page.url
    assert "direction=mixed" not in page.url
    expect(page.get_by_test_id("text-answer-input").first).to_be_visible()
    expect(page.locator('[data-testid="choice-actions"]')).to_have_count(0)

    # Back on /practice: remembered text mode keeps both disabled; unticking re-enables them (unticked).
    page.goto("/practice")
    expect(text_cb).to_be_checked()
    expect(reverse_cb).to_be_disabled()
    expect(choice_cb).to_be_disabled()

    text_cb.uncheck()
    expect(reverse_cb).to_be_enabled()
    expect(reverse_cb).not_to_be_checked()
    expect(choice_cb).to_be_enabled()
    expect(choice_cb).not_to_be_checked()


def _wait_for_grades(app, before, count, page):
    """The rating sync is fire-and-forget, so poll the log for the grade lines."""
    for _ in range(50):
        lines = _log_lines(app)[before:]
        judgements = [e for e in lines if e["event"] == "judgement"]
        grades = [e for e in lines if e["event"] == "grade"]
        if len(grades) >= count:
            return judgements, grades
        page.wait_for_timeout(100)
    raise AssertionError(f"expected {count} grade lines, got {grades}")


def test_correct_answer_moves_on_by_itself(app, authenticated_page: Page, default_deck: list[int]):
    page = authenticated_page
    before = len(_log_lines(app))
    page.goto("/practice/start?text=1")

    top = page.locator('.deck-card[data-top="true"]')
    front = top.locator('[data-face="prompt"]').inner_text().strip()
    answer = front.replace("front", "back")  # "Card 3 front" -> "Card 3 back"

    box = top.get_by_test_id("text-answer-input")
    expect(box).to_be_focused()
    # There is no Check button: Enter submits.
    expect(top.get_by_role("button", name="Check")).to_have_count(0)
    # Space and digits go into the box, not to the flip/grade shortcuts.
    box.type(answer.lower())
    box.press("Enter")

    # The verdict shows next to the real answer, with no grade buttons...
    verdict = top.get_by_test_id("judge-verdict")
    expect(verdict).to_have_attribute("data-verdict", "correct")
    expect(top.get_by_test_id("verdict-badge")).to_have_text(re.compile(r"Correct · \d+% confident"))
    expect(top.get_by_test_id("typed-answer")).to_have_text(answer.lower())
    expect(top.locator('[data-face="answer"]')).to_have_text(answer)
    expect(top.get_by_role("button", name="Good")).to_be_hidden()

    # ...and the card counts as Good and moves on without a keypress.
    expect(page.get_by_text("Progress: 1 / 10")).to_be_visible()
    expect(page.locator('.deck-card[data-top="true"]').get_by_test_id("text-answer-input")).to_be_focused()

    judgements, grades = _wait_for_grades(app, before, 1, page)
    assert judgements[0]["verdict"] == "correct"
    assert judgements[0]["typed_answer"] == answer.lower()
    assert judgements[0]["model"] == "fake-judge"
    assert grades[0]["final_rating"] == "Good"
    assert grades[0]["judgement_id"] == judgements[0]["judgement_id"]


def test_wrong_answer_shows_answer_then_continues_as_again(app, authenticated_page: Page, default_deck: list[int]):
    page = authenticated_page
    before = len(_log_lines(app))
    page.goto("/practice/start?text=1")

    top = page.locator('.deck-card[data-top="true"]')
    card_id = top.get_attribute("data-card-id")
    box = top.get_by_test_id("text-answer-input")
    box.fill("no idea at all")
    box.press("Enter")

    expect(top.get_by_test_id("judge-verdict")).to_have_attribute("data-verdict", "incorrect")
    expect(top.locator('[data-face="answer"]')).to_be_visible()
    expect(top.get_by_role("button", name="Again")).to_be_hidden()
    # It waits for the learner: still on the same card after a moment.
    page.wait_for_timeout(1200)
    expect(page.locator('.deck-card[data-top="true"]')).to_have_attribute("data-card-id", card_id)

    page.keyboard.press("Enter")  # continue -> Again, the card is requeued
    expect(page.locator('.deck-card[data-top="true"]')).not_to_have_attribute("data-card-id", card_id)
    expect(page.get_by_text("Progress: 0 / 10")).to_be_visible()

    # Second card: wrong per the judge, but the learner overrides it with R.
    # Typing an "r" into the answer box must not trigger it.
    top = page.locator('.deck-card[data-top="true"]')
    box = top.get_by_test_id("text-answer-input")
    expect(box).to_be_focused()
    box.type("right or wrong")
    expect(box).to_have_value("right or wrong")
    box.press("Enter")
    expect(top.get_by_test_id("judge-verdict")).to_have_attribute("data-verdict", "incorrect")
    expect(top.get_by_role("button", name=re.compile("I was right"))).to_contain_text("R")
    page.keyboard.press("r")
    expect(page.get_by_text("Progress: 1 / 10")).to_be_visible()

    # Third card: the button works too.
    top = page.locator('.deck-card[data-top="true"]')
    top.get_by_test_id("text-answer-input").fill("something else")
    top.get_by_test_id("text-answer-input").press("Enter")
    expect(top.get_by_test_id("judge-verdict")).to_have_attribute("data-verdict", "incorrect")
    top.get_by_role("button", name=re.compile("I was right")).click()
    expect(page.get_by_text("Progress: 2 / 10")).to_be_visible()

    judgements, grades = _wait_for_grades(app, before, 3, page)
    assert [j["verdict"] for j in judgements] == ["incorrect"] * 3
    assert [g["final_rating"] for g in grades] == ["Again", "Good", "Good"]
    assert [g["judgement_id"] for g in grades] == [j["judgement_id"] for j in judgements]
    joined = {j["judgement_id"]: j for j in read_judgements(app.config["JUDGE_LOG_PATH"])}
    assert [joined[g["judgement_id"]]["overridden"] for g in grades] == [False, True, True]

    with app.app_context():
        modes = {m.review_id: m.mode for m in ReviewMode.query.all()}
        reviews = Review.query.filter(Review.card_id.in_(default_deck)).all()
        assert sorted(r.rating for r in reviews) == ["Again", "Good", "Good"]
        assert all(modes.get(r.id) == "text" for r in reviews)


def test_empty_answer_just_reveals(authenticated_page: Page, default_deck: list[int]):
    page = authenticated_page
    page.goto("/practice/start?text=1")
    top = page.locator('.deck-card[data-top="true"]')
    top.get_by_test_id("text-answer-input").press("Enter")

    expect(top.get_by_test_id("judge-verdict")).to_have_attribute("data-verdict", "skipped")
    expect(top.get_by_role("button", name=re.compile("I was right"))).to_have_count(0)
    page.keyboard.press("r")  # no override without a verdict
    expect(top.get_by_test_id("judge-verdict")).to_be_visible()
    page.keyboard.press("Enter")
    expect(page.get_by_text("Progress: 0 / 10")).to_be_visible()
    expect(page.locator('.deck-card[data-top="true"]').get_by_test_id("text-answer-input")).to_be_focused()


def test_plain_session_has_no_text_box(authenticated_page: Page, default_deck: list[int]):
    page = authenticated_page
    page.goto("/practice/start")
    expect(page.locator(".deck-card").first).to_be_visible()
    expect(page.get_by_test_id("text-answer-input")).to_have_count(0)


def test_judge_down_falls_back_to_grade_buttons(authenticated_page: Page, default_deck: list[int], monkeypatch):
    class Down(Judge):
        model_name = "down"

        def judge(self, **_kwargs):
            raise JudgeError("JEV returned HTTP 503")

    # The e2e server runs in this process, so patching reaches its requests.
    monkeypatch.setattr("src.routes.practice.get_judge", Down)
    page = authenticated_page
    page.goto("/practice/start?text=1")
    top = page.locator('.deck-card[data-top="true"]')
    top.get_by_test_id("text-answer-input").fill("anything")
    top.get_by_test_id("text-answer-input").press("Enter")

    expect(top.get_by_test_id("judge-verdict")).to_have_attribute("data-verdict", "error")
    expect(top.get_by_test_id("verdict-badge")).to_have_text(re.compile("grade this one yourself"))
    expect(top.get_by_role("button", name="Good")).to_be_visible()
    page.keyboard.press("3")
    expect(page.get_by_text("Progress: 1 / 10")).to_be_visible()


def test_wrong_verdict_buttons_are_big_on_mobile(authenticated_page: Page, default_deck: list[int]):
    page = authenticated_page
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto("/practice/start?text=1")
    top = page.locator('.deck-card[data-top="true"]')
    top.get_by_test_id("text-answer-input").fill("wrong answer")
    top.get_by_test_id("text-answer-input").press("Enter")
    expect(top.get_by_test_id("judge-verdict")).to_have_attribute("data-verdict", "incorrect")
    top.locator(".face-answer").evaluate("el => Promise.all(el.getAnimations().map(a => a.finished))")

    card = top.bounding_box()
    cont = top.get_by_role("button", name=re.compile("Continue")).bounding_box()
    right = top.get_by_role("button", name=re.compile("I was right")).bounding_box()
    for box in (cont, right):
        assert box["height"] >= 44
        assert box["x"] >= card["x"] and box["x"] + box["width"] <= card["x"] + card["width"]
    # Side by side, equal size.
    assert abs(cont["y"] - right["y"]) < 1
    assert abs(cont["width"] - right["width"]) < 1
    assert abs(cont["height"] - right["height"]) < 1
    # Key hints are hidden on phones, like the grade buttons'.
    expect(top.locator(".text-result .kbdhint").first).to_be_hidden()
