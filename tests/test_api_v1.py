"""Tests for the API-key authenticated v1 API."""
import re

from werkzeug.security import check_password_hash

from src.api_keys import create_api_key
from src.models import ApiKey, Card, Tag, User

KEY_RE = rb'rc_[0-9a-f]{16}_[A-Za-z0-9_-]+'


def _issue_api_key(user, db_session, name='Test'):
    _, key = create_api_key(user, name)
    db_session.commit()
    return key


def _auth_headers(key):
    return {'Authorization': f'Bearer {key}'}


def _extract_api_key(response):
    return re.search(KEY_RE, response.data).group(0).decode()


def _keys(user_id):
    return ApiKey.query.filter_by(user_id=user_id).order_by(ApiKey.id).all()


def test_profile_creates_named_api_key_once(logged_in_client, test_user, db_session):
    response = logged_in_client.post('/profile/api-keys', data={'name': 'Laptop'}, follow_redirects=True)

    assert response.status_code == 200
    key = _extract_api_key(response)

    [row] = _keys(test_user.id)
    assert row.name == 'Laptop'
    assert row.lookup in key
    assert row.key_hash != key
    assert check_password_hash(row.key_hash, key)

    response = logged_in_client.get('/profile')
    assert key.encode() not in response.data
    assert b'Laptop' in response.data
    assert b'Never used' in response.data


def test_profile_blank_name_falls_back_to_default(logged_in_client, test_user, db_session):
    logged_in_client.post('/profile/api-keys', data={'name': '   '})
    [row] = _keys(test_user.id)
    assert row.name == 'API key'


def test_profile_htmx_creates_api_key_partial_once(logged_in_client, test_user, db_session):
    response = logged_in_client.post(
        '/profile/api-keys', data={'name': 'Handheld'}, headers={'HX-Request': 'true'},
    )

    assert response.status_code == 200
    assert response.location is None
    assert b'id="profile-api-key-panel"' in response.data
    assert b'<!doctype html>' not in response.data
    assert b'Your profile' not in response.data
    assert b'Copy API key' in response.data
    assert b'navigator.clipboard.writeText' in response.data
    assert b'x-ref="apiKey"' in response.data
    assert b'Handheld' in response.data

    key = _extract_api_key(response)
    [row] = _keys(test_user.id)
    assert check_password_hash(row.key_hash, key)

    response = logged_in_client.get('/profile')
    assert key.encode() not in response.data


def test_profile_multiple_keys_all_work(logged_in_client, test_user, db_session):
    first_key = _extract_api_key(logged_in_client.post('/profile/api-keys', data={'name': 'One'}, follow_redirects=True))
    second_key = _extract_api_key(logged_in_client.post('/profile/api-keys', data={'name': 'Two'}, follow_redirects=True))

    assert first_key != second_key
    assert [k.name for k in _keys(test_user.id)] == ['One', 'Two']
    assert logged_in_client.get('/api/v1/tags.json', headers=_auth_headers(first_key)).status_code == 200
    assert logged_in_client.get('/api/v1/tags.json', headers=_auth_headers(second_key)).status_code == 200

    page = logged_in_client.get('/profile').data
    assert page.count(b'data-testid="api-key-row"') == 2


def test_api_key_use_updates_only_that_keys_last_used(client, test_user, db_session):
    used = _issue_api_key(test_user, db_session, name='Used')
    _issue_api_key(test_user, db_session, name='Idle')

    assert client.get('/api/v1/tags.json', headers=_auth_headers(used)).status_code == 200

    by_name = {k.name: k for k in _keys(test_user.id)}
    db_session.refresh(by_name['Used'])
    assert by_name['Used'].last_used_at is not None
    assert by_name['Idle'].last_used_at is None


def test_profile_revoke_only_invalidates_that_key(logged_in_client, test_user, db_session):
    keep = _issue_api_key(test_user, db_session, name='Keep')
    drop = _issue_api_key(test_user, db_session, name='Drop')
    drop_row = next(k for k in _keys(test_user.id) if k.name == 'Drop')

    response = logged_in_client.post(f'/profile/api-keys/{drop_row.id}/revoke', follow_redirects=True)

    assert response.status_code == 200
    assert [k.name for k in _keys(test_user.id)] == ['Keep']
    assert logged_in_client.get('/api/v1/tags.json', headers=_auth_headers(drop)).status_code == 401
    assert logged_in_client.get('/api/v1/tags.json', headers=_auth_headers(keep)).status_code == 200


