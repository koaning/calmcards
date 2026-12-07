"""Tests for quick edit card functionality"""

from src.extensions import db
from src.models import Card, User


def test_quick_edit_card_success(logged_in_client, test_user):
    """Test successful quick edit of a card"""
    card = Card(
        front="Original Front",
        back="Original Back",
        user_id=test_user.id
    )
    db.session.add(card)
    db.session.commit()

    # Send quick edit request
    response = logged_in_client.post(
        f'/api/quick_edit_card/{card.id}',
        data={
            'front': 'Updated Front',
            'back': 'Updated Back',
            'csrf_token': 'test_csrf_token'
        },
        follow_redirects=True
    )

    assert response.status_code == 200
    json_data = response.get_json()
    assert json_data['success'] is True
    assert json_data['message'] == 'Card updated successfully'

    # Verify the card was actually updated
    updated_card = db.session.get(Card, card.id)
    assert updated_card.front == 'Updated Front'
    assert updated_card.back == 'Updated Back'


def test_quick_edit_card_not_found(logged_in_client):
    """Test quick edit with non-existent card ID"""
    response = logged_in_client.post(
        '/api/quick_edit_card/99999',
        data={
            'front': 'New Front',
            'back': 'New Back',
            'csrf_token': 'test_csrf_token'
        }
    )

    assert response.status_code == 404


def test_quick_edit_card_unauthorized(logged_in_client):
    """Test that users cannot edit cards they don't own"""
    # Create another user and their card
    other_user = User(
        username='otheruser',
        password_hash='hashed',
    )
    db.session.add(other_user)
    db.session.flush()

    card = Card(
        front="Other's Front",
        back="Other's Back",
        user_id=other_user.id
    )
    db.session.add(card)
    db.session.commit()

    # Try to edit another user's card
    response = logged_in_client.post(
        f'/api/quick_edit_card/{card.id}',
        data={
            'front': 'Hacked Front',
            'back': 'Hacked Back',
            'csrf_token': 'test_csrf_token'
        }
    )

    assert response.status_code == 404  # Returns 404 to not reveal card existence

    # Verify the card was NOT updated
    unchanged_card = db.session.get(Card, card.id)
    assert unchanged_card.front == "Other's Front"
    assert unchanged_card.back == "Other's Back"


def test_quick_edit_card_empty_content(logged_in_client, test_user):
    """Test quick edit with empty content"""
    card = Card(
        front="Original Front",
        back="Original Back",
        user_id=test_user.id
    )
    db.session.add(card)
    db.session.commit()

    # Send quick edit request with empty content
    response = logged_in_client.post(
        f'/api/quick_edit_card/{card.id}',
        data={
            'front': '',
            'back': '',
            'csrf_token': 'test_csrf_token'
        }
    )

    assert response.status_code == 200
    json_data = response.get_json()
    assert json_data['success'] is True

    # Verify the card was updated with empty strings
    updated_card = db.session.get(Card, card.id)
    assert updated_card.front == ''
    assert updated_card.back == ''


def test_quick_edit_card_requires_authentication(client):
    """Test that quick edit requires user to be logged in"""
    response = client.post(
        '/api/quick_edit_card/1',
        data={
            'front': 'New Front',
            'back': 'New Back',
            'csrf_token': 'test_csrf_token'
        }
    )

    # Should redirect to login page
    assert response.status_code == 302
    assert '/login' in response.location


def test_quick_edit_card_preserves_markdown(logged_in_client, test_user):
    """Test that quick edit preserves markdown formatting"""
    card = Card(
        front="# Original Title",
        back="**Bold text**",
        user_id=test_user.id
    )
    db.session.add(card)
    db.session.commit()

    # Send quick edit request with markdown content
    new_front = "# Updated Title\n\n- List item 1\n- List item 2"
    new_back = "```python\nprint('Hello')\n```"

    response = logged_in_client.post(
        f'/api/quick_edit_card/{card.id}',
        data={
            'front': new_front,
            'back': new_back,
            'csrf_token': 'test_csrf_token'
        }
    )

    assert response.status_code == 200

    # Verify markdown was preserved exactly
    updated_card = db.session.get(Card, card.id)
    assert updated_card.front == new_front
    assert updated_card.back == new_back


def test_quick_edit_card_returns_saved_card(logged_in_client, test_user):
    """Practice shows the saved card straight from the response: display HTML
    with widgets expanded, plus the raw Markdown for the next edit."""
    card = Card(front="Q", back="A", user_id=test_user.id)
    db.session.add(card)
    db.session.commit()

    source = '<terminal title="Shell">\nls\n</terminal>'
    data = logged_in_client.post(
        f'/api/quick_edit_card/{card.id}', data={'front': source, 'back': '**B**'},
    ).get_json()

    assert data['success']
    assert 'terminal-widget' in data['front']
    assert data['front_raw'] == source
    assert data['back_raw'] == '**B**'
