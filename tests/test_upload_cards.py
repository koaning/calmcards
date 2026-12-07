import io
import json
from datetime import UTC, datetime

from src.models import Card


def test_upload_cards_page_get(app_context, logged_in_client):
    """Test that the upload cards page renders correctly."""
    response = logged_in_client.get('/cards/upload')

    assert response.status_code == 200

def test_upload_cards_requires_login(app_context, client):
    """Test that upload cards page requires authentication."""
    response = client.get('/cards/upload')

    # Should redirect to login
    assert response.status_code == 302
    assert '/login' in response.location

def test_upload_cards_success(app_context, logged_in_client, test_user, db_session):
    """Test successful card upload."""
    # Create test data
    test_cards = [
        {"front": "What is 2+2?", "back": "4"},
        {"front": "Capital of France?", "back": "Paris"},
        {"front": "Color of the sky?", "back": "Blue"}
    ]

    # Create file-like object
    data = {
        'file': (io.BytesIO(json.dumps(test_cards).encode()), 'cards.json')
    }

    # Initial card count
    initial_count = Card.query.filter_by(user_id=test_user.id).count()

    # Upload cards
    response = logged_in_client.post(
        '/cards/upload',
        data=data,
        content_type='multipart/form-data'
    )

    # Should redirect to cards view
    assert response.status_code == 302

    # Check cards were added
    final_count = Card.query.filter_by(user_id=test_user.id).count()
    assert final_count == initial_count + 3

    # Check specific cards exist
    card1 = Card.query.filter_by(user_id=test_user.id, front="What is 2+2?").first()
    assert card1 is not None
    assert card1.back == "4"
    assert card1.user_id == test_user.id

