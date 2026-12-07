"""Full-screen terminal reviewer for CalmCards."""

from __future__ import annotations

import re
from collections import Counter, deque
from dataclasses import dataclass
from datetime import date
from time import monotonic

import bleach
from textual import on
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Center, Horizontal, Vertical, VerticalScroll
from textual.content import Content
from textual.events import Click
from textual.markup import escape
from textual.reactive import reactive
from textual.screen import ModalScreen, Screen
from textual.theme import Theme
from textual.widget import Widget
from textual.widgets import Button, Markdown, Static

from calmcards_cli.review_service import ReviewCard, ReviewCardUnavailableError, ReviewService

SESSION_SIZES = (5, 10, 20, 50)
DEFAULT_SESSION_SIZE = 20
RATINGS = ("Again", "Hard", "Good", "Easy")

_IMAGE = re.compile(r"!\[([^\]]*)\]\([^)]*\)")
_GEOJSON = re.compile(
    r"<geojson\b[^>]*>.*?</geojson\s*>"
    r"|<div\b[^>]*\bclass=[\"']geojson-map[\"'][^>]*>\s*</div>",
    re.DOTALL | re.IGNORECASE,
)
_PROTECTED = re.compile(r"(```[\s\S]*?```|~~~[\s\S]*?~~~|`[^`\n]+`)")


def normalize_terminal_markdown(source):
    """Keep useful Markdown while removing HTML the terminal cannot render."""
    source = _IMAGE.sub(
        lambda match: f"*[Image: {match.group(1).strip()}]*" if match.group(1).strip() else "*[Image]*",
        source or "",
    )
    # Maps (<geojson> cards) can't be drawn in a terminal; hide the raw JSON.
    source = _GEOJSON.sub("*[Map]*", source)
    protected = []

    def protect(match):
        protected.append(match.group(0))
        return f"CALMCARDSPROTECTED{len(protected) - 1}TOKEN"

    source = _PROTECTED.sub(protect, source)
    source = bleach.clean(source, tags=[], attributes={}, strip=True)
    for index, value in enumerate(protected):
        source = source.replace(f"CALMCARDSPROTECTED{index}TOKEN", value)
    return source.strip()


# Themes ---------------------------------------------------------------------
#
# Every screen is drawn as an index card: paper, ink, a red header line and a
# blue pen for highlights. Cards are background fills rather than box-drawing
# borders, because vertical line characters break up in many terminal fonts
# while background colour always renders as a solid block.
#
# "calm" uses ANSI colours for ink and the table, and a yellow card that also
# renders correctly on 256-colour terminals, so it needs no truecolor support
# over SSH. "calm-night" is a cream card for truecolor terminals.

# Index-card yellow. Exact on truecolor terminals; plain 256-colour SSH
# sessions map it to xterm colour 230 (#ffffd7), which looks the same.
# The edges of the cards underneath are slightly darker yellows (xterm 187
# and 144), so the stack reads as more of the same cards.
CARD_YELLOW = "#fdfdc5"
CARD_EDGE_1 = "#d7d7af"
CARD_EDGE_2 = "#afaf87"

_ANSI_UI = {
    "border": "ansi_blue",
    "border-blurred": "ansi_bright_black",
    "scrollbar": "ansi_bright_black",
    "scrollbar-hover": "ansi_black",
    "scrollbar-active": "ansi_black",
    "scrollbar-background": CARD_YELLOW,
    "scrollbar-background-hover": CARD_YELLOW,
    "scrollbar-background-active": CARD_YELLOW,
    "scrollbar-corner-color": CARD_YELLOW,
    "footer-background": "ansi_default",
    "ansi-background": "ansi_default",
    "ansi-foreground": "ansi_default",
    "block-hover-background": CARD_YELLOW,
}


