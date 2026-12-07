"""The FSRS scheduler singleton and practice-session statistics.

`fsrs_scheduler` is the single shared `fsrs.Scheduler` instance used to grade
reviews and compute next-due dates; import it (don't re-instantiate) so card
scheduling stays consistent across the app.
"""
from fsrs import Scheduler
from sqlalchemy import func

from src.extensions import db
from src.models import Review, SessionCardState
from src.utils import format_duration

fsrs_scheduler = Scheduler()


def calculate_session_stats(session):
    """
    Calculate statistics for a completed practice session.

    Returns a dict with:
        - total_cards: number of cards in the session
        - time_spent: formatted duration string
        - rating_counts: dict mapping rating -> count of Review rows in this session
    """
    total_cards = (db.session.query(SessionCardState)
                   .filter_by(session_id=session.id)
                   .count())

    rating_counts = {'Again': 0, 'Hard': 0, 'Good': 0, 'Easy': 0}
    results = (db.session.query(Review.rating, func.count(Review.id))
               .filter_by(session_id=session.id)
               .group_by(Review.rating)
               .all())
    for rating, count in results:
        if rating in rating_counts:
            rating_counts[rating] = count

    return {
        'total_cards': total_cards,
        'time_spent': format_duration(session.start_time, session.end_time),
        'rating_counts': rating_counts,
    }
