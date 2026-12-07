"""Tests for card UUID functionality for in-place updates."""
import io
import json

import pytest
from sqlalchemy.exc import IntegrityError
from werkzeug.security import generate_password_hash

from src.models import Card, User


def test_card_uuid_auto_generated(app_context, db_session, test_user):
    """Test that card_uuid is auto-generated when not provided."""
    # Create card without explicitly setting UUID
    card = Card(
        front='Auto UUID',
        back='Auto UUID back',
        user_id=test_user.id
    )
    db_session.add(card)
    db_session.commit()

    # Verify card was created with auto-generated UUID
    retrieved_card = Card.query.filter_by(front='Auto UUID').first()
    assert retrieved_card is not None
    assert retrieved_card.card_uuid is not None
    assert len(retrieved_card.card_uuid) == 36  # UUID4 format


def test_card_uuid_unique_within_user(app_context, db_session, test_user):
    """Test that card_uuid is unique within a user."""
    # Create first card with UUID
    card1 = Card(
        front='Card 1',
        back='Back 1',
        user_id=test_user.id,
        card_uuid='same-uuid'
    )
    db_session.add(card1)
    db_session.commit()

    # Try to create second card with same UUID for same user - should raise IntegrityError
    card2 = Card(
        front='Card 2',
        back='Back 2',
        user_id=test_user.id,
        card_uuid='same-uuid'
    )
    db_session.add(card2)

    with pytest.raises(IntegrityError):
        db_session.commit()

    db_session.rollback()


def test_card_uuid_same_across_different_users(app_context, db_session, test_user):
    """Test that same card_uuid can exist for different users."""
    other_user = User(
        username='otheruser',
        password_hash=generate_password_hash('password'),
    )
    db_session.add(other_user)
    db_session.commit()

    # Create card with UUID for test_user
    card1 = Card(
        front='Card for user 1',
        back='Back 1',
        user_id=test_user.id,
        card_uuid='shared-uuid'
    )
    db_session.add(card1)
    db_session.commit()

    # Create card with same UUID for other_user
    card2 = Card(
        front='Card for user 2',
        back='Back 2',
        user_id=other_user.id,
        card_uuid='shared-uuid'
    )
    db_session.add(card2)
    db_session.commit()

    # Both should exist
    assert Card.query.filter_by(card_uuid='shared-uuid').count() == 2


def test_upload_cards_with_uuid_creates_new(app_context, logged_in_client, test_user, db_session):
    """Test uploading cards with UUIDs creates new cards."""
    test_cards = [
        {"card_uuid": "uuid-1", "front": "Question 1", "back": "Answer 1"},
        {"card_uuid": "uuid-2", "front": "Question 2", "back": "Answer 2"}
    ]

    data = {
        'file': (io.BytesIO(json.dumps(test_cards).encode()), 'cards.json')
    }

    initial_count = Card.query.filter_by(user_id=test_user.id).count()

    response = logged_in_client.post(
        '/cards/upload',
        data=data,
        content_type='multipart/form-data'
    )

    # Should redirect to cards view
    assert response.status_code == 302

    # Check cards were created with UUIDs
    final_count = Card.query.filter_by(user_id=test_user.id).count()
    assert final_count == initial_count + 2

    card1 = Card.query.filter_by(user_id=test_user.id, card_uuid='uuid-1').first()
    assert card1 is not None
    assert card1.front == 'Question 1'
    assert card1.back == 'Answer 1'


def test_upload_cards_with_uuid_updates_existing(app_context, logged_in_client, test_user, db_session):
    """Test uploading cards with existing UUIDs updates them in-place."""
    # Create existing card with UUID
    existing_card = Card(
        front='Original front',
        back='Original back',
        user_id=test_user.id,
        card_uuid='update-me',
        times_reviewed=5,
        last_rating='Good'
    )
    db_session.add(existing_card)
    db_session.commit()

    existing_id = existing_card.id

    # Upload card with same UUID but different content
    test_cards = [
        {"card_uuid": "update-me", "front": "Updated front", "back": "Updated back"}
    ]

    data = {
        'file': (io.BytesIO(json.dumps(test_cards).encode()), 'cards.json')
    }

    initial_count = Card.query.filter_by(user_id=test_user.id).count()

    response = logged_in_client.post(
        '/cards/upload',
        data=data,
        content_type='multipart/form-data'
    )

    # Should redirect to cards view
    assert response.status_code == 302

    # No new cards should be added
    final_count = Card.query.filter_by(user_id=test_user.id).count()
    assert final_count == initial_count

    # Check card was updated, not replaced
    updated_card = Card.query.filter_by(user_id=test_user.id, card_uuid='update-me').first()
    assert updated_card.id == existing_id  # Same database ID
    assert updated_card.front == 'Updated front'
    assert updated_card.back == 'Updated back'

    # Learning progress should be preserved
    assert updated_card.times_reviewed == 5
    assert updated_card.last_rating == 'Good'


