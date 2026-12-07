import time
from datetime import datetime

from src.models import Card


def test_card_created_at_timestamp(db_session, test_user):
    """Test that created_at timestamp is set when a card is created."""
    # Create a new card
    card = Card(
        front='Timestamp Test Front',
        back='Timestamp Test Back',
        user_id=test_user.id
    )

    # Save the card to the database
    db_session.add(card)
    db_session.commit()

    # Verify that created_at is set and is a datetime object
    assert card.created_at is not None
    assert isinstance(card.created_at, datetime)

def test_card_updated_at_timestamp(db_session, test_user):
    """Test that updated_at timestamp is updated when a card is modified."""
    # Create a new card
    card = Card(
        front='Update Test Front',
        back='Update Test Back',
        user_id=test_user.id
    )

    # Save the card to the database
    db_session.add(card)
    db_session.commit()

    # Store the initial timestamps
    initial_created_at = card.created_at
    initial_updated_at = card.updated_at

    # Wait a moment to ensure timestamp difference
    time.sleep(1)

    # Update the card
    card.front = 'Updated Front'
    db_session.commit()

    # Verify that updated_at has changed but created_at has not
    assert card.created_at == initial_created_at
    assert card.updated_at != initial_updated_at

def test_multiple_updates_change_timestamp(db_session, test_user):
    """Test that multiple updates to a card change the updated_at timestamp each time."""
    # Create a new card
    card = Card(
        front='Multiple Update Test Front',
        back='Multiple Update Test Back',
        user_id=test_user.id
    )

    # Save the card to the database
    db_session.add(card)
    db_session.commit()

    timestamps = []
    timestamps.append(card.updated_at)

    # Perform multiple updates with pauses between
    for i in range(3):
        time.sleep(1)  # Wait to ensure timestamp difference
        card.front = f'Updated Front {i}'
        db_session.commit()
        timestamps.append(card.updated_at)

    # Verify that each timestamp is different from the previous one
    for i in range(1, len(timestamps)):
        assert timestamps[i] != timestamps[i-1]

def test_created_at_not_changed_on_update(db_session, test_user):
    """Test that created_at timestamp is not changed when a card is updated."""
    # Create a new card
    card = Card(
        front='Created At Test Front',
        back='Created At Test Back',
        user_id=test_user.id
    )

    # Save the card to the database
    db_session.add(card)
    db_session.commit()

    # Store the initial created_at timestamp
    initial_created_at = card.created_at

    # Wait a moment to ensure timestamp difference
    time.sleep(1)

    # Update the card multiple times
    for i in range(3):
        card.front = f'Updated Front {i}'
        db_session.commit()

        # Verify that created_at has not changed
        assert card.created_at == initial_created_at