def _card_variables(paper, ink, muted, pen, red, edge_1, edge_2, code_bg, code_ink):
    headings = {f"markdown-h{level}-color": ink for level in range(1, 7)}
    headings |= {f"markdown-h{level}-background": paper for level in range(1, 7)}
    return {
        "calm-paper": paper,
        "calm-ink": ink,
        "calm-muted": muted,
        "calm-pen": pen,
        "calm-red": red,
        "calm-edge-1": edge_1,
        "calm-edge-2": edge_2,
        "calm-code-bg": code_bg,
        "calm-code-ink": code_ink,
        "block-cursor-foreground": pen,
        "block-cursor-background": paper,
        "block-cursor-text-style": "bold",
        "block-cursor-blurred-foreground": pen,
        "block-cursor-blurred-background": paper,
        "block-cursor-blurred-text-style": "bold",
        **headings,
    }


CALM = Theme(
    name="calm",
    ansi=True,
    primary="ansi_blue",
    secondary="ansi_blue",
    accent="ansi_blue",
    warning="ansi_yellow",
    error="ansi_red",
    success="ansi_green",
    foreground="ansi_default",
    background="ansi_default",
    surface="ansi_default",
    panel="ansi_default",
    boost="ansi_default",
    dark=True,
    variables={
        **_ANSI_UI,
        **_card_variables(
            paper=CARD_YELLOW,
            ink="ansi_black",
            muted="ansi_bright_black",
            pen="ansi_blue",
            red="ansi_red",
            edge_1=CARD_EDGE_1,
            edge_2=CARD_EDGE_2,
            code_bg="ansi_black",
            code_ink="ansi_bright_white",
        ),
        "calm-again": "ansi_red",
        "calm-hard": "ansi_yellow",
        "calm-good": "ansi_green",
        "calm-easy": "ansi_blue",
    },
)

CALM_NIGHT = Theme(
    name="calm-night",
    primary="#1d4ed8",
    secondary="#1d4ed8",
    accent="#1d4ed8",
    warning="#fbbf24",
    error="#f87171",
    success="#4ade80",
    foreground="#e7e5e4",
    background="#1c1917",
    surface="#1c1917",
    panel="#292524",
    boost="#292524",
    dark=True,
    variables={
        **_card_variables(
            paper="#faf7f0",
            ink="#1c1917",
            muted="#78716c",
            pen="#1d4ed8",
            red="#dc2626",
            edge_1="#d6d3d1",
            edge_2="#a8a29e",
            code_bg="#292524",
            code_ink="#f5f5f4",
        ),
        "calm-again": "#f87171",
        "calm-hard": "#fbbf24",
        "calm-good": "#4ade80",
        "calm-easy": "#60a5fa",
        "scrollbar": "#a8a29e",
        "scrollbar-hover": "#78716c",
        "scrollbar-active": "#1c1917",
        "scrollbar-background": "#faf7f0",
        "scrollbar-background-hover": "#faf7f0",
        "scrollbar-background-active": "#faf7f0",
        "scrollbar-corner-color": "#faf7f0",
        "block-hover-background": "#faf7f0",
    },
)

THEMES = (CALM.name, CALM_NIGHT.name)


# Layout helpers -------------------------------------------------------------

CARD_WIDTH = 58
CARD_MAX_WIDTH = 78
CARD_PADDING = 8  # 4 cells of paper on either side of the text

_STRUCTURED = re.compile(r"^\s*(```|~~~|[-*+] |\d+[.)] |#|>|\|)", re.MULTILINE)
_MARKUP = re.compile(r"(\*\*|__|`|\*|_)")


def is_short_card(text):
    """True for plain, short sides like `grandson` / `el nieto`."""
    lines = [line for line in text.splitlines() if line.strip()]
    return len(lines) <= 3 and len(text) <= 160 and not _STRUCTURED.search(text)


def card_width(*sides):
    """Index-card width: a fixed card for most content, wider for long lines."""
    longest = 0
    for side in sides:
        for line in side.splitlines():
            # Lists and code blocks get a 2-cell gutter in the terminal.
            longest = max(longest, len(_MARKUP.sub("", line.rstrip())) + 2)
    return max(CARD_WIDTH, min(CARD_MAX_WIDTH, longest + CARD_PADDING))


