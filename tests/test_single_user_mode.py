"""Single-user mode signs every request in as the named user."""
import pytest
from werkzeug.security import generate_password_hash

from src.app import SINGLE_USER_SESSION_CONFIG
from src.models import User


@pytest.fixture
def single_user_mode(app, monkeypatch, test_user):
    monkeypatch.setitem(app.config, 'SINGLE_USER_ID', test_user.id)
    for key, value in SINGLE_USER_SESSION_CONFIG.items():
        monkeypatch.setitem(app.config, key, value)


def test_off_by_default(client, test_user):
    response = client.get('/practice')

    assert response.status_code == 302
    assert '/login' in response.location


def test_owner_is_signed_in_without_a_password(client, test_user, single_user_mode):
    response = client.get('/practice')

    assert response.status_code == 200
    assert b'Logout' not in response.data


def test_owner_stays_signed_in_once_the_session_holds_a_csrf_token(client, test_user, single_user_mode):
    # Strong session protection would reject a session that has data but no
    # login fingerprint, so the second page view would look anonymous.
    with client.session_transaction() as sess:
        sess['csrf_token'] = 'token'

    response = client.get('/practice')

    assert response.status_code == 200


def test_login_page_redirects_to_practice(client, test_user, single_user_mode):
    response = client.get('/login')

    assert response.status_code == 302
    assert response.location.endswith('/practice')


def test_writes_are_attributed_to_the_owner(client, test_user, single_user_mode, db_session):
    response = client.post('/profile/api-keys', data={'name': 'laptop'})

    assert response.status_code == 302
    assert [key.name for key in db_session.get(User, test_user.id).api_keys] == ['laptop']


def test_signs_in_the_named_user_even_when_others_exist(client, test_user, single_user_mode, db_session):
    other = User(username='aaa-first', password_hash=generate_password_hash('password'))
    db_session.add(other)
    db_session.commit()

    client.post('/profile/api-keys', data={'name': 'laptop'})

    assert [key.name for key in db_session.get(User, test_user.id).api_keys] == ['laptop']
    assert db_session.get(User, other.id).api_keys == []


def test_fails_closed_when_the_named_user_is_gone(client, test_user, single_user_mode, db_session):
    db_session.delete(test_user)
    db_session.commit()

    response = client.get('/practice')

    assert response.status_code == 302
    assert '/login' in response.location
