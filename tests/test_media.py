"""Hosted card images: upload validation, metadata stripping, access control."""
import hashlib
import io

import pytest
from flask import g
from PIL import Image
from PIL.PngImagePlugin import PngInfo
from werkzeug.security import generate_password_hash

from src.media import media_path
from src.models import Card, Media, User
from src.sanitize import sanitize_card_content


def make_image(fmt='PNG', size=(800, 600), color=(200, 30, 30), mode='RGB', **save_kwargs):
    img = Image.new(mode, size, color)
    buf = io.BytesIO()
    img.save(buf, format=fmt, **save_kwargs)
    return buf.getvalue()


def jpeg_with_exif():
    exif = Image.Exif()
    exif[0x010F] = 'SecretCameraMaker'   # Make
    exif[0x0131] = 'GPS-ish software'    # Software
    return make_image('JPEG', exif=exif.tobytes())


def fresh_client(app):
    """A second, independent client.

    logged_in_client's login_user() leaves the user cached on the shared app
    context's ``g``; drop it so this client authenticates on its own.
    """
    g.pop('_login_user', None)
    return app.test_client()


def upload(client, data, filename='pic.png'):
    return client.post(
        '/media',
        data={'file': (io.BytesIO(data), filename)},
        content_type='multipart/form-data',
    )


def test_upload_png_happy_path(logged_in_client, test_user, app):
    resp = upload(logged_in_client, make_image('PNG'))
    assert resp.status_code == 201
    body = resp.get_json()
    sha = body['hash']
    assert body['url'] == f'/media/{sha}'
    assert body['markdown'] == f'![](/media/{sha})'
    assert (body['width'], body['height']) == (800, 600)

    media = Media.query.filter_by(user_id=test_user.id).one()
    assert media.hash == sha
    assert media.mime == 'image/png'
    assert (media.width, media.height) == (800, 600)
    stored = media_path(sha).read_bytes()
    assert hashlib.sha256(stored).hexdigest() == sha
    assert media.bytes == len(stored)

    got = logged_in_client.get(body['url'])
    assert got.status_code == 200
    assert got.mimetype == 'image/png'
    assert got.data == stored
    assert 'immutable' in got.headers['Cache-Control']
    assert 'private' in got.headers['Cache-Control']
    assert got.headers['X-Content-Type-Options'] == 'nosniff'


@pytest.mark.parametrize(('fmt', 'mime', 'kwargs'), [
    ('JPEG', 'image/jpeg', {}),
    ('WEBP', 'image/webp', {}),
    ('GIF', 'image/gif', {}),
])
def test_upload_accepts_supported_formats(logged_in_client, test_user, fmt, mime, kwargs):
    resp = upload(logged_in_client, make_image(fmt, **kwargs), f'x.{fmt.lower()}')
    assert resp.status_code == 201, resp.get_json()
    assert resp.get_json()['mime'] == mime


def test_conditional_get_returns_304(logged_in_client, test_user):
    sha = upload(logged_in_client, make_image()).get_json()['hash']
    resp = logged_in_client.get(f'/media/{sha}', headers={'If-None-Match': f'"{sha}"'})
    assert resp.status_code == 304


def test_rejects_too_large(logged_in_client, test_user, app):
    data = b'\x89PNG\r\n\x1a\n' + b'\0' * (app.config['MEDIA_MAX_BYTES'] + 10)
    resp = upload(logged_in_client, data)
    assert resp.status_code == 413
    assert Media.query.count() == 0