def key_hints(*pairs):
    """Render `key label` pairs as a single dim footer line."""
    return Content.from_markup("   ".join(f"[bold]{key}[/bold] [dim]{label}[/dim]" for key, label in pairs))


def rating_label(index, rating):
    return Content.from_markup(f"[bold reverse $calm-{rating.lower()}] {index} [/] [$calm-{rating.lower()}]{rating}[/]")


@dataclass(frozen=True)
class ReviewSummary:
    elapsed_seconds: float
    completed: int
    ratings: Counter


class CardHeader(Vertical):
    """The top of an index card: a label, a note on the right, a red line."""

    def __init__(self, label="", note="", *, label_id=None, note_id=None):
        super().__init__(classes="card-header")
        self._label, self._note = label, note
        self._label_id, self._note_id = label_id, note_id

    def compose(self) -> ComposeResult:
        with Horizontal(classes="card-header-row"):
            yield Static(self._label, id=self._label_id, classes="card-label")
            yield Static(self._note, id=self._note_id, classes="card-note")
        yield Static("─" * 200, classes="card-rule")


class CardEdges(Widget):
    """The edges of the cards still waiting under the current one.

    Drawn with upper half blocks on a single row each, so they stay solid
    even in terminals that leave gaps between lines.
    """

    DEFAULT_CSS = "CardEdges { height: 2; width: 100%; }"

    depth = reactive(2)

    def render(self):
        width = self.size.width
        rows = []
        for level in (1, 2):
            inset = 2 * level
            if self.depth >= level and width > 2 * inset:
                bar = "▀" * (width - 2 * inset)
                rows.append(f"{' ' * inset}[$calm-edge-{level}]{bar}[/]")
            else:
                rows.append("")
        return Content.from_markup("\n".join(rows))


class Choice(Static):
    """A clickable inline option, e.g. one of the session sizes."""

    def __init__(self, label, value, **kwargs):
        super().__init__(label, **kwargs)
        self.value = value

    def on_click(self, event: Click):
        event.stop()
        self.screen.choice_clicked(self)


class QuitScreen(ModalScreen[bool]):
    """Confirm leaving an unfinished review queue."""

    BINDINGS = [
        Binding("escape", "stay", "Keep reviewing"),
        Binding("left,right", "app.focus_next", show=False),
    ]

    def compose(self) -> ComposeResult:
        with Vertical(id="quit-dialog", classes="card"):
            yield CardHeader("LEAVE SESSION?")
            yield Static(
                "Your ratings are already saved. Unfinished cards come back next time.",
                classes="dialog-body",
            )
            with Horizontal(classes="dialog-actions"):
                yield Button("Keep reviewing", id="stay", compact=True, classes="action -primary")
                yield Button("Leave", id="leave", compact=True, classes="action")

    def on_mount(self):
        self.query_one("#stay", Button).focus()

    @on(Button.Pressed, "#stay")
    def keep_reviewing(self):
        self.dismiss(False)

    @on(Button.Pressed, "#leave")
    def leave(self):
        self.dismiss(True)

    def action_stay(self):
        self.dismiss(False)


MAX_DOTS = 9


