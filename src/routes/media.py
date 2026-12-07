"""Hosted card images: upload (session + CSRF) and owner-only serving.

Cards reference images as plain Markdown, ``![](/media/<sha256>)``. Images are
private like the cards themselves: only a user with a ``Media`` row for the
hash may fetch it; everyone else gets 404 (anonymous: 401).
"""
from flask import Blueprint, abort, current_app, jsonify, request, send_file
from flask_login import current_user
from sqlalchemy.exc import IntegrityError

from src.extensions import db, limiter
from src.media import HASH_RE, InvalidImage, media_path, process_image, store
from src.models import Media

media_bp = Blueprint('media', __name__)

# Content-addressed, so a URL's bytes never change. "private": the response
# depends on the login cookie, so shared caches must not keep it.
IMMUTABLE_CACHE = 'private, max-age=31536000, immutable'


def _error(message, status):
    return jsonify({'success': False, 'error': message}), status


@media_bp.route('/media', methods=['POST'])
@limiter.limit('60 per minute')
def upload_media():
    if not current_user.is_authenticated:
        return _error('Login required.', 401)

    upload = request.files.get('file')
    if upload is None or not upload.filename:
        return _error('No file uploaded.', 400)

    max_bytes = current_app.config['MEDIA_MAX_BYTES']
    data = upload.stream.read(max_bytes + 1)
    if len(data) > max_bytes:
        return _error(f'Image is larger than {max_bytes // (1024 * 1024)} MB.', 413)

    try:
        media = save_image(current_user.id, data)
    except InvalidImage as exc:
        return _error(str(exc), 415)

    return jsonify({'success': True, **media_json(media)}), 201


def save_image(user_id, data):
    """Sanitise ``data``, store it, and return the user's ``Media`` row for it.

    Raises InvalidImage for anything that isn't an acceptable image. Uploading
    the same image twice returns the existing row.
    """
    processed = process_image(data)
    sha = store(processed)
    media = Media.query.filter_by(user_id=user_id, hash=sha).first()
    if media is None:
        media = Media(
            user_id=user_id,
            hash=sha,
            mime=processed.mime,
            bytes=len(processed.data),
            width=processed.width,
            height=processed.height,
            device_mime=processed.device_mime,
            device_width=processed.device_width,
            device_height=processed.device_height,
        )
        db.session.add(media)
        try:
            db.session.commit()
        except IntegrityError:  # the same image uploaded twice concurrently
            db.session.rollback()
            media = Media.query.filter_by(user_id=user_id, hash=sha).one()
    return media


def media_json(media):
    """Describe an uploaded image, including the Markdown that embeds it in a card."""
    url = f'/media/{media.hash}'
    return {
        'hash': media.hash,
        'url': url,
        'markdown': f'![]({url})',
        'mime': media.mime,
        'width': media.width,
        'height': media.height,
    }


def send_media(media, variant=None):
    """Return the stored file for ``media`` with immutable cache headers."""
    path = media_path(media.hash, variant)
    if not path.is_file():
        abort(404)
    mime = media.device_mime if variant == 'device' else media.mime
    etag = f'{media.hash}.device' if variant == 'device' else media.hash
    if request.if_none_match.contains(etag):
        response = current_app.response_class(status=304)
    else:
        response = send_file(path, mimetype=mime, conditional=False, etag=False, max_age=None)
        response.set_etag(etag)
    response.headers['Cache-Control'] = IMMUTABLE_CACHE
    response.headers['Content-Security-Policy'] = "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'"
    response.headers['Content-Disposition'] = 'inline'
    return response


def owned_media_or_404(user_id, sha):
    if not HASH_RE.match(sha):
        abort(404)
    media = Media.query.filter_by(user_id=user_id, hash=sha).first()
    if media is None:
        abort(404)
    return media


@media_bp.route('/media/<sha>', methods=['GET'])
def serve_media(sha):
    if not current_user.is_authenticated:
        abort(401)
    media = owned_media_or_404(current_user.id, sha)
    variant = 'device' if request.args.get('variant') == 'device' else None
    return send_media(media, variant)
