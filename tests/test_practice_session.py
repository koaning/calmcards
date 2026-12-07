import json
import uuid

from bs4 import BeautifulSoup

from src.models import Card, PracticeSession, SessionCardState, Tag


def test_get_session_cards_endpoint(app_context, logged_in_client, test_session, test_cards, db_session):
    """Test the GET /api/session/cards endpoint returns all session cards."""
    response = logged_in_client.get(f'/api/session/cards?token={test_session.session_token}')

    assert response.status_code == 200
    data = json.loads(response.data)

    # Check session metadata
    assert 'session' in data
    assert data['session']['token'] == test_session.session_token
    assert data['session']['totalCards'] == test_session.total_cards
    assert data['session']['cardsCompleted'] == 0

    # Check cards array
    assert 'cards' in data
    assert len(data['cards']) > 0

    # Check card structure
    card = data['cards'][0]
    assert 'id' in card
    assert 'stateId' in card
    assert 'front' in card
    assert 'back' in card
    assert 'status' in card


def test_get_session_cards_includes_tags(app_context, logged_in_client, test_user, db_session):
    """Cards in /api/session/cards expose their tag names so the practice-mode
    edit modal can pre-populate the tag chips."""
    tag_a = Tag(name='alpha', user_id=test_user.id)
    tag_b = Tag(name='beta', user_id=test_user.id)
    db_session.add_all([tag_a, tag_b])
    db_session.flush()

    tagged = Card(front='Q1', back='A1', user_id=test_user.id)
    tagged.tags = [tag_a, tag_b]
    untagged = Card(front='Q2', back='A2', user_id=test_user.id)
    db_session.add_all([tagged, untagged])
    db_session.flush()

    session = PracticeSession(
        user_id=test_user.id,
        total_cards=2,
        cards_completed=0,
        session_token=str(uuid.uuid4()),
    )
    db_session.add(session)
    db_session.flush()
    db_session.add(SessionCardState(
        session_id=session.id, card_id=tagged.id, status='pending', position=0))
    db_session.add(SessionCardState(
        session_id=session.id, card_id=untagged.id, status='pending', position=1))
    db_session.commit()

    response = logged_in_client.get(f'/api/session/cards?token={session.session_token}')
    assert response.status_code == 200

    cards_by_id = {c['id']: c for c in response.get_json()['cards']}
    assert sorted(cards_by_id[tagged.id]['tags']) == ['alpha', 'beta']
    assert cards_by_id[untagged.id]['tags'] == []


def test_get_session_cards_unauthorized(app_context, client, test_session):
    """Test that unauthorized users cannot access session cards."""
    response = client.get(f'/api/session/cards?token={test_session.session_token}')
    assert response.status_code == 302  # Redirect to login


def test_get_session_cards_invalid_token(app_context, logged_in_client):
    """Test that invalid session token returns 404."""
    response = logged_in_client.get('/api/session/cards?token=invalid-token')
    assert response.status_code == 404


def test_get_session_cards_completed_session(app_context, logged_in_client, test_session, db_session):
    """Test that completed sessions return 400."""
    # Mark session as completed
    session = db_session.get(PracticeSession, test_session.id)
    session.completed = True
    db_session.commit()

    response = logged_in_client.get(f'/api/session/cards?token={test_session.session_token}')
    assert response.status_code == 400


def test_practice_session_access(app_context, logged_in_client, test_session, db_session):
    """Test that a user can access their practice session."""
    response = logged_in_client.get(f'/practice/session?token={test_session.session_token}')

    # Check that the response is successful
    assert response.status_code == 200

    # Check that the page contains the expected elements
    # The actual content might vary, so we check for common elements that should be present
    # in any version of the practice session page
    assert b'card' in response.data.lower()
    assert b'btn' in response.data.lower() or b'button' in response.data.lower()


def test_practice_session_back_link_targets_table_view(app_context, logged_in_client, test_session, db_session):
    response = logged_in_client.get(f'/practice/session?token={test_session.session_token}')

    assert response.status_code == 200
    soup = BeautifulSoup(response.data, 'html.parser')
    back_link = next(
        link
        for link in soup.find_all('a')
        if link.get_text(' ', strip=True) == 'Back'
    )
    assert back_link['href'] == '/cards/?view=table'


def test_practice_session_unauthorized(app_context, client, test_session):
    """Test that an unauthorized user cannot access a practice session."""
    response = client.get(f'/practice/session?token={test_session.session_token}')

    # Check that the response is a redirect to login
    assert response.status_code == 302
    assert '/login' in response.location

def test_practice_session_invalid(app_context, logged_in_client):
    """Test that accessing an invalid practice session returns 404."""
    # Access an invalid practice session token
    response = logged_in_client.get('/practice/session?token=invalid-token')

    # Check that the response is 404 or 500 (depending on how errors are handled)
    assert response.status_code in [404, 500]