class SetupScreen(Screen):
    """The landing card: flip through decks like flashcards, then start."""

    BINDINGS = [
        Binding("left", "deck(-1)", "Previous deck", show=False),
        Binding("right", "deck(1)", "Next deck", show=False),
        Binding("up", "deck(-1)", "Previous deck", show=False),
        Binding("down", "deck(1)", "Next deck", show=False),
        Binding("l", "size(1)", "Length", show=False),
        Binding("n", "toggle_new", "New cards", show=False),
        Binding("enter,s", "start", "Start", show=False),
    ]

    def __init__(self):
        super().__init__()
        self.overview = None
        self.size_index = SESSION_SIZES.index(DEFAULT_SESSION_SIZE)
        self.include_new = True
        self.decks = [None]
        self.deck_index = 0

    @property
    def tag(self):
        return self.decks[self.deck_index]

    def compose(self) -> ComposeResult:
        self.decks = [None, *self.app.review_service.tags()]
        with Center(id="stage"), Vertical(id="table"):
            with Vertical(id="setup-card", classes="card"):
                yield CardHeader(
                    Content.from_markup("[bold $calm-red]calm[/][bold]cards[/]"),
                    f"{date.today():%a} {date.today().day} {date.today():%b}",
                )
                with Vertical(id="deck-body"):
                    with Horizontal(id="deck-row"):
                        yield Choice("‹", -1, id="deck-prev", classes="deck-arrow")
                        yield Static("", id="deck-name")
                        yield Choice("›", 1, id="deck-next", classes="deck-arrow")
                    yield Static("", id="ready-count")
                    yield Static("", id="ready-detail")
            yield CardEdges(id="setup-edges")
            yield Static("", id="deck-dots")
            with Center(id="setup-options"), Horizontal(id="options-row"):
                yield Static("length", classes="option-label")
                for size in SESSION_SIZES:
                    yield Choice(f" {size} ", size, classes="choice size-choice")
                yield Static("new", classes="option-label -spaced")
                yield Choice(" on ", True, id="new-include", classes="choice new-choice")
                yield Choice(" off ", False, id="new-skip", classes="choice new-choice")
            with Center(id="start-row"):
                yield Button("", id="start", compact=True, classes="action")
        yield Static(
            key_hints(("←→", "deck"), ("l", "length"), ("n", "new"), ("⏎", "start"), ("t", "theme"), ("q", "quit")),
            classes="key-hints",
        )

    def on_mount(self):
        self.render_choices()
        self.refresh_overview()

    @property
    def session_size(self):
        return SESSION_SIZES[self.size_index]

    def selected_tag(self):
        return self.tag

    def render_choices(self):
        for choice in self.query(".size-choice").results(Choice):
            choice.set_class(choice.value == self.session_size, "-selected")
        for choice in self.query(".new-choice").results(Choice):
            choice.set_class(choice.value == self.include_new, "-selected")
        size = self.session_size
        if self.overview is not None and 0 < self.overview.total < size:
            size = self.overview.total
        noun = "card" if size == 1 else "cards"
        self.query_one("#start", Button).label = Content.from_markup(f"[bold reverse $calm-easy] ⏎ [/] start {size} {noun}")

    def render_deck(self):
        name = "All cards" if self.tag is None else self.tag
        self.query_one("#deck-name", Static).update(Content.from_markup(f"[bold]{escape(name)}[/]"))
        count = len(self.decks)
        for arrow in self.query(".deck-arrow"):
            arrow.visible = count > 1
        if count <= 1:
            dots = ""
        elif count <= MAX_DOTS:
            dots = " ".join("[$calm-easy]●[/]" if index == self.deck_index else "[dim]○[/]" for index in range(count))
        else:
            dots = f"[dim]{self.deck_index + 1} / {count}[/]"
        self.query_one("#deck-dots", Static).update(Content.from_markup(dots))

    def refresh_overview(self):
        self.render_deck()
        try:
            self.overview = self.app.review_service.overview(self.tag, include_new=self.include_new)
        except Exception as exc:
            self.notify(f"Could not read cards: {exc}", severity="error")
            self.query_one("#start", Button).disabled = True
            return

        total = self.overview.total
        noun = "card" if total == 1 else "cards"
        self.query_one("#ready-count", Static).update(
            Content.from_markup(f"[bold $calm-pen]{total}[/] {noun} ready")
            if total
            else Content.from_markup("[$calm-muted]nothing to review[/]")
        )
        detail = f"{self.overview.due_total} due · {self.overview.new_total} new"
        if not self.include_new:
            detail = f"{self.overview.due_total} due · new cards off"
        self.query_one("#ready-detail", Static).update(detail)
        self.query_one("#setup-edges", CardEdges).depth = min(2, max(0, total - 1))
        self.query_one("#start", Button).disabled = total == 0
        self.render_choices()

    def choice_clicked(self, choice):
        if choice.has_class("deck-arrow"):
            self.action_deck(choice.value)
        elif choice.has_class("new-choice"):
            if choice.value != self.include_new:
                self.action_toggle_new()
        else:
            self.size_index = SESSION_SIZES.index(choice.value)
            self.render_choices()

    def action_deck(self, step):
        if len(self.decks) > 1:
            self.deck_index = (self.deck_index + step) % len(self.decks)
            self.refresh_overview()

    def action_size(self, step):
        self.size_index = (self.size_index + step) % len(SESSION_SIZES)
        self.render_choices()

    def action_toggle_new(self):
        self.include_new = not self.include_new
        self.refresh_overview()

    def action_start(self):
        self.start_review()

    @on(Button.Pressed, "#start")
    def start_review(self):
        if self.overview is not None and self.overview.total == 0:
            self.notify("No cards are ready for those filters.", severity="warning")
            return
        try:
            cards = self.app.review_service.cards(tag=self.tag, limit=self.session_size, include_new=self.include_new)
        except Exception as exc:
            self.notify(f"Could not start review: {exc}", severity="error")
            return
        if not cards:
            self.notify("No cards are ready for those filters.", severity="warning")
            self.refresh_overview()
            return
        self.app.begin_review(cards, tag=self.tag)


