"""Tests for login failure feedback."""

from werkzeug.security import generate_password_hash

from src.models import User


def test_failed_login_shows_error_in_red(client, test_user):
    """A wrong password should show a red error message."""
    response = client.post('/login', data={
        'username': 'testuser',
        'password': 'wrongpassword',
    }, follow_redirects=True)
    assert b'Invalid username or password' in response.data
    assert b'text-red-600' in response.data


def test_failed_login_nonexistent_user(client):
    """A nonexistent username should show the same red error."""
    response = client.post('/login', data={
        'username': 'nobody',
        'password': 'whatever',
    }, follow_redirects=True)
    assert b'Invalid username or password' in response.data
    assert b'text-red-600' in response.data


def test_passwordless_user_login_shows_generic_error(client, db_session):
    """Legacy users without a password hash should not trigger a server error."""
    user = User(
        username='passwordless',
        password_hash=None,
    )
    db_session.add(user)
    db_session.commit()

    response = client.post('/login', data={
        'username': 'passwordless',
        'password': 'anything',
    }, follow_redirects=True)

    assert response.status_code == 200
    assert b'Invalid username or password' in response.data


def test_login_succeeds_with_correct_credentials(client, db_session):
    """A registered user can log in and lands on the practice page."""
    user = User(
        username='mixedcase',
        password_hash=generate_password_hash('password123'),
    )
    db_session.add(user)
    db_session.commit()

    response = client.post('/login', data={
        'username': 'mixedcase',
        'password': 'password123',
    }, follow_redirects=True)

    assert response.status_code == 200
    assert b'Profile' in response.data
