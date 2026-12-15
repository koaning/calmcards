"""Helpers for per-user API keys."""
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import joinedload
from werkzeug.security import check_password_hash, generate_password_hash

from src.extensions import db
from src.models import ApiKey

API_KEY_PREFIX = "rc"
API_KEY_NAME_MAX_LENGTH = 100
DEFAULT_API_KEY_NAME = "API key"
# API keys carry 256 bits of random entropy (`secrets.token_urlsafe(32)`), so a
# single salted HMAC-SHA256 pass is cryptographically sound without the ~100 ms
# scrypt KDF penalty meant for low-entropy user passwords. Using Werkzeug's
# `pbkdf2:sha256:1` format also keeps `check_password_hash` working uniformly
# across both new keys and legacy scrypt/pbkdf2 hashes.
API_KEY_HASH_METHOD = "pbkdf2:sha256:1"
# Avoid taking a SQLite write lock on every read-only API call just to bump
# `last_used_at`. The first use always writes immediately; subsequent uses only
# refresh once this interval has elapsed.
LAST_USED_UPDATE_INTERVAL = timedelta(minutes=5)


def generate_api_key():
    """Return a new API key plus its lookup token and hashed value."""
    lookup = secrets.token_hex(8)
    secret = secrets.token_urlsafe(32)
    key = f"{API_KEY_PREFIX}_{lookup}_{secret}"
    return key, lookup, generate_password_hash(key, method=API_KEY_HASH_METHOD)


def normalize_api_key_name(name):
    """Trim a user-supplied key name, falling back to a default."""
    name = " ".join((name or "").split())[:API_KEY_NAME_MAX_LENGTH]
    return name or DEFAULT_API_KEY_NAME


def create_api_key(user, name):
    """Create and add (but do not commit) a named key for ``user``.

    Returns ``(api_key_row, plaintext_key)``. The plaintext is never stored.
    """
    key, lookup, key_hash = generate_api_key()
    row = ApiKey(
        user_id=user.id,
        name=normalize_api_key_name(name),
        lookup=lookup,
        key_hash=key_hash,
        created_at=datetime.now(UTC),
    )
    db.session.add(row)
    return row, key


def find_user_for_api_key(raw_key):
    """Return the user for a valid API key, or None.

    Marks the matching key as used when it has never been used or its
    ``last_used_at`` is older than ``LAST_USED_UPDATE_INTERVAL``; callers
    commit the session when dirty.
    """
    if not raw_key:
        return None

    parts = raw_key.split("_", 2)
    if len(parts) != 3 or parts[0] != API_KEY_PREFIX:
        return None

    row = (
        ApiKey.query
        .options(joinedload(ApiKey.user))
        .filter_by(lookup=parts[1])
        .first()
    )
    if not row or not check_password_hash(row.key_hash, raw_key):
        return None

    # Resolve user before mutating `last_used_at` so lazy loading never
    # autoflushes `row` and clears `db.session.dirty` before callers commit.
    user = row.user
    now = datetime.now(UTC)
    last_used = row.last_used_at
    if last_used is not None and last_used.tzinfo is None:
        last_used = last_used.replace(tzinfo=UTC)
    if last_used is None or (now - last_used) >= LAST_USED_UPDATE_INTERVAL:
        row.last_used_at = now
    return user