def test_profile_htmx_revoke_returns_updated_panel(logged_in_client, test_user, db_session):
    key = _issue_api_key(test_user, db_session)
    [row] = _keys(test_user.id)

    response = logged_in_client.post(f'/profile/api-keys/{row.id}/revoke', headers={'HX-Request': 'true'})

    assert response.status_code == 200
    assert response.location is None
    assert b'id="profile-api-key-panel"' in response.data
    assert b'No API keys yet' in response.data
    assert b'Copy API key' not in response.data
    assert b'/revoke' not in response.data
    assert b'<!doctype html>' not in response.data

    assert _keys(test_user.id) == []
    assert logged_in_client.get('/api/v1/tags.json', headers=_auth_headers(key)).status_code == 401


def test_profile_cannot_revoke_another_users_key(logged_in_client, test_user, db_session):
    other = User(username='other', password_hash='hash')
    db_session.add(other)
    db_session.flush()
    other_key = _issue_api_key(other, db_session)
    [other_row] = _keys(other.id)

    response = logged_in_client.post(f'/profile/api-keys/{other_row.id}/revoke')

    assert response.status_code == 404
    assert len(_keys(other.id)) == 1
    assert logged_in_client.get('/api/v1/tags.json', headers=_auth_headers(other_key)).status_code == 200


def test_api_v1_requires_bearer_key_even_for_logged_in_sessions(logged_in_client):
    response = logged_in_client.get('/api/v1/cards.json')

    assert response.status_code == 401
    assert response.get_json() == {'error': 'Invalid or missing API key'}


def test_api_v1_card_crud_json_and_markdown(client, test_user, db_session):
    key = _issue_api_key(test_user, db_session)

    create_response = client.post(
        '/api/v1/cards.json',
        json={
            'card_uuid': 'api-card-1',
            'front': '# Front',
            'back': '**Back**',
            'tags': ['Python', 'api'],
        },
        headers=_auth_headers(key),
    )

    assert create_response.status_code == 201
    created = create_response.get_json()['card']
    assert created['card_uuid'] == 'api-card-1'
    assert created['front'] == '# Front'
    assert created['tags'] == ['api', 'python']

    list_response = client.get('/api/v1/cards.json?search=%23python', headers=_auth_headers(key))
    assert list_response.status_code == 200
    assert [card['card_uuid'] for card in list_response.get_json()['cards']] == ['api-card-1']

    patch_response = client.patch(
        '/api/v1/cards/api-card-1.json',
        json={'back': 'Updated **markdown**', 'flagged': True, 'tags': ['markdown']},
        headers=_auth_headers(key),
    )
    assert patch_response.status_code == 200
    patched = patch_response.get_json()['card']
    assert patched['back'] == 'Updated **markdown**'
    assert patched['flagged'] is True
    assert patched['tags'] == ['markdown']

    markdown_response = client.get('/api/v1/cards/api-card-1.md', headers=_auth_headers(key))
    assert markdown_response.status_code == 200
    assert markdown_response.mimetype == 'text/markdown'
    assert b'"card_uuid": "api-card-1"' in markdown_response.data
    assert b'# Front' in markdown_response.data
    assert b'Updated **markdown**' in markdown_response.data

    delete_response = client.delete('/api/v1/cards/api-card-1.json', headers=_auth_headers(key))
    assert delete_response.status_code == 200
    assert delete_response.get_json() == {'success': True, 'count': 1}
    assert Card.query.filter_by(user_id=test_user.id, card_uuid='api-card-1').first() is None


def test_api_v1_card_ownership_is_scoped_by_key(client, test_user, db_session):
    owner_key = _issue_api_key(test_user, db_session)
    card = Card(front='mine', back='secret', user_id=test_user.id, card_uuid='owned-card')
    db_session.add(card)

    other = User(username='other', password_hash='hash')
    db_session.add(other)
    db_session.flush()
    other_key = _issue_api_key(other, db_session)

    assert client.get('/api/v1/cards/owned-card.json', headers=_auth_headers(owner_key)).status_code == 200
    assert client.get('/api/v1/cards/owned-card.json', headers=_auth_headers(other_key)).status_code == 404


def test_api_v1_tags_returns_sorted_attached_tags(client, test_user, db_session):
    key = _issue_api_key(test_user, db_session)
    tags = [Tag(name=name, user_id=test_user.id) for name in ('zebra', 'apple', 'orphan')]
    db_session.add_all(tags)
    db_session.flush()
    card = Card(front='Q', back='A', user_id=test_user.id)
    card.tags.extend(tags[:2])
    db_session.add(card)
    db_session.commit()

    response = client.get('/api/v1/tags.json', headers=_auth_headers(key))

    assert response.status_code == 200
    assert response.get_json() == {'tags': ['apple', 'zebra']}


def test_docs_include_api_reference(logged_in_client):
    response = logged_in_client.get('/docs/api')

    assert response.status_code == 200
    assert b'/api/v1/cards.json' in response.data
    assert b'Authorization: Bearer' in response.data