@pytest.mark.parametrize(('payload', 'name'), [
    (b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>', 'x.svg'),
    (b'GIF89a not really a gif', 'x.gif'),
    (b'%PDF-1.4 hello', 'x.pdf'),
    (b'\x89PNG\r\n\x1a\n' + b'garbage' * 20, 'x.png'),
])
def test_rejects_non_images(logged_in_client, test_user, payload, name):
    resp = upload(logged_in_client, payload, name)
    assert resp.status_code == 415
    assert resp.get_json()['success'] is False
    assert Media.query.count() == 0


def test_rejects_unsupported_decodable_format(logged_in_client, test_user):
    resp = upload(logged_in_client, make_image('BMP'), 'x.bmp')
    assert resp.status_code == 415


def test_rejects_missing_file(logged_in_client, test_user):
    resp = logged_in_client.post('/media', data={}, content_type='multipart/form-data')
    assert resp.status_code == 400


def test_exif_is_stripped(logged_in_client, test_user):
    original = jpeg_with_exif()
    assert b'SecretCameraMaker' in original
    sha = upload(logged_in_client, original, 'x.jpg').get_json()['hash']
    for variant in (None, 'device'):
        stored = media_path(sha, variant).read_bytes()
        assert b'SecretCameraMaker' not in stored
        assert not Image.open(io.BytesIO(stored)).getexif()


def test_png_text_chunks_are_stripped(logged_in_client, test_user):
    info = PngInfo()
    info.add_text('Comment', 'private-note-xyz')
    sha = upload(logged_in_client, make_image('PNG', pnginfo=info)).get_json()['hash']
    assert b'private-note-xyz' not in media_path(sha).read_bytes()


def test_exif_orientation_is_applied_before_stripping(logged_in_client, test_user):
    exif = Image.Exif()
    exif[0x0112] = 6  # rotate 90° CW on display
    data = make_image('JPEG', size=(400, 200), exif=exif.tobytes())
    body = upload(logged_in_client, data, 'x.jpg').get_json()
    assert (body['width'], body['height']) == (200, 400)


def test_dedupe_same_image_stored_once(logged_in_client, test_user, app):
    data = make_image()
    first = upload(logged_in_client, data).get_json()
    second = upload(logged_in_client, data).get_json()
    assert first['hash'] == second['hash']
    assert Media.query.filter_by(user_id=test_user.id).count() == 1
    shard = media_path(first['hash']).parent
    assert sorted(p.name for p in shard.iterdir() if p.name.startswith(first['hash'])) == [
        first['hash'], f"{first['hash']}.device",
    ]


def test_device_variant_fits_640x480(logged_in_client, test_user):
    sha = upload(logged_in_client, make_image('PNG', size=(2000, 1000))).get_json()['hash']
    media = Media.query.filter_by(hash=sha).one()
    device = Image.open(media_path(sha, 'device'))
    assert device.format == 'PNG'
    assert device.size == (640, 320)
    assert (media.device_width, media.device_height) == (640, 320)

    resp = logged_in_client.get(f'/media/{sha}?variant=device')
    assert resp.status_code == 200
    assert resp.mimetype == 'image/png'


def test_device_variant_never_upscales(logged_in_client, test_user):
    sha = upload(logged_in_client, make_image('PNG', size=(100, 50))).get_json()['hash']
    assert Image.open(media_path(sha, 'device')).size == (100, 50)


def test_device_variant_for_photo_is_jpeg(logged_in_client, test_user):
    sha = upload(logged_in_client, make_image('JPEG', size=(1200, 1600)), 'x.jpg').get_json()['hash']
    device = Image.open(media_path(sha, 'device'))
    assert device.format == 'JPEG'
    assert device.size == (360, 480)


def test_device_variant_for_webp_and_animated_gif_is_still_png_or_jpeg(logged_in_client, test_user):
    frames = [Image.new('RGB', (300, 300), c) for c in ((255, 0, 0), (0, 255, 0), (0, 0, 255))]
    buf = io.BytesIO()
    frames[0].save(buf, format='GIF', save_all=True, append_images=frames[1:], duration=100, loop=0)
    sha = upload(logged_in_client, buf.getvalue(), 'anim.gif').get_json()['hash']

    original = Image.open(media_path(sha))
    assert original.format == 'GIF'
    assert original.n_frames == 3  # animation is kept for the web
    device = Image.open(media_path(sha, 'device'))
    assert device.format == 'PNG'
    assert getattr(device, 'n_frames', 1) == 1

    sha = upload(logged_in_client, make_image('WEBP', size=(900, 900)), 'x.webp').get_json()['hash']
    assert Image.open(media_path(sha, 'device')).format in ('PNG', 'JPEG')


def test_anonymous_upload_and_fetch_are_refused(client, db_session, test_user):
    assert upload(client, make_image()).status_code == 401
    assert client.get('/media/' + 'a' * 64).status_code == 401


def test_anonymous_cannot_fetch_existing_media(logged_in_client, test_user, app):
    sha = upload(logged_in_client, make_image()).get_json()['hash']
    with fresh_client(app) as anon:
        assert anon.get(f'/media/{sha}').status_code == 401


def test_other_user_gets_404(logged_in_client, test_user, db_session, app):
    sha = upload(logged_in_client, make_image()).get_json()['hash']
    db_session.add(User(username='mallory', password_hash=generate_password_hash('pw')))
    db_session.commit()
    with fresh_client(app) as other:
        other.post('/login', data={'username': 'mallory', 'password': 'pw'})
        assert other.get(f'/media/{sha}').status_code == 404
        assert other.get(f'/media/{sha}?variant=device').status_code == 404


def test_same_image_from_two_users_shares_file_but_not_access(logged_in_client, test_user, db_session, app):
    data = make_image()
    sha = upload(logged_in_client, data).get_json()['hash']
    db_session.add(User(username='other', password_hash=generate_password_hash('pw')))
    db_session.commit()
    with fresh_client(app) as other:
        other.post('/login', data={'username': 'other', 'password': 'pw'})
        assert upload(other, data).get_json()['hash'] == sha
        assert other.get(f'/media/{sha}').status_code == 200
    assert Media.query.filter_by(hash=sha).count() == 2


@pytest.mark.parametrize('bad', ['abc', '../../etc/passwd', 'A' * 64, 'g' * 64])
def test_invalid_hashes_404(logged_in_client, test_user, bad):
    assert logged_in_client.get(f'/media/{bad}').status_code == 404


def test_sanitizer_keeps_relative_media_images():
    md = '![](/media/' + 'a' * 64 + ')'
    assert sanitize_card_content(md) == md
    html = '<img src="/media/' + 'b' * 64 + '" alt="x">'
    assert 'src="/media/' + 'b' * 64 + '"' in sanitize_card_content(html)


def test_card_with_media_markdown_round_trips(logged_in_client, test_user):
    sha = upload(logged_in_client, make_image()).get_json()['hash']
    front = f'What is this?\n\n![](/media/{sha})'
    resp = logged_in_client.post('/api/cards', data={'front': front, 'back': 'red'})
    assert resp.status_code in (200, 201)
    assert Card.query.filter_by(user_id=test_user.id).one().front == front


def test_gif_comment_and_webp_exif_are_stripped(logged_in_client, test_user):
    gif = make_image('GIF', comment=b'secret-gif-comment')
    assert b'secret-gif-comment' in gif
    sha = upload(logged_in_client, gif, 'x.gif').get_json()['hash']
    assert b'secret-gif-comment' not in media_path(sha).read_bytes()

    frames = [Image.new('RGB', (50, 50), c) for c in ((255, 0, 0), (0, 0, 255))]
    buf = io.BytesIO()
    frames[0].save(buf, format='GIF', save_all=True, append_images=frames[1:], comment=b'anim-comment-xyz')
    assert b'anim-comment-xyz' in buf.getvalue()
    sha = upload(logged_in_client, buf.getvalue(), 'a.gif').get_json()['hash']
    assert b'anim-comment-xyz' not in media_path(sha).read_bytes()

    exif = Image.Exif()
    exif[0x010F] = 'WebpCameraMaker'
    webp = make_image('WEBP', exif=exif.tobytes())
    assert b'WebpCameraMaker' in webp
    sha = upload(logged_in_client, webp, 'x.webp').get_json()['hash']
    assert b'WebpCameraMaker' not in media_path(sha).read_bytes()