def test_practice_session_completed(app_context, logged_in_client, test_session, db_session):
    """Test that accessing a completed practice session redirects to the end session page."""
    # Mark the session as completed
    session = db_session.get(PracticeSession, test_session.id)
    session.completed = True
    session.cards_completed = session.total_cards

    # Mark all card states as completed
    card_states = db_session.query(SessionCardState).filter_by(session_id=test_session.id).all()
    for card_state in card_states:
        card_state.status = 'completed'

    # Commit the changes
    db_session.commit()

    # Access the practice session
    response = logged_in_client.get(f'/practice/session?token={test_session.session_token}')

    # Check that the response is a redirect to the end session page
    assert response.status_code == 302
    assert '/api/session/end' in response.location
    assert f'token={test_session.session_token}' in response.location

def test_practice_session_htmx_request(app_context, logged_in_client, test_session, db_session):
    """Test that an HTMX request to a practice session returns the card content."""
    # Make an HTMX request
    response = logged_in_client.get(
        f'/practice/session?token={test_session.session_token}',
        headers={'HX-Request': 'true'}
    )

    # Check that the response is successful
    assert response.status_code == 200

    # Check for Alpine.js card container or any card-related content
    assert b'card-front' in response.data or b'card-back' in response.data or b'flipped' in response.data
    assert b'<!DOCTYPE html>' not in response.data

def test_practice_session_card_flipping(app_context, logged_in_client, test_session, db_session):
    """Test that card flipping works correctly."""
    # Request the card with show_back=1
    response = logged_in_client.get(
        f'/practice/session?token={test_session.session_token}&show_back=1',
        headers={'HX-Request': 'true'}
    )

    # Check that the response is successful
    assert response.status_code == 200

    # Check that the response contains front and back content or Alpine.js flipping
    assert b'card-front' in response.data or b'front-content' in response.data
    assert b'card-back' in response.data or b'back-content' in response.data

def test_practice_session_progress(app_context, logged_in_client, test_session, test_cards, db_session):
    """Test that the practice session progress is tracked correctly."""
    # Get the initial progress
    response = logged_in_client.get(f'/practice/session?token={test_session.session_token}')

    # Check that the progress shows 0 completed cards
    assert b'Progress: 0 /' in response.data or b'0/' in response.data

    # Rate a card
    card_state = db_session.query(SessionCardState).filter_by(
        session_id=test_session.id,
        status='pending'
    ).order_by(SessionCardState.position).first()

    logged_in_client.post(
        f'/api/session/rate?token={test_session.session_token}',
        data={
            'card_state_id': card_state.id,
            'rating': 'Good'
        }
    )

    # Get the updated progress
    response = logged_in_client.get(f'/practice/session?token={test_session.session_token}')

    # Check that the progress shows 1 completed card
    assert b'Progress: 1 /' in response.data or b'1/' in response.data


def test_again_rated_cards_reappear(app_context, logged_in_client, test_session, test_cards, db_session):
    """Test that cards rated as 'Again' reappear at the end of the practice session."""

    # Get the first card
    first_card_state = db_session.query(SessionCardState).filter_by(
        session_id=test_session.id,
        status='pending'
    ).order_by(SessionCardState.position).first()

    # Rate the card as 'Again'
    response = logged_in_client.post(
        f'/api/session/rate?token={test_session.session_token}',
        data={
            'card_state_id': first_card_state.id,
            'rating': 'Again'
        }
    )

    # Verify the response was successful
    assert response.status_code == 200

    # Refresh the session from the database
    db_session.refresh(test_session)

    # Verify the card was marked as 'again' and not 'completed'
    updated_card_state = db_session.get(SessionCardState, first_card_state.id)
    assert updated_card_state.status == 'again', "Card should be marked as 'again'"

    # Verify the cards_completed counter was NOT incremented
    assert test_session.cards_completed == 0, "Cards completed should not increment for 'Again' ratings"

    # Verify the session is not marked as completed
    assert not test_session.completed, "Session should not be completed after rating a card as 'Again'"


def test_get_session_cards_expands_widgets(app_context, logged_in_client, test_user, db_session):
    """Practice renders `front`/`back` like every other card view (widgets
    expanded) and edits the untouched Markdown in `front_raw`/`back_raw`."""
    source = '<terminal title="Shell">\ngit init\n</terminal>'
    card = Card(front=source, back='**A**', user_id=test_user.id)
    db_session.add(card)
    db_session.flush()
    session = PracticeSession(
        user_id=test_user.id, total_cards=1, cards_completed=0, session_token=str(uuid.uuid4()),
    )
    db_session.add(session)
    db_session.flush()
    db_session.add(SessionCardState(session_id=session.id, card_id=card.id, status='pending', position=0))
    db_session.commit()

    data = logged_in_client.get(f'/api/session/cards?token={session.session_token}').get_json()
    [served] = data['cards']
    assert 'terminal-widget' in served['front']
    assert '<terminal' not in served['front']
    assert served['front_raw'] == source
    assert served['back_raw'] == '**A**'
