"""Hosted images in the device review API (/api/v1)."""
import io

import pytest
from flask import g
from PIL import Image
from werkzeug.security import generate_password_hash

from src.api_keys import create_api_key
from src.content.plain_text import hosted_image_hashes, markdown_to_plain_text
from src.media import process_image, store
from src.models import Card, Media, User


@pytest.fixture
def headers(test_user, db_session):
    _, key = create_api_key(test_user, 'Handheld')
    db_session.commit()
    return {'Authorization': f'Bearer {key}'}


def add_media(db_session, user, size=(1280, 720), color=(10, 120, 200), fmt='PNG'):
    buf = io.BytesIO()
    Image.new('RGB', size, color).save(buf, format=fmt)
    processed = process_image(buf.getvalue())
    sha = store(processed)
    db_session.add(Media(
        user_id=user.id, hash=sha, mime=processed.mime, bytes=len(processed.data),
        width=processed.width, height=processed.height,
        device_mime=processed.device_mime, device_width=processed.device_width,
        device_height=processed.device_height,
    ))
    db_session.commit()
    return sha


def other_user(db_session):
    user = User(username='someone-else', password_hash=generate_password_hash('pw'))
    db_session.add(user)
    db_session.commit()
    return user


def test_due_cards_list_hosted_images_and_drop_their_placeholder(client, headers, db_session, test_user):
    front_sha = add_media(db_session, test_user)
    back_sha = add_media(db_session, test_user, size=(300, 600), color=(200, 20, 20))
    db_session.add(Card(
        user_id=test_user.id,
        front=f'Which planet?\n\n![](/media/{front_sha})',
        back=f'![a diagram](/media/{back_sha})\n\nSaturn ![ext](https://example.com/x.png)',
    ))
    db_session.commit()

    card = client.get('/api/v1/review/due.json', headers=headers).get_json()['cards'][0]

    assert card['front_text'] == 'Which planet?'
    assert card['back_text'] == 'Saturn [image: ext]'  # external images keep their placeholder
    assert card['images'] == [
        {'side': 'front', 'hash': front_sha, 'width': 640, 'height': 360},
        {'side': 'back', 'hash': back_sha, 'width': 240, 'height': 480},
    ]


def test_cards_without_images_have_empty_list(client, headers, test_card):
    card = client.get('/api/v1/review/due.json', headers=headers).get_json()['cards'][0]
    assert card['images'] == []
    assert card['front_text'] == 'Test Front'


def test_unknown_or_foreign_media_is_not_listed(client, headers, db_session, test_user):
    foreign = add_media(db_session, other_user(db_session))
    db_session.add(Card(user_id=test_user.id, front=f'Q ![](/media/{foreign})', back='A'))
    db_session.commit()
    card = client.get('/api/v1/review/due.json', headers=headers).get_json()['cards'][0]
    assert card['images'] == []
    assert card['front_text'] == 'Q [image]'


def test_media_endpoint_serves_device_variant(client, headers, db_session, test_user):
    sha = add_media(db_session, test_user, size=(2000, 1500), fmt='JPEG')
    resp = client.get(f'/api/v1/media/{sha}?variant=device', headers=headers)
    assert resp.status_code == 200
    assert resp.mimetype == 'image/jpeg'
    assert Image.open(io.BytesIO(resp.data)).size == (640, 480)
    assert 'immutable' in resp.headers['Cache-Control']

    original = client.get(f'/api/v1/media/{sha}', headers=headers)
    assert Image.open(io.BytesIO(original.data)).size == (2000, 1500)


def test_media_endpoint_requires_api_key_and_ownership(client, headers, db_session, test_user, app):
    sha = add_media(db_session, test_user)
    assert client.get(f'/api/v1/media/{sha}?variant=device').status_code == 401
    assert client.get(f'/api/v1/media/{sha}', headers={'Authorization': 'Bearer nope'}).status_code == 401

    stranger = other_user(db_session)
    _, key = create_api_key(stranger, 'Other')
    db_session.commit()
    g.pop('_login_user', None)
    resp = client.get(f'/api/v1/media/{sha}?variant=device', headers={'Authorization': f'Bearer {key}'})
    assert resp.status_code == 404
    assert resp.get_json() == {'error': 'Image not found'}


