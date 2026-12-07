"""Fixtures for CLI commands that access the local SQLite database directly."""
# ruff: noqa: E402

import os
import tempfile
from contextlib import contextmanager

import pytest
from werkzeug.security import generate_password_hash

from calmcards_cli import local

# Isolate the test environment before importing any app code.
os.environ["TESTING"] = "1"
os.environ["FLASK_SKIP_DOTENV"] = "1"
os.environ["DATABASE_URL"] = "sqlite:///:memory:"

from src.app import create_app
from src.extensions import db, limiter
from src.models import Card, Tag, User


@pytest.fixture(scope="session")
def live_server():
    """Create one app and database for the direct CLI test session."""
    app = create_app()
    app.config["TESTING"] = True
    app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///" + tempfile.mktemp(suffix=".db")
    app.config["WTF_CSRF_ENABLED"] = False
    app.config["WTF_CSRF_METHODS"] = []
    app.config["WTF_CSRF_CHECK_DEFAULT"] = False
    app.config["MEDIA_ROOT"] = tempfile.mkdtemp(prefix="calmcards-cli-media-")

    with app.app_context():
        db.create_all()
        limiter.enabled = False

    yield app, None


@pytest.fixture(autouse=True)
def _clean_db(live_server):
    """Wipe all rows between tests so each test starts fresh."""
    app, _port = live_server
    with app.app_context():
        for table in reversed(db.metadata.sorted_tables):
            db.session.execute(table.delete())
        db.session.commit()
    yield
    with app.app_context():
        db.session.rollback()


@pytest.fixture(autouse=True)
def local_cli_uses_test_database(live_server, monkeypatch):
    """Point direct CLI calls at the same isolated database as these tests."""
    app, _port = live_server

    @contextmanager
    def test_app_context():
        with app.app_context():
            yield app

    monkeypatch.setattr(local, "local_app_context", test_app_context)


@pytest.fixture()
def single_user(live_server):
    """Create the single owner used by direct CLI command tests."""
    app, _port = live_server

    with app.app_context():
        user = User(
            username="testuser",
            password_hash=generate_password_hash("password"),
        )
        db.session.add(user)
        db.session.flush()

        db.session.commit()

        user_id = user.id

    return {"user_id": user_id, "app": app}


@pytest.fixture()
def seed_cards(single_user):
    """Seed a few cards with tags for the test user."""
    app = single_user["app"]
    user_id = single_user["user_id"]

    with app.app_context():
        tag_python = Tag(name="python", user_id=user_id)
        tag_ml = Tag(name="ml", user_id=user_id)
        db.session.add_all([tag_python, tag_ml])
        db.session.flush()

        card1 = Card(
            front="What is a list comprehension?",
            back="A concise syntax `[x for x in items]` that builds a list.",
            user_id=user_id,
        )
        card1.tags = [tag_python]

        card2 = Card(
            front="What is gradient descent?",
            back="An optimisation algorithm that iteratively adjusts parameters.",
            user_id=user_id,
        )
        card2.tags = [tag_ml, tag_python]

        db.session.add_all([card1, card2])
        db.session.commit()

        return {
            "card1_id": card1.id,
            "card2_id": card2.id,
        }
