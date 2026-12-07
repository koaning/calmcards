from werkzeug.security import check_password_hash

from src.api_keys import (
    API_KEY_PREFIX,
    create_api_key,
    find_user_for_api_key,
    generate_api_key,
    normalize_api_key_name,
)
from src.models import ApiKey, User


def test_generate_api_key_structure():
    """Ensure the generated key has the expected parts and format."""
    key, lookup, hash_val = generate_api_key()

    assert key.startswith(f"{API_KEY_PREFIX}_")

    parts = key.split('_', 2)
    assert len(parts) == 3
    assert parts[0] == API_KEY_PREFIX
    assert parts[1] == lookup

    # The hash should validate the original key
    assert check_password_hash(hash_val, key)


def test_create_api_key_stores_only_hash(test_user, db_session):
    row, key = create_api_key(test_user, "  My   phone ")
    db_session.commit()

    assert row.name == "My phone"
    assert row.user_id == test_user.id
    assert row.lookup in key
    assert key not in (row.key_hash, row.lookup)
    assert check_password_hash(row.key_hash, key)


def test_normalize_api_key_name():
    assert normalize_api_key_name(None) == "API key"
    assert normalize_api_key_name("") == "API key"
    assert len(normalize_api_key_name("x" * 500)) == 100


def test_find_user_for_api_key_valid(test_user, db_session):
    """Ensure a valid key returns the correct user and updates last_used_at."""
    row, key = create_api_key(test_user, "Test")
    db_session.commit()

    assert row.last_used_at is None

    found_user = find_user_for_api_key(key)
    assert found_user is not None
    assert found_user.id == test_user.id
    assert row.last_used_at is not None


def test_find_user_for_api_key_multiple_keys(test_user, db_session):
    _, key1 = create_api_key(test_user, "One")
    _, key2 = create_api_key(test_user, "Two")
    other = User(username="other", password_hash="hash")
    db_session.add(other)
    db_session.flush()
    _, other_key = create_api_key(other, "Other")
    db_session.commit()

    assert find_user_for_api_key(key1).id == test_user.id
    assert find_user_for_api_key(key2).id == test_user.id
    assert find_user_for_api_key(other_key).id == other.id


def test_find_user_for_api_key_invalid_format(app_context):
    """Ensure improperly formatted keys return None."""
    # None or empty
    assert find_user_for_api_key(None) is None
    assert find_user_for_api_key("") is None

    # Missing parts
    assert find_user_for_api_key("rc_lookup") is None
    assert find_user_for_api_key("rc") is None

    # Wrong prefix
    assert find_user_for_api_key("wrong_lookup_secret") is None


def test_find_user_for_api_key_user_not_found(db_session):
    """Ensure a key with an unknown lookup returns None."""
    key, _, _ = generate_api_key()
    # Key is valid structurally, but no row has this lookup
    assert find_user_for_api_key(key) is None


def test_find_user_for_api_key_revoked(test_user, db_session):
    """A deleted (revoked) key no longer authenticates."""
    row, key = create_api_key(test_user, "Test")
    db_session.commit()
    db_session.delete(row)
    db_session.commit()

    assert find_user_for_api_key(key) is None


def test_find_user_for_api_key_wrong_secret(test_user, db_session):
    """Ensure a correct lookup but incorrect secret returns None."""
    row, _ = create_api_key(test_user, "Test")
    db_session.commit()
    key2, _, _ = generate_api_key()

    # Construct a key with the valid lookup but wrong secret
    wrong_key = f"{API_KEY_PREFIX}_{row.lookup}_{key2.split('_', 2)[2]}"

    assert find_user_for_api_key(wrong_key) is None


def test_deleting_user_deletes_keys(test_user, db_session):
    create_api_key(test_user, "Test")
    db_session.commit()
    db_session.delete(test_user)
    db_session.commit()
    assert ApiKey.query.count() == 0
