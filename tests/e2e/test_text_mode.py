"""Text mode: type the answer, see the judge's verdict, accept or override the grade.

The e2e server runs with ``JUDGE_PROVIDER=fake`` (see conftest), an offline
judge that string-matches, so nothing external is called.
"""
import json
import re
from pathlib import Path

from playwright.sync_api import Page, expect

from src.models import Review, ReviewMode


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


def test_type_answer_see_verdict_and_grade(app, authenticated_page: Page, default_deck: list[int]):
    page = authenticated_page
    before = len(_log_lines(app))
    page.goto("/practice/start?text=1")

    top = page.locator('.deck-card[data-top="true"]')
    front = top.locator('[data-face="prompt"]').inner_text().strip()
    answer = front.replace("front", "back")  # "Card 3 front" -> "Card 3 back"

    box = top.get_by_test_id("text-answer-input")
    expect(box).to_be_focused()
    # Space and digits go into the box, not to the flip/grade shortcuts.
    box.type(answer.lower())
    box.press("Enter")

    verdict = top.get_by_test_id("judge-verdict")
    expect(verdict).to_be_visible()
    expect(verdict).to_have_attribute("data-verdict", "correct")
    expect(top.get_by_test_id("verdict-badge")).to_have_text(re.compile(r"Correct · \d+% confident"))
    expect(top.get_by_test_id("typed-answer")).to_have_text(answer.lower())
    expect(top.locator('[data-face="answer"]')).to_have_text(answer)
    # "Good" is preselected; Enter accepts it.
    expect(top.locator('.grade-btn[data-suggested="true"]')).to_have_text(re.compile("Good"))
    page.keyboard.press("Enter")
    expect(page.get_by_text("Progress: 1 / 10")).to_be_visible()

    # Second card: a wrong answer preselects Again, but we override with Hard.
    top = page.locator('.deck-card[data-top="true"]')
    box = top.get_by_test_id("text-answer-input")
    expect(box).to_be_focused()
    box.fill("no idea at all")
    box.press("Enter")
    expect(top.get_by_test_id("judge-verdict")).to_have_attribute("data-verdict", "incorrect")
    expect(top.locator('.grade-btn[data-suggested="true"]')).to_have_text(re.compile("Again"))
    page.keyboard.press("2")
    expect(page.get_by_text("Progress: 2 / 10")).to_be_visible()

    def logged():
        lines = _log_lines(app)[before:]
        return [e for e in lines if e["event"] == "judgement"], [e for e in lines if e["event"] == "grade"]

    # The rating sync is fire-and-forget, so wait for both grade lines.
    for _ in range(50):
        judgements, grades = logged()
        if len(grades) == 2:
            break
        page.wait_for_timeout(100)
    assert [j["verdict"] for j in judgements] == ["correct", "incorrect"]
    assert [g["final_rating"] for g in grades] == ["Good", "Hard"]
    assert [g["judgement_id"] for g in grades] == [j["judgement_id"] for j in judgements]
    assert judgements[0]["typed_answer"] == answer.lower()
    assert judgements[0]["model"] == "fake-judge"

    with app.app_context():
        modes = {m.review_id: m.mode for m in ReviewMode.query.all()}
        reviews = Review.query.filter(Review.card_id.in_(default_deck)).all()
        assert sorted(r.rating for r in reviews) == ["Good", "Hard"]
        assert all(modes.get(r.id) == "text" for r in reviews)


def test_empty_answer_just_reveals(authenticated_page: Page, default_deck: list[int]):
    page = authenticated_page
    page.goto("/practice/start?text=1")
    top = page.locator('.deck-card[data-top="true"]')
    top.get_by_test_id("text-answer-input").press("Enter")

    expect(top.get_by_test_id("judge-verdict")).to_have_attribute("data-verdict", "skipped")
    expect(top.locator('.grade-btn[data-suggested="true"]')).to_have_text(re.compile("Again"))


def test_plain_session_has_no_text_box(authenticated_page: Page, default_deck: list[int]):
    page = authenticated_page
    page.goto("/practice/start")
    expect(page.locator(".deck-card").first).to_be_visible()
    expect(page.get_by_test_id("text-answer-input")).to_have_count(0)
