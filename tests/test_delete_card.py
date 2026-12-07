"""Tests for card deletion functionality."""
import uuid

from src.models import Card, PracticeSession, SessionCardState, User


def test_delete_card_basic(app_context, logged_in_client, test_user, db_session):
    """Test basic card deletion."""
    # Create a card
    card = Card(
        front='Test card',
        back='Test answer',
        user_id=test_user.id
    )
    db_session.add(card)
    db_session.commit()

    card_id = card.id
    initial_count = Card.query.filter_by(user_id=test_user.id).count()

    # Delete the card
    response = logged_in_client.post(
        f'/cards/{card_id}/delete',
        follow_redirects=False
    )

    assert response.status_code == 302  # Redirect after successful delete

    # Verify card was deleted
    final_count = Card.query.filter_by(user_id=test_user.id).count()
    assert final_count == initial_count - 1
    assert db_session.get(Card, card_id) is None


def test_delete_card_with_session_card_state(app_context, logged_in_client, test_user, db_session):
    """Test deleting a card that's referenced in session_card_state (the bug scenario)."""

    # Create a card
    card = Card(
        front='Card in session',
        back='Answer',
        user_id=test_user.id
    )
    db_session.add(card)
    db_session.flush()

    # Create a practice session
    session = PracticeSession(
        user_id=test_user.id,
        session_token=str(uuid.uuid4()),
        total_cards=1,
        cards_completed=0
    )
    db_session.add(session)
    db_session.flush()

    # Create a session card state that references the card
    session_card_state = SessionCardState(
        session_id=session.id,
        card_id=card.id,
        status='pending',
        position=0
    )
    db_session.add(session_card_state)
    db_session.commit()

    card_id = card.id
    session_card_state_id = session_card_state.id

    # Verify the session card state exists
    assert db_session.get(SessionCardState, session_card_state_id) is not None

    # Delete the card (this used to fail with foreign key violation)
    response = logged_in_client.post(
        f'/cards/{card_id}/delete',
        follow_redirects=False
    )

    assert response.status_code == 302  # Should succeed

    # Verify card was deleted
    assert db_session.get(Card, card_id) is None

    # Verify session card state was also deleted
    assert db_session.get(SessionCardState, session_card_state_id) is None

    # Practice session should still exist
    assert db_session.get(PracticeSession, session.id) is not None


def test_delete_card_requires_ownership(app_context, logged_in_client, test_user, db_session):
    """Test that users can only delete their own cards."""

    # Create another user
    other_user = User(
        username='otheruser',
        password_hash='hash'
    )
    db_session.add(other_user)
    db_session.commit()

    # Create a card owned by the other user
    other_card = Card(
        front='Other card',
        back='Other answer',
        user_id=other_user.id
    )
    db_session.add(other_card)
    db_session.commit()

    card_id = other_card.id

    # Try to delete other user's card
    response = logged_in_client.post(
        f'/cards/{card_id}/delete',
        follow_redirects=False
    )

    # Should return 404 (access denied)
    assert response.status_code == 404

    # Card should still exist
    assert db_session.get(Card, card_id) is not None


def test_delete_card_invalid_card_id(app_context, logged_in_client, db_session):
    """Test deleting a non-existent card."""
    non_existent_id = 999999

    response = logged_in_client.post(
        f'/cards/{non_existent_id}/delete',
        follow_redirects=False
    )

    # Should return 404
    assert response.status_code == 404
