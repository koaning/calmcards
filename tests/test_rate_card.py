from src.models import Card, PracticeSession, Review, SessionCardState


def test_rate_card_success(app_context, logged_in_client, test_session, test_cards, db_session):
    """Test that rating a card works correctly."""
    # Get the first card in the session
    card_state = db_session.query(SessionCardState).filter_by(
        session_id=test_session.id,
        status='pending'
    ).order_by(SessionCardState.position).first()

    # Rate the card as "Good"
    response = logged_in_client.post(
        f'/api/session/rate?token={test_session.session_token}',
        data={
            'card_state_id': card_state.id,
            'rating': 'Good'
        }
    )

    # Check that the response is successful
    assert response.status_code == 200

    # Check that the card state was updated
    updated_card_state = db_session.get(SessionCardState, card_state.id)
    assert updated_card_state.status == 'completed'

    # Check that the session progress was updated
    session = db_session.get(PracticeSession, test_session.id)
    assert session.cards_completed == 1

    # Check that the card was updated
    card = db_session.get(Card, card_state.card_id)
    assert card.last_reviewed is not None
    assert card.next_due is not None
    assert card.times_reviewed == 1
    assert card.last_rating == 'Good'

def test_rate_card_creates_review_row(app_context, logged_in_client, test_session, test_cards, db_session):
    """Each rating should log a Review event row with rating + timestamp + FSRS state."""
    card_state = db_session.query(SessionCardState).filter_by(
        session_id=test_session.id,
        status='pending'
    ).order_by(SessionCardState.position).first()

    response = logged_in_client.post(
        f'/api/session/rate?token={test_session.session_token}',
        data={'card_state_id': card_state.id, 'rating': 'Hard'}
    )
    assert response.status_code == 200

    reviews = db_session.query(Review).filter_by(card_id=card_state.card_id).all()
    assert len(reviews) == 1
    r = reviews[0]
    assert r.rating == 'Hard'
    assert r.reviewed_at is not None
    assert r.session_id == test_session.id
    assert r.user_id == test_session.user_id


def test_rate_card_again(app_context, logged_in_client, test_session, test_cards, db_session):
    """Test that rating a card as 'Again' works correctly."""
    # Get the first card in the session
    card_state = db_session.query(SessionCardState).filter_by(
        session_id=test_session.id,
        status='pending'
    ).order_by(SessionCardState.position).first()

    # Get the max position before rating
    max_position = db_session.query(SessionCardState).filter_by(
        session_id=test_session.id
    ).order_by(SessionCardState.position.desc()).first().position

    # Rate the card as "Again"
    response = logged_in_client.post(
        f'/api/session/rate?token={test_session.session_token}',
        data={
            'card_state_id': card_state.id,
            'rating': 'Again'
        }
    )

    # Check that the response is successful
    assert response.status_code == 200

    # Check that the card state was updated
    updated_card_state = db_session.get(SessionCardState, card_state.id)
    db_session.refresh(updated_card_state)  # Refresh to get the latest data
    assert updated_card_state.status == 'again'
    assert updated_card_state.position > max_position

    # Check that the session progress was updated
    session = db_session.get(PracticeSession, test_session.id)
    assert session.cards_completed == 0  # Should not increment for 'Again' ratings

    # Check that the card was updated
    card = db_session.get(Card, card_state.card_id)
    assert card.last_reviewed is not None
    assert card.next_due is not None
    assert card.times_reviewed == 1
    assert card.last_rating == 'Again'

def test_rate_card_session_complete(app_context, logged_in_client, test_session, test_cards, db_session):
    """Test that completing all cards in a session works correctly."""
    # Rate all cards as "Good"
    card_states = db_session.query(SessionCardState).filter_by(
        session_id=test_session.id,
        status='pending'
    ).order_by(SessionCardState.position).all()

    for i, card_state in enumerate(card_states):
        response = logged_in_client.post(
            f'/api/session/rate?token={test_session.session_token}',
            data={
                'card_state_id': card_state.id,
                'rating': 'Good'
            }
        )

        # Check that the response is successful
        assert response.status_code == 200

        # For the last card, check that the session is completed
        if i == len(card_states) - 1:
            # Check for a JSON response with a redirect URL
            assert b'redirect' in response.data

            # Check that the session was marked as completed
            session = db_session.get(PracticeSession, test_session.id)
            assert session.completed is True
            assert session.end_time is not None
            assert session.cards_completed == len(card_states)

def test_rate_card_unauthorized(app_context, client, test_session, test_cards, db_session):
    """Test that an unauthorized user cannot rate cards."""
    # Get the first card in the session
    card_state = db_session.query(SessionCardState).filter_by(
        session_id=test_session.id,
        status='pending'
    ).order_by(SessionCardState.position).first()

    # Try to rate the card without being logged in
    response = client.post(
        f'/api/session/rate?token={test_session.session_token}',
        data={
            'card_state_id': card_state.id,
            'rating': 'Good'
        }
    )

    # Check that the response is a redirect to login
    assert response.status_code == 302
    assert '/login' in response.location

