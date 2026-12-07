"""Device pairing (a small OAuth-style device-code flow).

1. A device calls ``start_pairing`` and shows the returned code / URL as a QR.
2. The user opens ``/pair?code=...`` while logged in and approves or denies.
3. The device polls with its ``device_token``. After approval the first poll
   mints a new API key, returns it, and deletes the request, so the key is
   delivered exactly once and its plaintext is never stored.
"""
import hashlib
import re
import secrets
from datetime import UTC, datetime, timedelta

from flask import current_app, request

from src.api_keys import create_api_key, normalize_api_key_name
from src.extensions import db
from src.models import PairingRequest, User

PAIRING_TTL_SECONDS = 600
POLL_INTERVAL_SECONDS = 3
DEVICE_NAME_MAX_LENGTH = 100
DEFAULT_DEVICE_KEY_NAME = 'Paired device'

# No 0/O or 1/I, so a code read off a small screen can be typed back reliably.
CODE_ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
CODE_HALF_LENGTH = 4

STATUS_PENDING = 'pending'
STATUS_APPROVED = 'approved'
STATUS_DENIED = 'denied'


def _now():
    # SQLite hands back naive datetimes; store and compare naive UTC throughout.
    return datetime.now(UTC).replace(tzinfo=None)


def _hash_token(token):
    # The token is 256 bits of randomness, so a fast hash is enough (and it
    # makes the hash directly indexable, unlike a salted password hash).
    return hashlib.sha256(token.encode()).hexdigest()


def generate_code():
    chars = ''.join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_HALF_LENGTH * 2))
    return f'{chars[:CODE_HALF_LENGTH]}-{chars[CODE_HALF_LENGTH:]}'


def normalize_code(raw):
    """Turn user input like ``abcd 1234`` into ``ABCD-1234``; None if malformed."""
    chars = re.sub(r'[^A-Za-z0-9]', '', raw or '').upper()
    if len(chars) != CODE_HALF_LENGTH * 2 or any(c not in CODE_ALPHABET for c in chars):
        return None
    return f'{chars[:CODE_HALF_LENGTH]}-{chars[CODE_HALF_LENGTH:]}'


def normalize_device_name(raw):
    if not isinstance(raw, str):
        return None
    name = ' '.join(raw.split())[:DEVICE_NAME_MAX_LENGTH]
    return name or None


def public_base_url():
    """External origin used in links handed to devices.

    ``PUBLIC_BASE_URL`` wins when configured. Otherwise use the request's
    scheme and host, which ProxyFix corrects from X-Forwarded-* headers when
    ``TRUSTED_PROXY_COUNT`` says a proxy is in front.
    """
    configured = (current_app.config.get('PUBLIC_BASE_URL') or '').strip()
    if configured:
        return configured.rstrip('/')
    return f'{request.scheme}://{request.host}'


def purge_expired():
    PairingRequest.query.filter(PairingRequest.expires_at <= _now()).delete()


def start_pairing(device_name=None):
    """Create a pairing request. Returns ``(row, device_token)``; caller commits."""
    purge_expired()
    code = generate_code()
    while PairingRequest.query.filter_by(code=code).first() is not None:
        code = generate_code()

    token = secrets.token_urlsafe(32)
    now = _now()
    row = PairingRequest(
        code=code,
        device_token_hash=_hash_token(token),
        device_name=normalize_device_name(device_name),
        status=STATUS_PENDING,
        created_at=now,
        expires_at=now + timedelta(seconds=PAIRING_TTL_SECONDS),
    )
    db.session.add(row)
    return row, token


def find_pending_by_code(code):
    """Return the live, still-pending request for ``code``, or None."""
    code = normalize_code(code)
    if not code:
        return None
    return PairingRequest.query.filter(
        PairingRequest.code == code,
        PairingRequest.status == STATUS_PENDING,
        PairingRequest.expires_at > _now(),
    ).first()


def approve(row, user, key_name):
    row.status = STATUS_APPROVED
    row.user_id = user.id
    row.key_name = normalize_api_key_name(key_name or row.device_name or DEFAULT_DEVICE_KEY_NAME)


def deny(row):
    row.status = STATUS_DENIED


def poll(device_token):
    """Advance the device side. Returns ``(status, api_key_or_None)``.

    ``status`` is one of pending / approved / denied / expired. On ``approved``
    the request is consumed (deleted) in the same transaction that creates
    the key; caller commits.
    """
    if not isinstance(device_token, str) or not device_token:
        return 'expired', None

    row = PairingRequest.query.filter_by(device_token_hash=_hash_token(device_token)).first()
    if row is None or row.expires_at <= _now():
        return 'expired', None
    if row.status == STATUS_DENIED:
        return STATUS_DENIED, None
    if row.status != STATUS_APPROVED:
        return STATUS_PENDING, None

    user = db.session.get(User, row.user_id)
    key_name = row.key_name
    # Claim the row atomically so two concurrent polls can't both get a key.
    claimed = PairingRequest.query.filter_by(id=row.id, status=STATUS_APPROVED).delete(
        synchronize_session=False,
    )
    if claimed != 1 or user is None:
        return 'expired', None
    _, key = create_api_key(user, key_name)
    return STATUS_APPROVED, key
