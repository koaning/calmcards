"""Headless interaction tests for the terminal review app."""

import asyncio

from textual.containers import VerticalScroll
from textual.widgets import Button, Markdown

from calmcards_cli.review_service import ReviewCard, ReviewOverview
from calmcards_cli.review_tui import (
    CalmCardsReviewApp,
    CompleteScreen,
    QuitScreen,
    ReviewScreen,
    SetupScreen,
    is_short_card,
    normalize_terminal_markdown,
)


class FakeReviewService:
    def __init__(self, cards=()):
        self.deck = list(cards)
        self.ratings = []
        self.card_requests = []

    def tags(self):
        return ["python", "terminal"]

    def overview(self, tag=None, *, include_new=True):
        due = len(self.deck)
        return ReviewOverview(due_total=due, new_total=1 if include_new and due else 0)

    def cards(self, **options):
        self.card_requests.append(options)
        return list(self.deck)

    def rate(self, card_uuid, rating):
        self.ratings.append((card_uuid, rating))


def _card(uuid="one", front="**Question**", back="`Answer`"):
    return ReviewCard(uuid, front, back, ("python",))


def run(coro):
    return asyncio.run(coro)


def test_markdown_normalization_preserves_markdown_and_code_but_removes_html_and_images():
    source = "# Title\n\n<b>bold</b> ![diagram](x.png)\n\n```html\n<div>code</div>\n```"
    normalized = normalize_terminal_markdown(source)

    assert normalized.startswith("# Title")
    assert "bold" in normalized
    assert "<b>" not in normalized
    assert "*[Image: diagram]*" in normalized
    assert "<div>code</div>" in normalized


def test_setup_empty_state_and_theme_toggle_at_narrow_and_wide_sizes():
    async def scenario(size):
        app = CalmCardsReviewApp(FakeReviewService())
        async with app.run_test(size=size) as pilot:
            await pilot.pause()
            assert isinstance(app.screen, SetupScreen)
            assert app.screen.query_one("#start", Button).disabled
            assert app.theme == "calm"
            await pilot.press("t")
            assert app.theme == "calm-night"
            await pilot.press("t")
            assert app.theme == "calm"

    for size in ((70, 22), (120, 40)):
        run(scenario(size))


def test_keyboard_review_flow_requeues_again_and_completes():
    async def scenario():
        service = FakeReviewService([_card()])
        app = CalmCardsReviewApp(service)
        async with app.run_test(size=(100, 32)) as pilot:
            app.screen.start_review()
            await pilot.pause()
            assert isinstance(app.screen, ReviewScreen)
            assert not app.screen.query_one("#answer", Markdown).visible

            await pilot.press("enter")
            assert app.screen.query_one("#answer", Markdown).visible
            await pilot.press("1")
            assert isinstance(app.screen, ReviewScreen)
            assert app.screen.current.card_uuid == "one"

            await pilot.press("space")
            await pilot.press("3")
            assert isinstance(app.screen, CompleteScreen)
            assert service.ratings == [("one", "Again"), ("one", "Good")]

    run(scenario())


def test_mouse_reveal_and_rating_complete_the_session():
    async def scenario():
        service = FakeReviewService([_card()])
        app = CalmCardsReviewApp(service)
        async with app.run_test(size=(100, 32)) as pilot:
            app.screen.start_review()
            await pilot.pause()
            await pilot.click("#reveal")
            await pilot.click("#rate-easy")
            assert isinstance(app.screen, CompleteScreen)
            assert service.ratings == [("one", "Easy")]

    run(scenario())


def test_arrow_keys_scroll_a_long_card_while_rating_controls_are_focused():
    async def scenario():
        long_answer = "\n\n".join(f"Paragraph {index}" for index in range(30))
        service = FakeReviewService([_card(back=long_answer)])
        app = CalmCardsReviewApp(service)
        async with app.run_test(size=(80, 24)) as pilot:
            app.screen.start_review()
            await pilot.pause()
            await pilot.press("enter")
            scroll = app.screen.query_one("#card-scroll", VerticalScroll)
            assert scroll.scroll_y == 0
            await pilot.press("down")
            assert scroll.scroll_y > 0

    run(scenario())


def test_quit_confirmation_keeps_or_leaves_an_active_session():
    async def scenario():
        app = CalmCardsReviewApp(FakeReviewService([_card()]))
        async with app.run_test(size=(100, 32)) as pilot:
            app.screen.start_review()
            await pilot.pause()
            await pilot.press("q")
            assert isinstance(app.screen, QuitScreen)
            await pilot.press("escape")
            assert isinstance(app.screen, ReviewScreen)
            await pilot.press("q")
            await pilot.click("#leave")
            await pilot.pause()
            assert not app.is_running

    run(scenario())


def test_setup_keyboard_flips_decks_and_sets_length_and_new_cards():
    async def scenario():
        service = FakeReviewService([_card()])
        app = CalmCardsReviewApp(service)
        async with app.run_test(size=(100, 32)) as pilot:
            await pilot.pause()
            assert isinstance(app.screen, SetupScreen)
            await pilot.press("right")
            assert app.screen.selected_tag() == "python"
            await pilot.press("right", "right")
            assert app.screen.selected_tag() is None  # wraps around
            await pilot.press("left")
            assert app.screen.selected_tag() == "terminal"
            await pilot.press("l", "l", "l")
            assert app.screen.session_size == 10
            await pilot.press("n")
            assert app.screen.include_new is False
            await pilot.press("enter")
            await pilot.pause()
            assert isinstance(app.screen, ReviewScreen)
            assert service.card_requests == [{"tag": "terminal", "limit": 10, "include_new": False}]

    run(scenario())


def test_setup_mouse_controls_choose_length_and_start():
    async def scenario():
        service = FakeReviewService([_card()])
        app = CalmCardsReviewApp(service)
        async with app.run_test(size=(100, 32)) as pilot:
            await pilot.pause()
            await pilot.click("#deck-next")
            assert app.screen.selected_tag() == "python"
            await pilot.click("#deck-prev")
            await pilot.click(".size-choice", offset=(1, 0))
            await pilot.click("#new-skip")
            await pilot.click("#start")
            await pilot.pause()
            assert isinstance(app.screen, ReviewScreen)
            assert service.card_requests == [{"tag": None, "limit": 5, "include_new": False}]

    run(scenario())


def test_short_vocab_cards_are_centered_but_structured_cards_are_not():
    assert is_short_card("grandson")
    assert is_short_card("el **nieto**")
    assert not is_short_card("```python\nprint(1)\n```")
    assert not is_short_card("- one\n- two")
    assert not is_short_card("word " * 50)