REVEAL_HINTS = (("space", "reveal"), ("↑↓", "scroll"), ("t", "theme"), ("q", "quit"))
RATE_HINTS = (("1-4", "rate"), ("⏎", "good"), ("↑↓", "scroll"), ("t", "theme"), ("q", "quit"))

# Rows used by everything except the card body: card header (3), card
# padding (2), card edges (2), actions (3), key hints (2), screen margin (2).
REVIEW_CHROME_ROWS = 14


class ReviewScreen(Screen):
    """One index card at a time: read the front, reveal the back, rate."""

    BINDINGS = [
        Binding("1", "rate('Again')", "Again", show=False),
        Binding("2", "rate('Hard')", "Hard", show=False),
        Binding("3", "rate('Good')", "Good", show=False),
        Binding("4", "rate('Easy')", "Easy", show=False),
    ]

    def __init__(self, cards, *, tag=None):
        super().__init__()
        self.queue = deque(cards)
        self.current: ReviewCard | None = None
        self.tag = tag
        self.initial_total = len(cards)
        self.completed = 0
        self.rating_counts = Counter()
        self.started_at = monotonic()
        self.revealed = False

    @property
    def has_unfinished_cards(self):
        return self.current is not None or bool(self.queue)

    def compose(self) -> ComposeResult:
        with Center(id="stage"), Vertical(id="table"):
            with Vertical(id="review-card", classes="card"):
                yield CardHeader(label_id="card-tags", note_id="review-status")
                with VerticalScroll(id="card-scroll"), Vertical(id="card-panel"):
                    yield Markdown("", id="question", open_links=False)
                    yield Static("", id="divider")
                    yield Markdown("", id="answer", open_links=False)
            yield CardEdges(id="review-edges")
            with Center(id="review-actions"):
                yield Button(
                    Content.from_markup("[bold reverse $calm-easy] space [/] show answer"),
                    id="reveal",
                    compact=True,
                    classes="action",
                )
                with Horizontal(id="rating-buttons"):
                    for index, rating in enumerate(RATINGS, start=1):
                        yield Button(
                            rating_label(index, rating),
                            id=f"rate-{rating.lower()}",
                            compact=True,
                            classes="action rating",
                        )
        yield Static(key_hints(*REVEAL_HINTS), id="review-hints", classes="key-hints")

    def on_mount(self):
        self.next_card()

    def on_resize(self, event):
        self._fit_card_height()

    def _fit_card_height(self):
        available = max(5, self.size.height - REVIEW_CHROME_ROWS)
        self.query_one("#card-scroll").styles.max_height = available

    def _show_answer(self, shown):
        # Short cards keep the answer's space reserved so the question does
        # not jump when it is revealed; long cards collapse it so they can
        # scroll naturally.
        reserve = self.query_one("#answer").has_class("-centered")
        for widget_id in ("#divider", "#answer"):
            widget = self.query_one(widget_id)
            widget.display = shown or reserve
            widget.visible = shown
        self.query_one("#rating-buttons").display = shown
        self.query_one("#reveal").display = not shown
        self.query_one("#review-hints", Static).update(key_hints(*(RATE_HINTS if shown else REVEAL_HINTS)))

    def next_card(self):
        if not self.queue:
            self.current = None
            summary = ReviewSummary(
                elapsed_seconds=monotonic() - self.started_at,
                completed=self.completed,
                ratings=self.rating_counts.copy(),
            )
            self.app.finish_review(summary)
            return

        self.current = self.queue.popleft()
        self.revealed = False
        front = normalize_terminal_markdown(self.current.front)
        back = normalize_terminal_markdown(self.current.back)
        # Short vocab-style cards read best centered, like a physical card.
        # Anything with structure (code, lists, tables) stays left-aligned.
        centered = is_short_card(front) and is_short_card(back)
        for widget_id, text in (("#question", front), ("#answer", back)):
            widget = self.query_one(widget_id, Markdown)
            widget.set_class(centered, "-centered")
            widget.update(text)
        self.query_one("#review-card").styles.width = card_width(front, back)
        divider = self.query_one("#divider", Static)
        divider.set_class(centered, "-centered")
        divider.update("· · ·" if centered else "┄" * 200)
        tags = " · ".join(self.current.tags).upper() or "UNTAGGED"
        self.query_one("#card-tags", Static).update(tags)
        self._show_answer(False)
        self._fit_card_height()
        self.query_one("#card-scroll", VerticalScroll).scroll_home(animate=False)
        self.query_one("#reveal", Button).focus()
        self.refresh_progress()

    def refresh_progress(self):
        position = min(self.completed + 1, self.initial_total)
        self.query_one("#review-status", Static).update(f"{position} of {self.initial_total}")
        waiting = len(self.queue)
        self.query_one("#review-edges", CardEdges).depth = min(2, waiting)

    def reveal(self):
        if self.revealed or self.current is None:
            return
        self.revealed = True
        self._show_answer(True)
        self.query_one("#rate-good", Button).focus()

    def rate(self, rating):
        if not self.revealed or self.current is None:
            return
        card = self.current
        try:
            self.app.review_service.rate(card.card_uuid, rating)
        except ReviewCardUnavailableError as exc:
            self.notify(str(exc), severity="warning")
            self.current = None
            self.completed += 1
            self.next_card()
            return
        except Exception as exc:
            self.notify(f"Rating was not saved: {exc}", severity="error", timeout=6)
            return

        self.rating_counts[rating] += 1
        self.current = None
        if rating == "Again":
            self.queue.append(card)
        else:
            self.completed += 1
        self.next_card()

    def on_key(self, event):
        if event.key in {"enter", "space"} and not self.revealed:
            event.prevent_default()
            event.stop()
            self.reveal()
        elif event.key in {"up", "down"}:
            event.prevent_default()
            event.stop()
            distance = -3 if event.key == "up" else 3
            self.query_one("#card-scroll", VerticalScroll).scroll_relative(y=distance, animate=False)
        elif event.key in {"left", "right"} and self.revealed:
            event.prevent_default()
            event.stop()
            if event.key == "left":
                self.focus_previous(".rating")
            else:
                self.focus_next(".rating")

    @on(Button.Pressed, "#reveal")
    def reveal_pressed(self):
        self.reveal()

    @on(Button.Pressed, ".rating")
    def rating_pressed(self, event):
        self.rate(event.button.id.removeprefix("rate-").capitalize())

    def action_rate(self, rating):
        self.rate(rating)


