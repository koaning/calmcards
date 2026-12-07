"""
Test configuration for CalmCards.
This module sets up a completely isolated test environment.
"""
import os
import tempfile
from contextlib import contextmanager

# Ensure we're using SQLite for tests
os.environ["TESTING"] = "1"
os.environ["FLASK_SKIP_DOTENV"] = "1"
os.environ["DATABASE_URL"] = "sqlite:///:memory:"

# Create a temporary directory for any file-based operations
TEST_DIR = tempfile.mkdtemp()

@contextmanager
def isolated_environment():
    """
    Context manager that provides an isolated environment for tests.
    Temporarily overrides environment variables and restores them afterwards.
    """
    original_env = {}
    test_env = {
        "TESTING": "1",
        "FLASK_SKIP_DOTENV": "1",
        "DATABASE_URL": "sqlite:///:memory:",
    }

    # Save original environment
    for key in test_env:
        original_env[key] = os.environ.get(key)

    # Set test environment
    for key, value in test_env.items():
        os.environ[key] = value

    try:
        yield
    finally:
        # Restore original environment
        for key, value in original_env.items():
            if value is None:
                if key in os.environ:
                    del os.environ[key]
            else:
                os.environ[key] = value
