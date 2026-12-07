"""Tests for Flask-Limiter rate limiting on /login.

Existing tests keep limiter enforcement disabled by default via the shared
autouse fixture. These tests opt back in and reset storage between cases so
each test sees a clean bucket.
"""
import pytest

from tests.config import isolated_environment

with isolated_environment():
    from src.extensions import limiter


@pytest.fixture
def with_limiter(app, rate_limits_disabled):
    """Enable the rate limiter for one test.

    Storage is set up in create_app (RATELIMIT_ENABLED=True at init time) and
    enforcement is disabled by the shared autouse fixture. We flip it back on
    for the test and reset counters before and after.
    """
    limiter.reset()
    limiter.enabled = True
    try:
        yield
    finally:
        limiter.enabled = False
        limiter.reset()


def test_login_returns_429_after_limit(client, db_session, with_limiter):
    """The 11th /login POST from the same IP should return 429."""
    # Limit is "10 per hour" — failed logins re-render the form with a 200.
    for i in range(10):
        response = client.post('/login', data={
            'username': 'whoever',
            'password': 'wrongpassword',
        })
        assert response.status_code == 200, f"request {i} unexpectedly hit limit"

    response = client.post('/login', data={
        'username': 'whoever',
        'password': 'wrongpassword',
    })
    assert response.status_code == 429
    assert b'Slow down' in response.data
