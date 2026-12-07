"""Apply one rating to one card: the FSRS update plus the ``Review`` log row.

Shared by the browser practice session (``/api/session/rate``) and the API-key
review endpoint (``/api/v1/review/<card_uuid>.json``) so both paths schedule
cards identically.
"""
from datetime import UTC, datetime

from fsrs import Card as FSRSCard

from src.extensions import db
from src.models import Review
from src.scheduling.fsrs_state import CardSchedulerState
from src.scheduling.scheduler import fsrs_scheduler


def apply_rating(card, user_id, rating, *, session_id=None, reviewed_at=None):
    """Grade ``card`` with ``rating`` (an ``fsrs.Rating``) and log a ``Review``.

    ``reviewed_at`` defaults to now; pass an aware datetime to replay a review
    that happened earlier (e.g. queued on an offline device). The caller commits.
    """
    reviewed_at = reviewed_at or datetime.now(UTC)

    if card.user_id is None:
        card.user_id = user_id

    card.last_reviewed = reviewed_at
    card.times_reviewed = (card.times_reviewed or 0) + 1
    card.last_rating = rating.name

    fsrs_card = FSRSCard(**CardSchedulerState.from_card(card).to_fsrs_kwargs())
    fsrs_card, _ = fsrs_scheduler.review_card(fsrs_card, rating, review_datetime=reviewed_at)
    CardSchedulerState.from_fsrs_card(fsrs_card).write_to(card)

    review = Review(
        user_id=user_id,
        card_id=card.id,
        session_id=session_id,
        rating=rating.name,
        reviewed_at=reviewed_at,
        stability=getattr(fsrs_card, 'stability', None),
        difficulty=getattr(fsrs_card, 'difficulty', None),
    )
    db.session.add(review)
    return review