class CompleteScreen(Screen):
    """The last card of the session: a quiet summary."""

    def __init__(self, summary):
        super().__init__()
        self.summary = summary

    def compose(self) -> ComposeResult:
        minutes, seconds = divmod(round(self.summary.elapsed_seconds), 60)
        duration = f"{minutes}m {seconds:02d}s" if minutes else f"{seconds}s"
        noun = "card" if self.summary.completed == 1 else "cards"
        ratings = "   ".join(f"[$calm-{rating.lower()}]●[/] {rating} [bold]{self.summary.ratings[rating]}[/]" for rating in RATINGS)
        with Center(id="stage"), Vertical(id="table"):
            with Vertical(id="complete-card", classes="card"):
                yield CardHeader("SESSION COMPLETE", f"{self.summary.completed} {noun} · {duration}")
                yield Static(Content.from_markup("[bold $calm-pen]✓[/]  [bold]All caught up[/]"), id="complete-title")
                yield Static(
                    f"{self.summary.completed} {noun} reviewed in {duration}",
                    id="complete-subtitle",
                )
                yield Static(Content.from_markup(ratings), id="rating-summary")
                with Horizontal(classes="complete-actions"):
                    yield Button(" ⏎  Review more ", id="review-more", compact=True, classes="action")
                    yield Button("Exit", id="exit", compact=True, classes="action")
            yield CardEdges(id="complete-edges")
        yield Static(key_hints(("⏎", "review more"), ("t", "theme"), ("q", "quit")), classes="key-hints")

    def on_mount(self):
        self.query_one("#complete-edges", CardEdges).depth = 0
        self.query_one("#review-more", Button).focus()

    @on(Button.Pressed, "#review-more")
    def review_more(self):
        self.app.show_setup()

    @on(Button.Pressed, "#exit")
    def exit_app(self):
        self.app.exit()


