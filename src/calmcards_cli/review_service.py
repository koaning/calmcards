"""Database boundary for the terminal review experience."""

from dataclasses import dataclass

from fsrs import Rating

from src.extensions import db
from src.models import Card, Tag
from src.scheduling.due import select_due_cards
from src.scheduling.review import apply_rating


class ReviewCardUnavailableError(LookupError):
    """Raised when a queued card was removed by another client."""


@dataclass(frozen=True)
class ReviewCard:
    card_uuid: str
    front: str
    back: str
    tags: tuple[str, ...]


@dataclass(frozen=True)
class ReviewOverview:
    due_total: int
    new_total: int

    @property
    def total(self):
        return self.due_total + self.new_total


class ReviewService:
    """Read and rate review cards for one local CalmCards owner."""

    def __init__(self, user_id):
        self.user_id = user_id

    def tags(self):
        rows = (
            db.session.query(Tag.name)
            .filter(Tag.user_id == self.user_id, Tag.cards.any())
            .order_by(Tag.name)
            .all()
        )
        return [row.name for row in rows]

    def overview(self, tag=None, *, include_new=True):
        selection = select_due_cards(
            self.user_id,
            limit=1,
            tag_names=[tag] if tag else [],
            include_new=include_new,
        )
        return ReviewOverview(selection.due_total, selection.new_total)

    def cards(self, *, tag=None, limit=20, include_new=True):
        selection = select_due_cards(
            self.user_id,
            limit=limit,
            tag_names=[tag] if tag else [],
            include_new=include_new,
        )
        return [
            ReviewCard(
                card_uuid=card.card_uuid,
                front=card.front,
                back=card.back,
                tags=tuple(sorted(tag.name for tag in card.tags)),
            )
            for card in selection.cards
        ]

    def rate(self, card_uuid, rating_name):
        card = Card.query.filter_by(user_id=self.user_id, card_uuid=card_uuid).first()
        if card is None:
            raise ReviewCardUnavailableError("This card was removed by another client.")

        try:
            apply_rating(card, self.user_id, Rating[rating_name])
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise
