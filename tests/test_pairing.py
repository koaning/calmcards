"""Device pairing: POST /api/v1/pair, /pair (browser), POST /api/v1/pair/poll.

The pair endpoints are always called without an Authorization header.
"""
import os
import re
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

import pytest
from werkzeug.middleware.proxy_fix import ProxyFix

from src.models import ApiKey, PairingRequest, User
from src.pairing import CODE_ALPHABET, generate_code, normalize_code
from tests.config import isolated_environment

with isolated_environment():
    from src.extensions import db, limiter

CODE_RE = re.compile(r'^[A-Z2-9]{4}-[A-Z2-9]{4}$')


def _start(client, **body):
    response = client.post('/api/v1/pair', json=body or None)
    assert response.status_code == 200
    return response.get_json()


def _poll(client, token):
    return client.post('/api/v1/pair/poll', json={'device_token': token})


def _expire(code):
    row = PairingRequest.query.filter_by(code=code).one()
    row.expires_at = row.expires_at - timedelta(seconds=601)
    db.session.commit()


# --- code helpers ---------------------------------------------------------

def test_generated_codes_avoid_ambiguous_characters():
    for _ in range(200):
        code = generate_code()
        assert CODE_RE.match(code)
        assert not set(code) & set('0O1I')
    assert not set('0O1I') & set(CODE_ALPHABET)


@pytest.mark.parametrize('raw,expected', [
    ('abcd-2345', 'ABCD-2345'),
    (' ABCD 2345 ', 'ABCD-2345'),
    ('abcd2345', 'ABCD-2345'),
    ('ABCD-0123', None),  # 0 and 1 are not in the alphabet
    ('ABC-234', None),
    ('', None),
    (None, None),
])
def test_normalize_code(raw, expected):
    assert normalize_code(raw) == expected


# --- start ----------------------------------------------------------------

def test_start_returns_protocol_shape(client, db_session):
    data = _start(client, device_name='Anbernic RG35XX')

    assert set(data) == {'code', 'device_token', 'pair_url', 'expires_in', 'interval'}
    assert CODE_RE.match(data['code'])
    assert len(data['device_token']) >= 32
    assert data['pair_url'] == f"http://localhost/pair?code={data['code']}"
    assert data['expires_in'] == 600
    assert data['interval'] == 3

    row = PairingRequest.query.one()
    assert row.device_name == 'Anbernic RG35XX'
    assert row.status == 'pending'
    assert data['device_token'] not in row.device_token_hash


def test_start_without_body_or_with_junk(client, db_session):
    assert client.post('/api/v1/pair').status_code == 200
    assert client.post('/api/v1/pair', data='not json', content_type='application/json').status_code == 200
    assert client.post('/api/v1/pair', json={'device_name': 42}).status_code == 200
    assert {r.device_name for r in PairingRequest.query.all()} == {None}


def test_pair_url_ignores_forwarded_headers_by_default(client, db_session):
    """With TRUSTED_PROXY_COUNT=0 a client can't steer the QR to another host."""
    response = client.post(
        '/api/v1/pair',
        headers={'X-Forwarded-Proto': 'https', 'X-Forwarded-Host': 'evil.example'},
    )
    data = response.get_json()
    assert data['pair_url'] == f"http://localhost/pair?code={data['code']}"


def test_pair_url_follows_trusted_proxy(app, client, db_session, monkeypatch):
    monkeypatch.setattr(app, 'wsgi_app', ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1))
    response = client.post(
        '/api/v1/pair',
        headers={'X-Forwarded-Proto': 'https', 'X-Forwarded-Host': 'cards.example.com:5731'},
    )
    data = response.get_json()
    assert data['pair_url'] == f"https://cards.example.com:5731/pair?code={data['code']}"


def test_pair_url_uses_configured_public_base_url(app, client, db_session, monkeypatch):
    """PUBLIC_BASE_URL overrides whatever host the request came in on."""
    monkeypatch.setitem(app.config, 'PUBLIC_BASE_URL', 'https://cards.example.com/')
    response = client.post('/api/v1/pair', base_url='http://127.0.0.1:8080')
    data = response.get_json()
    assert data['pair_url'] == f"https://cards.example.com/pair?code={data['code']}"
    # The client's QR encoder caps the URL at 106 bytes.
    assert len(data['pair_url'].encode()) <= 106


def _production_config(extra_env):
    env = {k: v for k, v in os.environ.items() if k not in {'TESTING', 'FLASK_ENV', 'FLASK_DEBUG', 'PUBLIC_BASE_URL'}}
    env.update(SECRET_KEY='x' * 32, DATABASE_URL='sqlite:///:memory:', **extra_env)
    script = (
        'from src.app import create_app; from werkzeug.middleware.proxy_fix import ProxyFix; '
        'app = create_app(); '
        'print(repr(app.config["PUBLIC_BASE_URL"]), isinstance(app.wsgi_app, ProxyFix))'
    )
    return subprocess.run(
        [sys.executable, '-c', script],
        cwd=Path(__file__).resolve().parent.parent, env=env, check=True, capture_output=True, text=True,
    ).stdout.strip()


def test_production_has_no_host_default_and_trusts_no_proxy():
    assert _production_config({}) == "'' False"


def test_trusted_proxy_count_enables_proxy_fix():
    assert _production_config({'TRUSTED_PROXY_COUNT': '1'}) == "'' True"


def test_non_ascii_device_name_round_trips(client, auth, test_user, db_session):
    name = 'CalmCards for LÖVE (Linux)'
    data = _start(client, device_name=name)
    auth.login()
    page = client.get(f"/pair?code={data['code']}")
    assert name.encode() in page.data
    client.post('/pair', data={'code': data['code'], 'action': 'approve', 'key_name': ''})
    response = _poll(client, data['device_token'])
    assert response.status_code == 200
    assert ApiKey.query.one().name == name


def test_revoked_paired_key_gets_401(client, auth, test_user, db_session):
    """The client re-pairs on 401, so a revoked key must return exactly that."""
    data = _start(client)
    auth.login()
    client.post('/pair', data={'code': data['code'], 'action': 'approve'})
    key = _poll(client, data['device_token']).get_json()['api_key']
    row = ApiKey.query.one()
    client.post(f'/profile/api-keys/{row.id}/revoke')
    response = client.get('/api/v1/review/due.json', headers={'Authorization': f'Bearer {key}'})
    assert response.status_code == 401


def test_start_purges_expired_requests(client, db_session):
    old = _start(client)
    _expire(old['code'])
    _start(client)
    assert PairingRequest.query.filter_by(code=old['code']).first() is None


# --- full flow ------------------------------------------------------------

def test_full_flow_approve_delivers_key_exactly_once(client, auth, test_user, db_session):
    data = _start(client, device_name='Anbernic RG35XX')

    pending = _poll(client, data['device_token'])
    assert pending.status_code == 202
    assert pending.get_json() == {'status': 'pending'}

    auth.login()
    page = client.get(f"/pair?code={data['code'].lower()}")
    assert page.status_code == 200
    assert b'Anbernic RG35XX' in page.data
    assert data['code'].encode() in page.data
    assert b'Approve' in page.data and b'Deny' in page.data

    approved_page = client.post('/pair', data={
        'code': data['code'], 'action': 'approve', 'key_name': 'Handheld',
    })
    assert approved_page.status_code == 200
    assert b'is paired' in approved_page.data
    # No key exists until the device collects it.
    assert ApiKey.query.count() == 0

    response = _poll(client, data['device_token'])
    assert response.status_code == 200
    body = response.get_json()
    assert body['status'] == 'approved'
    assert body['api_key'].startswith('rc_')
    assert response.headers['Cache-Control'] == 'no-store'

    [key_row] = ApiKey.query.all()
    assert key_row.user_id == test_user.id
    assert key_row.name == 'Handheld'
    assert PairingRequest.query.count() == 0

    # Consumed: a second poll never sees the key again.
    again = _poll(client, data['device_token'])
    assert again.status_code == 410
    assert again.get_json() == {'status': 'expired'}

    # And the delivered key actually works.
    tags = client.get('/api/v1/tags.json', headers={'Authorization': f"Bearer {body['api_key']}"})
    assert tags.status_code == 200


def test_approve_defaults_key_name_to_device_name(client, auth, test_user, db_session):
    data = _start(client, device_name='Anbernic RG35XX')
    auth.login()
    page = client.get(f"/pair?code={data['code']}")
    assert b'value="Anbernic RG35XX"' in page.data

    client.post('/pair', data={'code': data['code'], 'action': 'approve', 'key_name': ''})
    _poll(client, data['device_token'])
    assert ApiKey.query.one().name == 'Anbernic RG35XX'


def test_deny(client, auth, test_user, db_session):
    data = _start(client)
    auth.login()
    response = client.post('/pair', data={'code': data['code'], 'action': 'deny'})
    assert response.status_code == 200
    assert b'was not paired' in response.data

    for _ in range(2):
        denied = _poll(client, data['device_token'])
        assert denied.status_code == 403
        assert denied.get_json() == {'status': 'denied'}
    assert ApiKey.query.count() == 0

    # A denied code can't be approved afterwards.
    late = client.post('/pair', data={'code': data['code'], 'action': 'approve'})
    assert late.status_code == 404


def test_expired_pending_request(client, auth, test_user, db_session):
    data = _start(client)
    _expire(data['code'])

    assert _poll(client, data['device_token']).status_code == 410

    auth.login()
    page = client.get(f"/pair?code={data['code']}")
    assert page.status_code == 404
    assert b'invalid or has expired' in page.data
    assert client.post('/pair', data={'code': data['code'], 'action': 'approve'}).status_code == 404


def test_approved_but_expired_is_not_delivered(client, auth, test_user, db_session):
    data = _start(client)
    auth.login()
    client.post('/pair', data={'code': data['code'], 'action': 'approve'})
    _expire(data['code'])

    response = _poll(client, data['device_token'])
    assert response.status_code == 410
    assert ApiKey.query.count() == 0


@pytest.mark.parametrize('body', [{'device_token': 'nope'}, {}, None, {'device_token': 7}])
def test_poll_unknown_token_is_expired(client, db_session, body):
    response = client.post('/api/v1/pair/poll', json=body)
    assert response.status_code == 410
    assert response.get_json() == {'status': 'expired'}


def test_poll_if_user_was_deleted(client, auth, test_user, db_session):
    data = _start(client)
    auth.login()
    client.post('/pair', data={'code': data['code'], 'action': 'approve'})
    db_session.delete(db_session.get(User, test_user.id))
    db_session.commit()

    assert _poll(client, data['device_token']).status_code == 410
    assert ApiKey.query.count() == 0


# --- browser page ---------------------------------------------------------

def test_pair_page_requires_login_and_returns_with_code(client, test_user, db_session):
    data = _start(client)
    response = client.get(f"/pair?code={data['code']}")
    assert response.status_code == 302
    assert '/login' in response.location

    login = client.post(response.location, data={'username': 'testuser', 'password': 'password'})
    assert login.status_code == 302
    assert login.location.endswith(f"/pair?code={data['code']}")


def test_pair_page_without_code_shows_entry_form(client, auth, test_user, db_session):
    auth.login()
    page = client.get('/pair')
    assert page.status_code == 200
    assert b'Enter the code' in page.data
    assert b'name="code"' in page.data


def test_pair_page_escapes_device_name(client, auth, test_user, db_session):
    data = _start(client, device_name='<script>alert(1)</script>')
    auth.login()
    page = client.get(f"/pair?code={data['code']}")
    assert b'<script>alert(1)</script>' not in page.data
    assert b'&lt;script&gt;' in page.data


def test_pair_api_is_csrf_exempt(app, client, db_session, monkeypatch):
    monkeypatch.setitem(app.config, 'WTF_CSRF_ENABLED', True)
    monkeypatch.setitem(app.config, 'WTF_CSRF_CHECK_DEFAULT', True)
    monkeypatch.setitem(app.config, 'WTF_CSRF_METHODS', ['POST'])
    data = client.post('/api/v1/pair', json={}).get_json()
    assert 'code' in data
    assert client.post('/api/v1/pair/poll', json={'device_token': data['device_token']}).status_code == 202


# --- rate limiting --------------------------------------------------------

@pytest.fixture
def with_limiter(app, rate_limits_disabled):
    limiter.reset()
    limiter.enabled = True
    try:
        yield
    finally:
        limiter.enabled = False
        limiter.reset()


def test_pair_start_is_rate_limited(client, db_session, with_limiter):
    for i in range(30):
        assert client.post('/api/v1/pair').status_code == 200, f'request {i} hit limit early'
    assert client.post('/api/v1/pair').status_code == 429


def test_pair_poll_is_rate_limited(client, db_session, with_limiter):
    for i in range(120):
        assert _poll(client, 'x').status_code == 410, f'request {i} hit limit early'
    assert _poll(client, 'x').status_code == 429
