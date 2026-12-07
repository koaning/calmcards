"""Tests for the /api/tags autocomplete endpoint."""
from src.models import Card, Tag, User


def test_api_tags_returns_current_user_tags_sorted(app_context, logged_in_client, test_user, db_session):
    """The endpoint returns the logged-in user's tags sorted alphabetically."""
    tags = [Tag(name=name, user_id=test_user.id) for name in ('zebra', 'apple', 'mango')]
    db_session.add_all(tags)
    db_session.flush()
    card = Card(front='Q', back='A', user_id=test_user.id)
    card.tags.extend(tags)
    db_session.add(card)
    db_session.commit()

    response = logged_in_client.get('/api/tags')
    assert response.status_code == 200
    assert response.get_json() == {'tags': ['apple', 'mango', 'zebra']}


def test_api_tags_scoped_to_current_user(app_context, logged_in_client, test_user, db_session):
    """Tags belonging to other users must not leak into the response."""
    other = User(
        username='otheruser',
        password_hash='hash',
    )
    db_session.add(other)
    db_session.flush()

    mine = Tag(name='mine', user_id=test_user.id)
    theirs = Tag(name='theirs', user_id=other.id)
    db_session.add_all([mine, theirs])
    db_session.flush()

    my_card = Card(front='Q', back='A', user_id=test_user.id)
    my_card.tags.append(mine)
    their_card = Card(front='Q', back='A', user_id=other.id)
    their_card.tags.append(theirs)
    db_session.add_all([my_card, their_card])
    db_session.commit()

    response = logged_in_client.get('/api/tags')
    assert response.status_code == 200
    assert response.get_json() == {'tags': ['mine']}


def test_api_tags_excludes_orphaned_tags(app_context, logged_in_client, test_user, db_session):
    """Tags linked to zero cards must not appear in autocomplete — they would
    yield a confusing 'No cards found' when chosen."""
    linked = Tag(name='active', user_id=test_user.id)
    orphan = Tag(name='thank-you', user_id=test_user.id)
    db_session.add_all([linked, orphan])
    db_session.flush()

    card = Card(front='Q', back='A', user_id=test_user.id)
    card.tags.append(linked)
    db_session.add(card)
    db_session.commit()

    response = logged_in_client.get('/api/tags')
    assert response.status_code == 200
    assert response.get_json() == {'tags': ['active']}


def test_api_tags_empty(app_context, logged_in_client, test_user, db_session):
    """When the user has no tags, returns an empty list."""
    response = logged_in_client.get('/api/tags')
    assert response.status_code == 200
    assert response.get_json() == {'tags': []}


def test_api_tags_requires_login(client):
    """Anonymous requests are redirected to login (same as other @login_required endpoints)."""
    response = client.get('/api/tags')
    assert response.status_code in (302, 401)
