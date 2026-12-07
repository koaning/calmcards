"""Tests for the API card deletion endpoint."""
import uuid

from src.models import Card, PracticeSession, SessionCardState, User


def test_api_delete_card_basic(app_context, logged_in_client, test_user, db_session):
    """Test basic card deletion via API."""
    card = Card(front='Delete me', back='Answer', user_id=test_user.id)
    db_session.add(card)
    db_session.commit()
    card_id = card.id

    response = logged_in_client.post(f'/api/cards/{card_id}/delete')
    assert response.status_code == 200
    data = response.get_json()
    assert data['success'] is True

    assert db_session.get(Card, card_id) is None


def test_api_delete_card_with_session_card_state(app_context, logged_in_client, test_user, db_session):
    """Test deleting a card that has session_card_state references."""
    card = Card(front='In session', back='Answer', user_id=test_user.id)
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

    scs = SessionCardState(
        session_id=session.id,
        card_id=card.id,
        status='pending',
        position=0,
    )
    db_session.add(scs)
    db_session.commit()

    card_id = card.id
    scs_id = scs.id

    response = logged_in_client.post(f'/api/cards/{card_id}/delete')
    assert response.status_code == 200
    assert response.get_json()['success'] is True

    assert db_session.get(Card, card_id) is None
    assert db_session.get(SessionCardState, scs_id) is None
    # Practice session itself should still exist
    assert db_session.get(PracticeSession, session.id) is not None


def test_api_delete_card_requires_ownership(app_context, logged_in_client, test_user, db_session):
    """Test that users cannot delete other users' cards."""
    other_user = User(
        username='otheruser',
        password_hash='hash',
    )
    db_session.add(other_user)
    db_session.commit()

    card = Card(front='Not yours', back='Nope', user_id=other_user.id)
    db_session.add(card)
    db_session.commit()
    card_id = card.id

    response = logged_in_client.post(f'/api/cards/{card_id}/delete')
    assert response.status_code == 404

    assert db_session.get(Card, card_id) is not None


def test_api_delete_card_nonexistent(app_context, logged_in_client, db_session):
    """Test deleting a card that doesn't exist."""
    response = logged_in_client.post('/api/cards/999999/delete')
    assert response.status_code == 404
