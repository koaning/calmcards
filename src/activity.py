"""Practice activity stats shown on the profile page (heatmap + weekly rating mix)."""
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func

from src.extensions import db
from src.models import PracticeSession, Review


def _as_date(value):
    """``func.date()`` returns an ISO string on SQLite; normalise it to a ``date``."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def build_activity_overview(user_id):
    """Return template context for the ~26-week activity heatmap and rating-mix chart."""
    today = datetime.now(UTC).date()
    # Go back ~26 weeks, starting from the most recent Monday
    days_since_monday = today.weekday()  # 0=Monday
    end_date = today
    start_date = end_date - timedelta(weeks=26) - timedelta(days=days_since_monday)

    since = datetime.combine(start_date, datetime.min.time()).replace(tzinfo=UTC)

    # Cards practiced per day come from the Review log, so ratings from every
    # client count (browser sessions, the LÖVE app, the API) and not just
    # browser PracticeSessions. A card rated more than once in a day counts once.
    card_rows = (
        db.session.query(
            func.date(Review.reviewed_at).label('day'),
            func.count(func.distinct(Review.card_id)).label('cards'),
        )
        .filter(Review.user_id == user_id, Review.reviewed_at >= since)
        .group_by('day')
        .all()
    )
    activity = {_as_date(day): cards for day, cards in card_rows}

    # Browser practice sessions per day, for the heatmap tooltip only
    session_rows = (
        db.session.query(
            func.date(PracticeSession.start_time).label('day'),
            func.count(PracticeSession.id).label('sessions'),
        )
        .filter(PracticeSession.user_id == user_id, PracticeSession.start_time >= since)
        .group_by('day')
        .all()
    )
    session_counts = {_as_date(day): count for day, count in session_rows}

    max_count = max(activity.values()) if activity else 0

    # Aggregate reviews by day and rating for the rating-distribution chart
    review_rows = (
        db.session.query(
            func.date(Review.reviewed_at).label('day'),
            Review.rating,
            func.count(Review.id).label('count'),
        )
        .filter(
            Review.user_id == user_id,
            Review.reviewed_at >= since,
        )
        .group_by('day', Review.rating)
        .all()
    )

    rating_keys = ('Again', 'Hard', 'Good', 'Easy')
    ratings_by_day = {}
    for day_str, rating, count in review_rows:
        bucket = ratings_by_day.setdefault(_as_date(day_str), {k: 0 for k in rating_keys})
        if rating in bucket:
            bucket[rating] = count

    # Build grid: list of weeks, each week is list of 7 day-cells
    weeks = []
    month_labels = []  # (column_index, month_name)
    current = start_date
    week = []
    col = 0
    prev_month = None
    while current <= end_date:
        if current.weekday() == 0 and week:
            weeks.append(week)
            week = []
            col += 1
        count = activity.get(current, 0)
        # Intensity level 0-4
        if count == 0:
            level = 0
        elif max_count > 0:
            ratio = count / max_count
            if ratio <= 0.25:
                level = 1
            elif ratio <= 0.5:
                level = 2
            elif ratio <= 0.75:
                level = 3
            else:
                level = 4
        else:
            level = 0

        week.append({
            'date': current.isoformat(),
            'count': count,
            'sessions': session_counts.get(current, 0),
            'level': level,
            'is_future': current > today,
        })

        # Track month labels
        if current.month != prev_month:
            month_labels.append((col, current.strftime('%b')))
            prev_month = current.month

        current += timedelta(days=1)

    if week:
        weeks.append(week)

    # Roll daily ratings up to weekly totals, one bar per heatmap column
    rating_weeks = []
    for w in weeks:
        bucket = {k: 0 for k in rating_keys}
        for day in w:
            day_date = datetime.fromisoformat(day['date']).date()
            day_ratings = ratings_by_day.get(day_date)
            if not day_ratings:
                continue
            for k in rating_keys:
                bucket[k] += day_ratings.get(k, 0)
        bucket['total'] = sum(bucket[k] for k in rating_keys)
        first_date = datetime.fromisoformat(w[0]['date']).date()
        last_date = datetime.fromisoformat(w[-1]['date']).date()
        bucket['range'] = f"{first_date.strftime('%b %-d')} – {last_date.strftime('%b %-d')}"
        rating_weeks.append(bucket)

    max_week_total = max((b['total'] for b in rating_weeks), default=0)

    return {
        'weeks': weeks,
        'month_labels': month_labels,
        'total_practiced': sum(activity.values()),
        'days_active': len(activity),
        'rating_weeks': rating_weeks,
        'max_week_total': max_week_total,
    }
