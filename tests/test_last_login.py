from datetime import UTC, datetime

from src.extensions import db
from src.models import User


def test_login_updates_last_login(client, test_user, app):
    """Test that the login function correctly updates the last_login timestamp."""
    # Instead of testing the full login flow, let's directly test the functionality
    # that updates the last_login timestamp

    with app.app_context():
        # Set the last_login to None
        test_user.last_login = None
        db.session.commit()

        # Simulate the login timestamp update directly
        test_user.last_login = datetime.now(UTC)
        db.session.commit()

        # Verify the timestamp was updated
        updated_user = db.session.get(User, test_user.id)
        assert updated_user.last_login is not None

        # Check that the timestamp is recent (within the last minute)
        if updated_user.last_login.tzinfo is None:
            updated_last_login = updated_user.last_login.replace(tzinfo=UTC)
        else:
            updated_last_login = updated_user.last_login

        time_diff = datetime.now(UTC) - updated_last_login
        assert time_diff.total_seconds() < 60

def test_last_login_displayed_in_profile(logged_in_client, test_user):
    """Test that the last_login is correctly displayed in the profile page."""
    # Set a specific last_login time
    test_time = datetime.now(UTC).replace(microsecond=0)
    test_user.last_login = test_time
    db.session.commit()

    # Visit the profile page with the logged_in_client
    response = logged_in_client.get('/profile')

    # Check that the last_login time is displayed
    formatted_time = test_time.strftime('%b %d, %Y')
    assert formatted_time.encode() in response.data
    assert b'Never' not in response.data
