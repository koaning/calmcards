from src.models import SessionCardState


def test_rate_again_card_completion(app_context, logged_in_client, test_session, test_cards, db_session):
    """Test that rating the last 'again' card correctly shows the completion page with stats."""
    # Set up the session with only one card that's marked as 'again'
    db_session.query(SessionCardState).filter_by(session_id=test_session.id).delete()

    # Add a single card in 'again' status
    card_state = SessionCardState(
        session_id=test_session.id,
        card_id=test_cards[0].id,
        status='again',
        position=1
    )
    db_session.add(card_state)
    db_session.commit()

    # Rate the card as 'Good' to complete the session
    response = logged_in_client.post(
        f'/api/session/rate?token={test_session.session_token}',
        data={
            'card_state_id': card_state.id,
            'rating': 'Good'
        },
        headers={'HX-Request': 'true'}
    )

    # Check that the response is successful
    assert response.status_code == 200

    # Check that the response contains the completion message
    assert b'Well Done!' in response.data

    # Check that the stats are properly displayed
    assert b'>Cards<' in response.data
    assert b'Time spent' in response.data

    # Verify that the session is marked as completed in the database
    db_session.refresh(test_session)
    assert test_session.completed is True
    assert test_session.end_time is not None

def test_rate_card_session_complete_api(app_context, logged_in_client, test_session, test_cards, db_session):
    """Test that rating the last card via API returns a proper JSON response with redirect."""
    # Set up the session with only one card
    db_session.query(SessionCardState).filter_by(session_id=test_session.id).delete()

    card_state = SessionCardState(
        session_id=test_session.id,
        card_id=test_cards[0].id,
        status='pending',
        position=1
    )
    db_session.add(card_state)
    db_session.commit()

    # Rate the card as 'Good' to complete the session (without HX-Request header)
    response = logged_in_client.post(
        f'/api/session/rate?token={test_session.session_token}',
        data={
            'card_state_id': card_state.id,
            'rating': 'Good'
        }
    )

    # Check that the response is a JSON with redirect
    assert response.status_code == 200
    json_data = response.get_json()
    assert 'redirect' in json_data
    assert '/api/session/end' in json_data['redirect']
