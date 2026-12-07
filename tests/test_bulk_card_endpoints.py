"""Tests for the /api/cards/bulk_* endpoints used by the table view."""
import uuid

from src.extensions import db
from src.models import Card, PracticeSession, Review, SessionCardState, Tag, User


def _make_user(db_session, username='other'):
    user = User(
        username=username,
        password_hash='hashed',
    )
    db_session.add(user)
    db_session.flush()
    return user


def test_bulk_flag_sets_flag_on_owned_cards(logged_in_client, test_user, db_session):
    cards = [Card(front=f'f{i}', back=f'b{i}', user_id=test_user.id) for i in range(3)]
    db_session.add_all(cards)
    db_session.commit()
    ids = [c.id for c in cards]

    resp = logged_in_client.post(
        '/api/cards/bulk_flag',
        json={'ids': ids, 'flagged': True},
    )

    assert resp.status_code == 200
    assert resp.get_json() == {'success': True, 'count': 3, 'flagged': True}
    for c in cards:
        db_session.refresh(c)
        assert c.flagged is True


def test_bulk_flag_unflag(logged_in_client, test_user, db_session):
    c = Card(front='f', back='b', user_id=test_user.id, flagged=True)
    db_session.add(c)
    db_session.commit()

    resp = logged_in_client.post(
        '/api/cards/bulk_flag',
        json={'ids': [c.id], 'flagged': False},
    )

    assert resp.status_code == 200
    db_session.refresh(c)
    assert c.flagged is False


def test_bulk_flag_does_not_touch_other_users_cards(logged_in_client, test_user, db_session):
    other = _make_user(db_session)
    foreign = Card(front='secret', back='b', user_id=other.id, flagged=False)
    own = Card(front='mine', back='b', user_id=test_user.id, flagged=False)
    db_session.add_all([foreign, own])
    db_session.commit()

    resp = logged_in_client.post(
        '/api/cards/bulk_flag',
        json={'ids': [foreign.id, own.id], 'flagged': True},
    )

    assert resp.status_code == 200
    body = resp.get_json()
    assert body['count'] == 1
    db_session.refresh(foreign)
    db_session.refresh(own)
    assert foreign.flagged is False
    assert own.flagged is True


def test_bulk_flag_rejects_empty_ids(logged_in_client):
    resp = logged_in_client.post('/api/cards/bulk_flag', json={'ids': [], 'flagged': True})
    assert resp.status_code == 400


def test_bulk_delete_removes_owned_cards(logged_in_client, test_user, db_session):
    cards = [Card(front=f'f{i}', back=f'b{i}', user_id=test_user.id) for i in range(3)]
    db_session.add_all(cards)
    db_session.commit()
    ids = [c.id for c in cards]

    resp = logged_in_client.post('/api/cards/bulk_delete', json={'ids': ids})

    assert resp.status_code == 200
    assert resp.get_json() == {'success': True, 'count': 3}
    assert Card.query.filter(Card.id.in_(ids)).count() == 0


def test_bulk_delete_skips_other_users_cards(logged_in_client, test_user, db_session):
    other = _make_user(db_session)
    foreign = Card(front='secret', back='b', user_id=other.id)
    own = Card(front='mine', back='b', user_id=test_user.id)
    db_session.add_all([foreign, own])
    db_session.commit()
    foreign_id, own_id = foreign.id, own.id

    resp = logged_in_client.post(
        '/api/cards/bulk_delete',
        json={'ids': [foreign_id, own_id]},
    )

    assert resp.status_code == 200
    assert resp.get_json()['count'] == 1
    assert db.session.get(Card, foreign_id) is not None
    assert db.session.get(Card, own_id) is None


def test_bulk_delete_removes_session_state_and_orphan_tags(logged_in_client, test_user, db_session):
    tagged = Tag(name='solo', user_id=test_user.id)
    card = Card(front='f', back='b', user_id=test_user.id)
    card.tags = [tagged]
    db_session.add(card)
    db_session.flush()

    session = PracticeSession(
        user_id=test_user.id,
        session_token=str(uuid.uuid4()),
        total_cards=1,
        cards_completed=0,
    )
    db_session.add(session)
    db_session.flush()

    state = SessionCardState(
        session_id=session.id,
        card_id=card.id,
        status='pending',
        position=0,
    )
    db_session.add(state)
    review = Review(user_id=test_user.id, card_id=card.id, rating='Good')
    db_session.add(review)
    db_session.commit()
    state_id = state.id
    review_id = review.id
    card_id = card.id

    response = logged_in_client.post('/api/cards/bulk_delete', json={'ids': [card.id]})

    assert response.status_code == 200
    assert response.get_json() == {'success': True, 'count': 1}
    assert db.session.get(Card, card_id) is None
    assert db.session.get(SessionCardState, state_id) is None
    assert db.session.get(Review, review_id) is None
    assert Tag.query.filter_by(user_id=test_user.id, name='solo').first() is None


def test_bulk_tag_adds_and_removes_on_owned_cards(logged_in_client, test_user, db_session):
    keep = Tag(name='keep', user_id=test_user.id)
    drop = Tag(name='drop', user_id=test_user.id)
    db_session.add_all([keep, drop])
    db_session.flush()

    cards = []
    for i in range(2):
        c = Card(front=f'f{i}', back=f'b{i}', user_id=test_user.id)
        c.tags = [keep, drop]
        db_session.add(c)
        cards.append(c)
    db_session.commit()
    ids = [c.id for c in cards]

    resp = logged_in_client.post(
        '/api/cards/bulk_tag',
        json={'ids': ids, 'add_tags': ['fresh'], 'remove_tags': ['drop']},
    )

    assert resp.status_code == 200
    assert resp.get_json() == {'success': True, 'count': 2}
    for c in cards:
        db_session.refresh(c)
        names = sorted(t.name for t in c.tags)
        assert 'fresh' in names
        assert 'keep' in names
        assert 'drop' not in names


def test_bulk_tag_ignores_other_users_cards(logged_in_client, test_user, db_session):
    other = _make_user(db_session)
    foreign = Card(front='f', back='b', user_id=other.id)
    db_session.add(foreign)
    db_session.commit()

    resp = logged_in_client.post(
        '/api/cards/bulk_tag',
        json={'ids': [foreign.id], 'add_tags': ['hacked']},
    )

    assert resp.status_code == 200
    assert resp.get_json()['count'] == 0
    db_session.refresh(foreign)
    assert all(t.name != 'hacked' for t in foreign.tags)


def test_bulk_endpoints_require_auth(client):
    for path in ('/api/cards/bulk_flag', '/api/cards/bulk_delete', '/api/cards/bulk_tag'):
        resp = client.post(path, json={'ids': [1]})
        assert resp.status_code == 302
        assert '/login' in resp.location