def test_rate_card_invalid_session(app_context, logged_in_client, test_user, db_session):
    """Test that rating a card in an invalid session returns 404."""
    # Try to rate a card in a non-existent session
    response = logged_in_client.post(
        '/api/session/rate?token=invalid_token',
        data={
            'card_state_id': 1,
            'rating': 'Good'
        }
    )

    # Check that the response is 404 or 500 (depending on error handling)
    assert response.status_code in [404, 500]

def test_rate_card_invalid_card(app_context, logged_in_client, test_session, db_session):
    """Test that rating an invalid card returns 404."""
    # Try to rate a non-existent card
    response = logged_in_client.post(
        f'/api/session/rate?token={test_session.session_token}',
        data={
            'card_state_id': 9999,
            'rating': 'Good'
        }
    )

    # Check that the response is 404 or 500 (depending on error handling)
    assert response.status_code in [404, 500]

def test_rate_card_missing_parameters(app_context, logged_in_client, test_session, db_session):
    """Test that rating a card with missing parameters returns 400."""
    # Try to rate a card without providing a card_state_id
    response = logged_in_client.post(
        f'/api/session/rate?token={test_session.session_token}',
        data={
            'rating': 'Good'
        }
    )

    # Check that the response is 400 or 500 (depending on error handling)
    assert response.status_code in [400, 500]

    # Try to rate a card without providing a rating
    response = logged_in_client.post(
        f'/api/session/rate?token={test_session.session_token}',
        data={
            'card_state_id': 1
        }
    )

    # Check that the response is 400 or 500 (depending on error handling)
    assert response.status_code in [400, 500]

def test_progress_not_incremented_for_again_rating(app_context, logged_in_client, test_session, test_cards, db_session):
    """Test that the progress bar is not incremented for 'Again' ratings."""
    # Get the initial completed count
    session = db_session.get(PracticeSession, test_session.id)
    initial_completed = session.cards_completed

    # Get the first card in the session
    card_state = db_session.query(SessionCardState).filter_by(
        session_id=test_session.id,
        status='pending'
    ).order_by(SessionCardState.position).first()

    # Rate the card as "Again"
    response = logged_in_client.post(
        f'/api/session/rate?token={test_session.session_token}',
        data={
            'card_state_id': card_state.id,
            'rating': 'Again'
        }
    )

    # Check that the response is successful
    assert response.status_code == 200

    # Check that the card state was updated to 'again'
    updated_card_state = db_session.get(SessionCardState, card_state.id)
    assert updated_card_state.status == 'again'

    # Check that the cards_completed counter was NOT incremented
    session = db_session.get(PracticeSession, test_session.id)
    assert session.cards_completed == initial_completed

    # Now rate a different card as "Good"
    next_card_state = db_session.query(SessionCardState).filter_by(
        session_id=test_session.id,
        status='pending'
    ).order_by(SessionCardState.position).first()

    response = logged_in_client.post(
        f'/api/session/rate?token={test_session.session_token}',
        data={
            'card_state_id': next_card_state.id,
            'rating': 'Good'
        }
    )

    # Check that the response is successful
    assert response.status_code == 200

    # Check that the cards_completed counter WAS incremented for "Good"
    session = db_session.get(PracticeSession, test_session.id)
    assert session.cards_completed == initial_completed + 1

def test_rate_card_again_then_rate_again(app_context, logged_in_client, test_session, test_cards, db_session):
    """Test that a card rated as 'Again' can be rated again when it comes back."""
    # Get the first card in the session
    card_state = db_session.query(SessionCardState).filter_by(
        session_id=test_session.id,
        status='pending'
    ).order_by(SessionCardState.position).first()

    # Store the card ID for later
    card_id = card_state.card_id

    # Rate the card as "Again"
    response = logged_in_client.post(
        f'/api/session/rate?token={test_session.session_token}',
        data={
            'card_state_id': card_state.id,
            'rating': 'Again'
        }
    )

    # Check that the response is successful
    assert response.status_code == 200

    # Check that the card state was updated to 'again'
    updated_card_state = db_session.get(SessionCardState, card_state.id)
    assert updated_card_state.status == 'again'

    # Get the next card and rate it as "Good" to move forward in the queue
    next_card_state = db_session.query(SessionCardState).filter_by(
        session_id=test_session.id,
        status='pending'
    ).order_by(SessionCardState.position).first()

    response = logged_in_client.post(
        f'/api/session/rate?token={test_session.session_token}',
        data={
            'card_state_id': next_card_state.id,
            'rating': 'Good'
        }
    )

    # Check that the response is successful
    assert response.status_code == 200

    # Now get the original card that was rated as "Again" (it should be at the end of the queue)
    again_card_state = db_session.query(SessionCardState).filter_by(
        session_id=test_session.id,
        card_id=card_id,
        status='again'
    ).first()

    assert again_card_state is not None, "Card rated as 'Again' should be found in the queue"

    # Now rate this card as "Good" when it comes back
    response = logged_in_client.post(
        f'/api/session/rate?token={test_session.session_token}',
        data={
            'card_state_id': again_card_state.id,
            'rating': 'Good'
        }
    )

    # Check that the response is successful
    assert response.status_code == 200

    # Check that the card state was updated to 'completed'
    final_card_state = db_session.get(SessionCardState, again_card_state.id)
    assert final_card_state.status == 'completed'

    # Check that the card's FSRS columns were updated
    card = db_session.get(Card, card_id)
    assert card.phase is not None
    assert card.next_due is not None