def test_upload_cards_duplicate_detection(app_context, logged_in_client, test_user, db_session):
    """Test that duplicate cards are properly detected and skipped."""
    # Add an existing card
    existing_card = Card(
        front="What is 2+2?",
        back="4",
        user_id=test_user.id
    )
    db_session.add(existing_card)
    db_session.commit()

    # Try to upload cards including a duplicate
    test_cards = [
        {"front": "What is 2+2?", "back": "4"},  # Duplicate
        {"front": "What is 3+3?", "back": "6"},  # New
        {"front": "  WHAT IS 2+2?  ", "back": "Four"}  # Duplicate (case/whitespace)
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

    # Check only 1 new card was added (duplicates skipped)
    final_count = Card.query.filter_by(user_id=test_user.id).count()
    assert final_count == initial_count + 1

    # Check the original card wasn't modified
    original_card = Card.query.filter_by(user_id=test_user.id, front="What is 2+2?").first()
    assert original_card.id == existing_card.id
    assert original_card.back == "4"  # Original back content preserved

def test_upload_cards_empty_file(app_context, logged_in_client):
    """Test uploading an empty JSON array."""
    test_cards = []

    data = {
        'file': (io.BytesIO(json.dumps(test_cards).encode()), 'empty.json')
    }

    response = logged_in_client.post(
        '/cards/upload',
        data=data,
        content_type='multipart/form-data'
    )

    # Should return to upload page with error
    assert response.status_code == 200
    assert b'No cards found in the file' in response.data

def test_upload_cards_invalid_json(app_context, logged_in_client):
    """Test uploading invalid JSON."""
    invalid_json = '{"invalid": json}'

    data = {
        'file': (io.BytesIO(invalid_json.encode()), 'invalid.json')
    }

    response = logged_in_client.post(
        '/cards/upload',
        data=data,
        content_type='multipart/form-data'
    )

    # Should return to upload page with detailed error
    assert response.status_code == 200
    assert b'Invalid JSON file format:' in response.data
    assert b'Please check your file syntax' in response.data

def test_upload_cards_deck_format(app_context, logged_in_client, test_user, db_session):
    """Test uploading in deck format (object with cards array)."""
    # Test deck format with cards array
    deck_format = {
        "deck_name": "This will be ignored",
        "cards": [
            {"front": "Deck format question 1", "back": "Answer 1"},
            {"front": "Deck format question 2", "back": "Answer 2"}
        ]
    }

    data = {
        'file': (io.BytesIO(json.dumps(deck_format).encode()), 'deck_format.json')
    }

    initial_count = Card.query.filter_by(user_id=test_user.id).count()

    response = logged_in_client.post(
        '/cards/upload',
        data=data,
        content_type='multipart/form-data'
    )

    # Should redirect to cards view
    assert response.status_code == 302

    # Check cards were added
    final_count = Card.query.filter_by(user_id=test_user.id).count()
    assert final_count == initial_count + 2

    # Check specific cards exist
    card1 = Card.query.filter_by(user_id=test_user.id, front="Deck format question 1").first()
    assert card1 is not None
    assert card1.back == "Answer 1"

def test_upload_cards_invalid_format(app_context, logged_in_client):
    """Test uploading JSON that's neither array nor deck format."""
    invalid_format = {"front": "Test", "back": "Test"}  # Missing cards array

    data = {
        'file': (io.BytesIO(json.dumps(invalid_format).encode()), 'invalid.json')
    }

    response = logged_in_client.post(
        '/cards/upload',
        data=data,
        content_type='multipart/form-data'
    )

    # Should return to upload page with error
    assert response.status_code == 200
    assert b'JSON file must contain either an array of cards or' in response.data

def test_upload_cards_deck_format_empty_cards(app_context, logged_in_client):
    """Test uploading deck format with empty cards array."""
    deck_format = {
        "deck_name": "Test Deck",
        "cards": []
    }

    data = {
        'file': (io.BytesIO(json.dumps(deck_format).encode()), 'empty_deck.json')
    }

    response = logged_in_client.post(
        '/cards/upload',
        data=data,
        content_type='multipart/form-data'
    )

    # Should return to upload page with error
    assert response.status_code == 200
    assert b'No cards found in the file' in response.data

def test_upload_cards_malformed_cards(app_context, logged_in_client, test_user, db_session):
    """Test uploading cards with malformed data."""
    test_cards = [
        {"front": "Valid card", "back": "Valid answer"},
        {"front": "Missing back"},  # Missing back field
        {"back": "Missing front"},  # Missing front field
        {"front": "", "back": "Empty front"},  # Empty front
        {"front": "Empty back", "back": ""},  # Empty back
        {"front": "   ", "back": "   "},  # Whitespace only
        "not an object",  # Not an object
        {"front": "Another valid", "back": "Another valid answer"}
    ]

    data = {
        'file': (io.BytesIO(json.dumps(test_cards).encode()), 'mixed.json')
    }

    initial_count = Card.query.filter_by(user_id=test_user.id).count()

    response = logged_in_client.post(
        '/cards/upload',
        data=data,
        content_type='multipart/form-data'
    )

    # Should redirect to cards view
    assert response.status_code == 302

    # Only 2 valid cards should be added
    final_count = Card.query.filter_by(user_id=test_user.id).count()
    assert final_count == initial_count + 2

    # Check the valid cards were added
    valid_card1 = Card.query.filter_by(user_id=test_user.id, front="Valid card").first()
    assert valid_card1 is not None
    assert valid_card1.back == "Valid answer"

    valid_card2 = Card.query.filter_by(user_id=test_user.id, front="Another valid").first()
    assert valid_card2 is not None
    assert valid_card2.back == "Another valid answer"

def test_upload_cards_no_file_uploaded(app_context, logged_in_client):
    """Test POST request without uploading a file."""
    response = logged_in_client.post(
        '/cards/upload',
        data={}
    )

    # Should return to upload page with error
    assert response.status_code == 200
    assert b'No file uploaded' in response.data

def test_upload_cards_empty_filename(app_context, logged_in_client):
    """Test uploading with empty filename."""
    data = {
        'file': (io.BytesIO(b''), '')  # Empty filename
    }

    response = logged_in_client.post(
        '/cards/upload',
        data=data,
        content_type='multipart/form-data'
    )

    # Should return to upload page with error
    assert response.status_code == 200
    assert b'No file selected' in response.data

def test_upload_cards_non_json_file(app_context, logged_in_client):
    """Test uploading a non-JSON file."""
    data = {
        'file': (io.BytesIO(b'some text content'), 'notjson.txt')
    }

    response = logged_in_client.post(
        '/cards/upload',
        data=data,
        content_type='multipart/form-data'
    )

    # Should return to upload page with error
    assert response.status_code == 200
    assert b'Please upload a JSON file' in response.data

def test_upload_cards_all_duplicates(app_context, logged_in_client, test_user, db_session):
    """Test uploading cards that are all duplicates."""
    # Add existing cards
    existing_cards = [
        Card(front="Card 1", back="Answer 1", user_id=test_user.id),
        Card(front="Card 2", back="Answer 2", user_id=test_user.id)
    ]
    for card in existing_cards:
        db_session.add(card)
    db_session.commit()

    # Try to upload the same cards
    test_cards = [
        {"front": "Card 1", "back": "Different Answer 1"},
        {"front": "Card 2", "back": "Different Answer 2"}
    ]

    data = {
        'file': (io.BytesIO(json.dumps(test_cards).encode()), 'duplicates.json')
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

    # Original card content should be preserved
    card1 = Card.query.filter_by(user_id=test_user.id, front="Card 1").first()
    assert card1.back == "Answer 1"  # Original back preserved

def test_upload_cards_preserves_existing_progress(app_context, logged_in_client, test_user, db_session):
    """Test that uploading cards preserves existing card learning progress."""

    # Create a card with learning progress
    existing_card = Card(
        front="Existing Card",
        back="Original Answer",
        user_id=test_user.id,
        times_reviewed=5,
        last_rating="Good",
        last_reviewed=datetime.now(UTC),
        phase="review",
        step=None,
        stability=12.5,
        difficulty=4.2,
    )
    db_session.add(existing_card)
    db_session.commit()

    # Try to upload a duplicate
    test_cards = [
        {"front": "Existing Card", "back": "New Answer"},
        {"front": "New Card", "back": "New Answer"}
    ]

    data = {
        'file': (io.BytesIO(json.dumps(test_cards).encode()), 'mixed.json')
    }

    logged_in_client.post(
        '/cards/upload',
        data=data,
        content_type='multipart/form-data'
    )

    # Check that existing card's progress is preserved
    card = Card.query.filter_by(user_id=test_user.id, front="Existing Card").first()
    assert card.times_reviewed == 5
    assert card.last_rating == "Good"
    assert card.last_reviewed is not None
    assert card.phase == "review"
    assert card.stability == 12.5
    assert card.difficulty == 4.2
    assert card.back == "Original Answer"  # Content not changed

    # Check that new card was added
    new_card = Card.query.filter_by(user_id=test_user.id, front="New Card").first()
    assert new_card is not None
    assert new_card.times_reviewed == 0
    assert new_card.last_rating is None
    assert new_card.phase is None
    assert new_card.stability is None
    assert new_card.difficulty is None

def test_upload_cards_with_extra_fields(app_context, logged_in_client, test_user, db_session):
    """Test that cards with extra fields (id, category, etc.) are processed correctly."""
    # Test cards with various extra fields that should be ignored
    test_cards = [
        {
            "id": 1,
            "category": "Insert vs Append",
            "front": "What is the difference between <kbd>a</kbd> and <kbd>A</kbd>?",
            "back": "<kbd>a</kbd> inserts text AFTER the cursor, <kbd>A</kbd> inserts text at the END of the line"
        },
        {
            "id": 2,
            "category": "Navigation",
            "tags": ["vim", "movement"],
            "difficulty": "beginner",
            "front": "How do you move to the beginning of a line?",
            "back": "Press <kbd>0</kbd> to move to the very beginning, or <kbd>^</kbd> to move to the first non-whitespace character"
        },
        {
            "uuid": "abc-123",
            "created_at": "2024-01-01T00:00:00Z",
            "front": "Simple card",
            "back": "Simple answer",
            "metadata": {"source": "manual"}
        }
    ]

    data = {
        'file': (io.BytesIO(json.dumps(test_cards).encode()), 'extra_fields.json')
    }

    initial_count = Card.query.filter_by(user_id=test_user.id).count()

    response = logged_in_client.post(
        '/cards/upload',
        data=data,
        content_type='multipart/form-data'
    )

    # Should redirect to cards view
    assert response.status_code == 302

    # Check all 3 cards were added
    final_count = Card.query.filter_by(user_id=test_user.id).count()
    assert final_count == initial_count + 3

    # Check specific cards exist with correct content (extra fields ignored)
    card1 = Card.query.filter_by(user_id=test_user.id, front="What is the difference between <kbd>a</kbd> and <kbd>A</kbd>?").first()
    assert card1 is not None
    assert card1.back == "<kbd>a</kbd> inserts text AFTER the cursor, <kbd>A</kbd> inserts text at the END of the line"

    card2 = Card.query.filter_by(user_id=test_user.id, front="How do you move to the beginning of a line?").first()
    assert card2 is not None
    assert card2.back == "Press <kbd>0</kbd> to move to the very beginning, or <kbd>^</kbd> to move to the first non-whitespace character"

    card3 = Card.query.filter_by(user_id=test_user.id, front="Simple card").first()
    assert card3 is not None
    assert card3.back == "Simple answer"