class CalmCardsReviewApp(App[None]):
    """The CalmCards terminal application."""

    TITLE = "CalmCards"
    CSS_PATH = "review.tcss"
    HORIZONTAL_BREAKPOINTS = [(0, "-compact"), (90, "-wide")]
    VERTICAL_BREAKPOINTS = [(0, "-short"), (23, "-tall")]
    BINDINGS = [
        Binding("t", "toggle_theme", "Theme", priority=True),
        Binding("q", "request_quit", "Quit", priority=True),
        Binding("escape", "request_quit", "Quit", priority=True),
    ]

    def __init__(self, review_service):
        super().__init__()
        self.review_service = review_service
        self.register_theme(CALM)
        self.register_theme(CALM_NIGHT)
        self.theme = CALM.name

    async def on_mount(self):
        await self.push_screen(SetupScreen())

    def begin_review(self, cards, *, tag=None):
        self.switch_screen(ReviewScreen(cards, tag=tag))

    def finish_review(self, summary):
        self.switch_screen(CompleteScreen(summary))

    def show_setup(self):
        self.switch_screen(SetupScreen())

    def action_toggle_theme(self):
        self.theme = THEMES[(THEMES.index(self.theme) + 1) % len(THEMES)] if self.theme in THEMES else CALM.name

    def action_request_quit(self):
        if isinstance(self.screen, QuitScreen):
            self.screen.dismiss(False)
            return
        if isinstance(self.screen, ReviewScreen) and self.screen.has_unfinished_cards:
            self.push_screen(QuitScreen(), self._finish_quit)
        else:
            self.exit()

    def _finish_quit(self, should_quit):
        if should_quit:
            self.exit()

    @on(Markdown.LinkClicked)
    def link_clicked(self, event):
        event.prevent_default()
        self.notify(f"Link: {event.href}", title="Links do not open over SSH")


def run_review_tui(user_id):
    CalmCardsReviewApp(ReviewService(user_id)).run()