@pytest.mark.parametrize('bad', ['abc', 'f' * 63, 'F' * 64])
def test_media_endpoint_rejects_bad_hashes(client, headers, bad):
    assert client.get(f'/api/v1/media/{bad}', headers=headers).status_code == 404


def test_hosted_image_hashes_markdown_and_html():
    a, b = 'a' * 64, 'b' * 64
    md = f'![x](/media/{a}) <img src="/media/{b}" alt="y"> ![again](/media/{a} "title") ![e](https://x/media/{b})'
    assert hosted_image_hashes(md) == [a, b]


@pytest.mark.parametrize('markdown, hosted, expected', [
    (f'Q\n\n![](/media/{"c" * 64})\n\nmore', {'c' * 64}, 'Q\n\nmore'),
    (f'![](/media/{"c" * 64})', set(), '[image]'),
    ('![cat](https://example.com/cat.png)', {'c' * 64}, '[image: cat]'),
])
def test_plain_text_drops_only_hosted_images(markdown, hosted, expected):
    assert markdown_to_plain_text(markdown, hosted=hosted) == expected


def png_bytes(size=(800, 600), color=(30, 160, 90)):
    buf = io.BytesIO()
    Image.new('RGB', size, color).save(buf, format='PNG')
    return buf.getvalue()


def upload(client, headers, data, name='diagram.png'):
    return client.post(
        '/api/v1/media',
        headers=headers,
        data={'file': (io.BytesIO(data), name)},
        content_type='multipart/form-data',
    )


def test_upload_returns_markdown_usable_in_a_card(client, headers, db_session, test_user):
    resp = upload(client, headers, png_bytes())
    assert resp.status_code == 201
    body = resp.get_json()
    sha = body['hash']
    assert body['markdown'] == f'![](/media/{sha})'
    assert body['url'] == f'/media/{sha}'
    assert (body['mime'], body['width'], body['height']) == ('image/png', 800, 600)
    assert Media.query.filter_by(user_id=test_user.id, hash=sha).count() == 1

    created = client.post(
        '/api/v1/cards.json', headers=headers,
        json={'front': f'Which shape?\n\n{body["markdown"]}', 'back': 'A rectangle'},
    )
    assert created.status_code == 201
    card = client.get('/api/v1/review/due.json', headers=headers).get_json()['cards'][0]
    assert card['images'] == [{'side': 'front', 'hash': sha, 'width': 640, 'height': 480}]
    assert client.get(f'/api/v1/media/{sha}', headers=headers).status_code == 200


def test_upload_same_image_twice_dedupes(client, headers, test_user):
    first = upload(client, headers, png_bytes()).get_json()
    second = upload(client, headers, png_bytes(), name='again.png').get_json()
    assert first['hash'] == second['hash']
    assert Media.query.filter_by(user_id=test_user.id).count() == 1


def test_upload_requires_api_key(client, test_user):
    resp = client.post(
        '/api/v1/media', data={'file': (io.BytesIO(png_bytes()), 'x.png')}, content_type='multipart/form-data',
    )
    assert resp.status_code == 401
    assert Media.query.count() == 0


def test_upload_rejects_missing_file(client, headers):
    resp = client.post('/api/v1/media', headers=headers, data={}, content_type='multipart/form-data')
    assert resp.status_code == 400


def test_upload_rejects_non_images(client, headers):
    resp = upload(client, headers, b'not an image at all', name='notes.txt')
    assert resp.status_code == 415
    assert 'error' in resp.get_json()


def test_upload_rejects_too_large(client, headers, app):
    app.config['MEDIA_MAX_BYTES'], original = 100, app.config['MEDIA_MAX_BYTES']
    try:
        resp = upload(client, headers, png_bytes())
    finally:
        app.config['MEDIA_MAX_BYTES'] = original
    assert resp.status_code == 413
