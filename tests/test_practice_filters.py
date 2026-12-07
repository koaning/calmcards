"""Tests for the new custom practice session filters (ratings, difficulty, last seen)."""
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

from src.models import Card, PracticeSession


def _make_card(db_session, user, **kwargs):
    card = Card(user_id=user.id, **kwargs)
    db_session.add(card)
    db_session.commit()
    return card

def _extract_token(redirect_location):
    return parse_qs(urlparse(redirect_location).query)['token'][0]

def _started_session(response):
    assert response.status_code == 302
    session = PracticeSession.query.filter_by(session_token=_extract_token(response.location)).first()
    assert session is not None
    return session

def test_filter_by_rating(app_context, logged_in_client, test_user, db_session):
    # Card 1: Rated 'Easy'
    _make_card(
        db_session, test_user,
        front='easy', back='b', last_rating='Easy', last_reviewed=datetime.now(UTC), next_due=datetime.now(UTC),
    )
    # Card 2: Rated 'Again'
    _make_card(
        db_session, test_user,
        front='again', back='b', last_rating='Again', last_reviewed=datetime.now(UTC), next_due=datetime.now(UTC),
    )

    # Request only 'Easy' cards
    response = logged_in_client.get('/practice/start?ratings=Easy&include_new=0')
    session = _started_session(response)
    assert session.total_cards == 1

    # Request both
    response = logged_in_client.get('/practice/start?ratings=Easy,Again')
    session = _started_session(response)
    assert session.total_cards == 2

def test_filter_by_difficulty(app_context, logged_in_client, test_user, db_session):
    # Card 1: Difficulty 3.0
    _make_card(db_session, test_user, front='d3', back='b', difficulty=3.0, last_reviewed=datetime.now(UTC), next_due=datetime.now(UTC))
    # Card 2: Difficulty 7.0
    _make_card(db_session, test_user, front='d7', back='b', difficulty=7.0, last_reviewed=datetime.now(UTC), next_due=datetime.now(UTC))

    # Filter for difficulty [1.0, 5.0]
    response = logged_in_client.get('/practice/start?min_difficulty=1.0&max_difficulty=5.0&include_new=0')
    session = _started_session(response)
    assert session.total_cards == 1

    # Filter for difficulty [6.0, 10.0]
    response = logged_in_client.get('/practice/start?min_difficulty=6.0&max_difficulty=10.0')
    session = _started_session(response)
    assert session.total_cards == 1

def test_filter_by_last_seen(app_context, logged_in_client, test_user, db_session):
    now = datetime.now(UTC)
    # Card 1: Seen 2 days ago
    _make_card(db_session, test_user, front='recent', back='b', last_reviewed=now - timedelta(days=2), next_due=now)
    # Card 2: Seen 10 days ago
    _make_card(db_session, test_user, front='old', back='b', last_reviewed=now - timedelta(days=10), next_due=now)

    # Filter for seen within last 5 days
    response = logged_in_client.get('/practice/start?last_seen_days=5')
    session = _started_session(response)
    assert session.total_cards == 1

def test_include_new_with_performance_filters(app_context, logged_in_client, test_user, db_session):
    # Card 1: Rated 'Easy' (matches filter)
    _make_card(
        db_session, test_user,
        front='easy', back='b', last_rating='Easy', last_reviewed=datetime.now(UTC), next_due=datetime.now(UTC),
    )
    # Card 2: New card (should be included because include_new=1 by default)
    _make_card(db_session, test_user, front='new', back='b', next_due=None)

    # Filter by rating, include new
    response = logged_in_client.get('/practice/start?ratings=Easy&include_new=1')
    session = _started_session(response)
    assert session.total_cards == 2

    # Filter by rating, exclude new
    response = logged_in_client.get('/practice/start?ratings=Easy&include_new=0')
    session = _started_session(response)
    assert session.total_cards == 1

def test_custom_session_includes_non_due_cards(app_context, logged_in_client, test_user, db_session):
    # Card 1: Due
    _make_card(db_session, test_user, front='due', back='b', next_due=datetime.now(UTC) - timedelta(days=1))
    # Card 2: Not due (due tomorrow)
    _make_card(db_session, test_user, front='not-due', back='b', next_due=datetime.now(UTC) + timedelta(days=1))

    # Request 5 cards (should get both, even though one isn't due)
    response = logged_in_client.get('/practice/start?custom_session=1&card_count=5')
    session = _started_session(response)
    assert session.total_cards == 2

def test_quick_start_not_triggered_with_filters(app_context, logged_in_client, test_user, db_session):
    # Card: Due
    _make_card(db_session, test_user, front='f', back='b', last_rating='Good', next_due=datetime.now(UTC) - timedelta(days=1))

    # 1. Plain quick start
    r1 = logged_in_client.get('/practice/start')
    token1 = _extract_token(r1.location)

    # 2. Start with rating filter - should NOT resume the quick start session
    r2 = logged_in_client.get('/practice/start?ratings=Good')
    token2 = _extract_token(r2.location)

    assert token1 != token2
