"""Helpers for per-user API keys."""
import secrets
from datetime import UTC, datetime

from werkzeug.security import check_password_hash, generate_password_hash

from src.extensions import db
from src.models import ApiKey

API_KEY_PREFIX = "rc"
API_KEY_NAME_MAX_LENGTH = 100
DEFAULT_API_KEY_NAME = "API key"


def generate_api_key():
    """Return a new API key plus its lookup token and hashed value."""
    lookup = secrets.token_hex(8)
    secret = secrets.token_urlsafe(32)
    key = f"{API_KEY_PREFIX}_{lookup}_{secret}"
    return key, lookup, generate_password_hash(key)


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

    Marks the matching key as used; callers commit the session.
    """
    if not raw_key:
        return None

    parts = raw_key.split("_", 2)
    if len(parts) != 3 or parts[0] != API_KEY_PREFIX:
        return None

    row = ApiKey.query.filter_by(lookup=parts[1]).first()
    if not row or not check_password_hash(row.key_hash, raw_key):
        return None

    row.last_used_at = datetime.now(UTC)
    return row.user
