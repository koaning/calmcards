"""Profile activity heatmap counts reviews from every client, not just browser sessions."""
from datetime import UTC, datetime, timedelta

from src.activity import build_activity_overview
from src.api_keys import create_api_key
from src.models import PracticeSession, Review


def _day(overview, day):
    return next(d for week in overview['weeks'] for d in week if d['date'] == day.isoformat())


def test_api_reviews_show_up_in_heatmap(client, test_user, test_cards, db_session):
    _, key = create_api_key(test_user, 'LÖVE')
    db_session.commit()
    headers = {'Authorization': f'Bearer {key}'}

    for card in test_cards[:3]:
        response = client.post(f'/api/v1/review/{card.card_uuid}.json', json={'rating': 'Good'}, headers=headers)
        assert response.status_code == 200

    overview = build_activity_overview(test_user.id)
    today = _day(overview, datetime.now(UTC).date())

    assert today['count'] == 3
    assert today['sessions'] == 0
    assert today['level'] > 0
    assert overview['total_practiced'] == 3
    assert overview['days_active'] == 1


def test_card_rated_twice_in_a_day_counts_once(test_user, test_cards, db_session):
    now = datetime.now(UTC)
    card = test_cards[0]
    for rating, offset in (('Again', 0), ('Good', 5)):
        db_session.add(Review(
            user_id=test_user.id, card_id=card.id, rating=rating,
            reviewed_at=now.replace(hour=12, minute=0) + timedelta(minutes=offset),
        ))
    db_session.commit()

    overview = build_activity_overview(test_user.id)

    assert _day(overview, now.date())['count'] == 1
    assert overview['rating_weeks'][-1]['total'] == 2


def test_browser_sessions_still_counted_in_tooltip(test_user, test_cards, db_session):
    now = datetime.now(UTC)
    yesterday = now - timedelta(days=1)
    db_session.add(PracticeSession(
        user_id=test_user.id, start_time=yesterday, total_cards=2, cards_completed=2, session_token='s1',
    ))
    for card in test_cards[:2]:
        db_session.add(Review(user_id=test_user.id, card_id=card.id, rating='Good', reviewed_at=yesterday))
    db_session.commit()

    overview = build_activity_overview(test_user.id)
    day = _day(overview, yesterday.date())

    assert day['count'] == 2
    assert day['sessions'] == 1
    assert overview['days_active'] == 1


def test_other_users_reviews_are_ignored(test_user, test_cards, db_session):
    db_session.add(Review(
        user_id=test_user.id + 1000, card_id=test_cards[0].id, rating='Good', reviewed_at=datetime.now(UTC),
    ))
    db_session.commit()

    overview = build_activity_overview(test_user.id)

    assert overview['total_practiced'] == 0
    assert overview['days_active'] == 0