def test_upload_mixed_uuid_and_non_uuid_cards(app_context, logged_in_client, test_user, db_session):
    """Test uploading mix of cards with and without UUIDs."""
    # Create existing card with UUID
    existing_card = Card(
        front='Existing with UUID',
        back='Original',
        user_id=test_user.id,
        card_uuid='existing-uuid'
    )
    db_session.add(existing_card)
    db_session.commit()

    # Upload mix of cards
    test_cards = [
        {"card_uuid": "existing-uuid", "front": "Existing with UUID", "back": "Updated"},  # Update
        {"card_uuid": "new-uuid", "front": "New with UUID", "back": "New answer"},  # New with UUID
        {"front": "New without UUID", "back": "No UUID answer"}  # New without UUID (will get auto-generated UUID)
    ]

    data = {
        'file': (io.BytesIO(json.dumps(test_cards).encode()), 'cards.json')
    }

    initial_count = Card.query.filter_by(user_id=test_user.id).count()

    response = logged_in_client.post(
        '/cards/upload',
        data=data,
        content_type='multipart/form-data'
    )

    assert response.status_code == 302

    # Should have 2 new cards (1 updated, 2 new)
    final_count = Card.query.filter_by(user_id=test_user.id).count()
    assert final_count == initial_count + 2

    # Check updated card
    updated = Card.query.filter_by(card_uuid='existing-uuid').first()
    assert updated.back == 'Updated'

    # Check new card with UUID
    new_with_uuid = Card.query.filter_by(card_uuid='new-uuid').first()
    assert new_with_uuid is not None

    # Check new card without UUID - should have auto-generated UUID
    new_without_uuid = Card.query.filter_by(front='New without UUID').first()
    assert new_without_uuid is not None
    assert new_without_uuid.card_uuid is not None
    assert len(new_without_uuid.card_uuid) == 36  # UUID4 format


def test_export_includes_card_uuid(app_context, logged_in_client, test_user, db_session):
    """Test that card export includes card_uuid field."""
    # Create cards with explicit and auto-generated UUIDs
    card1 = Card(
        front='Card with explicit UUID',
        back='Answer 1',
        user_id=test_user.id,
        card_uuid='export-uuid-1'
    )
    card2 = Card(
        front='Card with auto UUID',
        back='Answer 2',
        user_id=test_user.id
    )
    db_session.add(card1)
    db_session.add(card2)
    db_session.commit()

    response = logged_in_client.get('/cards/export')

    assert response.status_code == 200
    data = json.loads(response.data)

    assert 'cards' in data
    assert len(data['cards']) == 2

    # Check card with explicit UUID includes it
    uuid_card = next(c for c in data['cards'] if c['front'] == 'Card with explicit UUID')
    assert uuid_card['card_uuid'] == 'export-uuid-1'

    # Check card with auto-generated UUID has valid UUID
    auto_uuid_card = next(c for c in data['cards'] if c['front'] == 'Card with auto UUID')
    assert auto_uuid_card.get('card_uuid') is not None
    assert len(auto_uuid_card['card_uuid']) == 36


def test_upload_duplicate_front_without_uuid_still_skipped(app_context, logged_in_client, test_user, db_session):
    """Test that duplicate detection by front still works for cards without UUID in upload."""
    # Create existing card with auto-generated UUID
    existing = Card(
        front='Duplicate front',
        back='Original back',
        user_id=test_user.id
    )
    db_session.add(existing)
    db_session.commit()

    # Try to upload duplicate (no UUID specified in JSON)
    test_cards = [
        {"front": "Duplicate front", "back": "Different back"}
    ]

    data = {
        'file': (io.BytesIO(json.dumps(test_cards).encode()), 'cards.json')
    }

    initial_count = Card.query.filter_by(user_id=test_user.id).count()

    logged_in_client.post(
        '/cards/upload',
        data=data,
        content_type='multipart/form-data'
    )

    # No new cards should be added (duplicate skipped)
    final_count = Card.query.filter_by(user_id=test_user.id).count()
    assert final_count == initial_count

    # Original should be unchanged
    card = Card.query.filter_by(front='Duplicate front').first()
    assert card.back == 'Original back'


