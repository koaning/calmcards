from datetime import UTC, datetime, timedelta

from src.models import SessionCardState


def test_rapid_card_rating(app_context, logged_in_client, test_session, test_cards, db_session):
    """Test that rapidly rating multiple cards in quick succession works correctly."""
    # Set up the session with multiple cards
    db_session.query(SessionCardState).filter_by(session_id=test_session.id).delete()

    # Add 5 cards to the session
    for i, card in enumerate(test_cards[:5]):
        card_state = SessionCardState(
            session_id=test_session.id,
            card_id=card.id,
            status='pending',
            position=i + 1
        )
        db_session.add(card_state)

    db_session.commit()

    # Set an artificially short session start time to simulate a very quick session
    test_session.start_time = datetime.now(UTC) - timedelta(seconds=2)
    db_session.commit()

    # Get all card states
    card_states = (db_session.query(SessionCardState)
                  .filter_by(session_id=test_session.id)
                  .order_by(SessionCardState.position)
                  .all())

    # Simulate rapid rating of cards (some as "Again", some as "Good")
    for i, card_state in enumerate(card_states):
        # Rate every other card as "Again" and the rest as "Good"
        rating = "Again" if i % 2 == 0 else "Good"

        # For "Again" cards, we need to rate them twice (first as "Again", then as "Good")
        if rating == "Again" and i < len(card_states) - 1:  # Only do this for non-last cards
            # First rating as "Again"
            response = logged_in_client.post(
                f'/api/session/rate?token={test_session.session_token}',
                data={
                    'card_state_id': card_state.id,
                    'rating': 'Again'
                }
            )
            assert response.status_code == 200

            # Get the updated card state (it will be at the end of the queue now)
            updated_card_state = (db_session.query(SessionCardState)
                                .filter_by(session_id=test_session.id, status='again')
                                .first())

            # Then immediately rate it as "Good" to complete it
            response = logged_in_client.post(
                f'/api/session/rate?token={test_session.session_token}',
                data={
                    'card_state_id': updated_card_state.id,
                    'rating': 'Good'
                }
            )
            assert response.status_code == 200
        else:
            # Rate as "Good" directly
            response = logged_in_client.post(
                f'/api/session/rate?token={test_session.session_token}',
                data={
                    'card_state_id': card_state.id,
                    'rating': 'Good'
                }
            )

            # For the last card, we expect a redirect or JSON response with redirect
            if i == len(card_states) - 1:
                # Either a 200 with JSON redirect or 302 redirect is acceptable
                assert response.status_code in [200, 302]
                if response.status_code == 200:
                    json_data = response.get_json()
                    assert 'redirect' in json_data
            else:
                assert response.status_code == 200

    # Verify that the session is marked as completed
    db_session.refresh(test_session)
    assert test_session.completed is True

    # Verify that all cards are now marked as completed
    completed_count = (db_session.query(SessionCardState)
                      .filter_by(session_id=test_session.id, status='completed')
                      .count())
    assert completed_count == 5

def test_rapid_card_rating_with_htmx(app_context, logged_in_client, test_session, test_cards, db_session):
    """Test that rapidly rating multiple cards with HTMX headers works correctly."""
    # Set up the session with multiple cards
    db_session.query(SessionCardState).filter_by(session_id=test_session.id).delete()

    # Add 5 cards to the session
    for i, card in enumerate(test_cards[:5]):
        card_state = SessionCardState(
            session_id=test_session.id,
            card_id=card.id,
            status='pending',
            position=i + 1
        )
        db_session.add(card_state)

    db_session.commit()

    # Set an artificially short session start time to simulate a very quick session
    test_session.start_time = datetime.now(UTC) - timedelta(seconds=2)
    db_session.commit()

    # Get all card states
    card_states = (db_session.query(SessionCardState)
                  .filter_by(session_id=test_session.id)
                  .order_by(SessionCardState.position)
                  .all())

    # Simulate rapid rating of cards with HTMX headers
    for i, card_state in enumerate(card_states):
        # For the last card, use HTMX headers to test the completion template
        if i == len(card_states) - 1:
            response = logged_in_client.post(
                f'/api/session/rate?token={test_session.session_token}',
                data={
                    'card_state_id': card_state.id,
                    'rating': 'Good'
                },
                headers={'HX-Request': 'true'}
            )
            # Check that the response contains the completion message and stats
            assert response.status_code == 200
            assert b'Well Done!' in response.data
            assert b'>Cards<' in response.data
            assert b'Time spent' in response.data
        else:
            # Rate other cards normally
            response = logged_in_client.post(
                f'/api/session/rate?token={test_session.session_token}',
                data={
                    'card_state_id': card_state.id,
                    'rating': 'Good'
                }
            )
            assert response.status_code == 200

    # Verify that the session is marked as completed
    db_session.refresh(test_session)
    assert test_session.completed is True

def test_practice_session_htmx_completion(app_context, logged_in_client, test_session, test_cards, db_session):
    """Test that completing a session via the practice_session route with HTMX works correctly."""
    # Set up the session with just one card
    db_session.query(SessionCardState).filter_by(session_id=test_session.id).delete()

    # Add a single card to the session
    card_state = SessionCardState(
        session_id=test_session.id,
        card_id=test_cards[0].id,
        status='pending',
        position=1
    )
    db_session.add(card_state)
    db_session.commit()

    # Set an artificially short session start time
    test_session.start_time = datetime.now(UTC) - timedelta(seconds=1)
    db_session.commit()

    # Rate the card to mark it as completed
    response = logged_in_client.post(
        f'/api/session/rate?token={test_session.session_token}',
        data={
            'card_state_id': card_state.id,
            'rating': 'Good'
        }
    )
    # Either a 200 with JSON redirect or 302 redirect is acceptable
    assert response.status_code in [200, 302]

    # Verify that the session is marked as completed
    db_session.refresh(test_session)
    assert test_session.completed is True

    # Now access the end_session route directly
    response = logged_in_client.get(
        f'/api/session/end?token={test_session.session_token}'
    )

    # Check that the response contains the completion message and stats
    assert response.status_code == 200
    assert b'Well Done!' in response.data
    assert b'>Cards<' in response.data
    assert b'Time spent' in response.data

def test_short_session_time_format(app_context, logged_in_client, test_session, test_cards, db_session):
    """Test that very short sessions show time in seconds."""
    # Set up the session with just one card
    db_session.query(SessionCardState).filter_by(session_id=test_session.id).delete()

    # Add a single card to the session
    card_state = SessionCardState(
        session_id=test_session.id,
        card_id=test_cards[0].id,
        status='pending',
        position=1
    )
    db_session.add(card_state)
    db_session.commit()

    # Set an artificially short session start time (just 3 seconds ago)
    test_session.start_time = datetime.now(UTC) - timedelta(seconds=3)
    db_session.commit()

    # Rate the card with HTMX headers to get the completion template directly
    response = logged_in_client.post(
        f'/api/session/rate?token={test_session.session_token}',
        data={
            'card_state_id': card_state.id,
            'rating': 'Good'
        },
        headers={'HX-Request': 'true'}
    )

    # Check that the response contains the completion message
    assert response.status_code == 200
    assert b'Well Done!' in response.data

    # Check that the time is formatted in seconds (e.g., "3s" not "0m 3s")
    html_content = response.data.decode('utf-8')
    assert 's</p>' in html_content  # Look for seconds
    assert '0m' not in html_content  # Make sure it doesn't show "0m"