def test_upload_same_uuid_different_front_updates(app_context, logged_in_client, test_user, db_session):
    """Test that UUID match takes precedence over front text for updates."""
    # Create card with UUID
    existing = Card(
        front='Original question',
        back='Original answer',
        user_id=test_user.id,
        card_uuid='priority-test'
    )
    db_session.add(existing)
    db_session.commit()

    existing_id = existing.id

    # Upload with same UUID but completely different front
    test_cards = [
        {"card_uuid": "priority-test", "front": "Completely rewritten question", "back": "Updated answer"}
    ]

    data = {
        'file': (io.BytesIO(json.dumps(test_cards).encode()), 'cards.json')
    }

    logged_in_client.post(
        '/cards/upload',
        data=data,
        content_type='multipart/form-data'
    )

    # Should update existing card, not create new one
    assert Card.query.filter_by(user_id=test_user.id).count() == 1

    updated = Card.query.filter_by(card_uuid='priority-test').first()
    assert updated.id == existing_id  # Same card
    assert updated.front == 'Completely rewritten question'
    assert updated.back == 'Updated answer'


def test_upload_empty_uuid_generates_new_uuid(app_context, logged_in_client, test_user, db_session):
    """Test that empty string UUID gets auto-generated UUID."""
    test_cards = [
        {"card_uuid": "", "front": "Empty UUID card", "back": "Answer"}
    ]

    data = {
        'file': (io.BytesIO(json.dumps(test_cards).encode()), 'cards.json')
    }

    response = logged_in_client.post(
        '/cards/upload',
        data=data,
        content_type='multipart/form-data'
    )

    assert response.status_code == 302

    card = Card.query.filter_by(front='Empty UUID card').first()
    assert card is not None
    # Empty string should trigger auto-generation
    assert card.card_uuid is not None
    assert len(card.card_uuid) == 36


def test_upload_oversized_uuid_fails_gracefully(app_context, logged_in_client, test_user, db_session):
    """Test that uploading a card with UUID longer than 36 chars fails gracefully."""
    # Create a UUID that's way too long (exceeds 36 character limit)
    oversized_uuid = "a" * 100

    test_cards = [
        {"card_uuid": oversized_uuid, "front": "Card with huge UUID", "back": "Answer"},
        {"card_uuid": "valid-uuid-123", "front": "Valid card", "back": "Valid answer"}
    ]

    data = {
        'file': (io.BytesIO(json.dumps(test_cards).encode()), 'cards.json')
    }

    initial_count = Card.query.filter_by(user_id=test_user.id).count()

    response = logged_in_client.post(
        '/cards/upload',
        data=data,
        content_type='multipart/form-data'
    )

    # Should still return 200 (stays on upload page with error message)
    assert response.status_code == 200
    assert b'error' in response.data.lower() or b'invalid' in response.data.lower()

    # No cards should be added (transaction should rollback)
    final_count = Card.query.filter_by(user_id=test_user.id).count()
    assert final_count == initial_count


def test_upload_uuid_with_special_characters(app_context, logged_in_client, test_user, db_session):
    """Test that UUIDs with various characters are handled correctly."""
    test_cards = [
        {"card_uuid": "valid-uuid-with-dashes-123", "front": "Dashes", "back": "Answer 1"},
        {"card_uuid": "valid_uuid_underscores_456", "front": "Underscores", "back": "Answer 2"},
        {"card_uuid": "abc123DEF456", "front": "Alphanumeric", "back": "Answer 3"}
    ]

    data = {
        'file': (io.BytesIO(json.dumps(test_cards).encode()), 'cards.json')
    }

    response = logged_in_client.post(
        '/cards/upload',
        data=data,
        content_type='multipart/form-data'
    )

    assert response.status_code == 302

    # All cards should be created successfully
    assert Card.query.filter_by(user_id=test_user.id, card_uuid="valid-uuid-with-dashes-123").first() is not None
    assert Card.query.filter_by(user_id=test_user.id, card_uuid="valid_uuid_underscores_456").first() is not None
    assert Card.query.filter_by(user_id=test_user.id, card_uuid="abc123DEF456").first() is not None


def test_upload_uuid_max_length_boundary(app_context, logged_in_client, test_user, db_session):
    """Test UUID exactly at 36 character boundary."""
    # Exactly 36 chars (standard UUID4 format)
    exactly_36 = "12345678-1234-1234-1234-123456789012"
    assert len(exactly_36) == 36

    # 37 chars (one too many)
    exactly_37 = "12345678-1234-1234-1234-1234567890123"
    assert len(exactly_37) == 37

    test_cards = [
        {"card_uuid": exactly_36, "front": "36 chars", "back": "Should work"},
        {"card_uuid": exactly_37, "front": "37 chars", "back": "Should fail"}
    ]

    data = {
        'file': (io.BytesIO(json.dumps(test_cards).encode()), 'cards.json')
    }

    initial_count = Card.query.filter_by(user_id=test_user.id).count()

    response = logged_in_client.post(
        '/cards/upload',
        data=data,
        content_type='multipart/form-data'
    )

    # Should fail and stay on upload page
    assert response.status_code == 200
    assert b'too long' in response.data

    # No cards should be added
    final_count = Card.query.filter_by(user_id=test_user.id).count()
    assert final_count == initial_count
