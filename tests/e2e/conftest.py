"""E2E test infrastructure.

Spins up the real Flask app in a daemon thread bound to a temp file-backed
SQLite database. Sharing the `app` import means tests can also seed data
directly through SQLAlchemy without going through HTTP.
"""
import os
import re
import socket
import tempfile
import threading
import time
import urllib.request
from collections.abc import Generator
from pathlib import Path

import pytest
from flask import Flask
from playwright.sync_api import Browser, Page
from werkzeug.security import generate_password_hash
from werkzeug.serving import make_server

from src.app import create_app
from src.config import Config
from src.extensions import db, limiter
from src.models import (
    Card,
    Media,
    PracticeSession,
    Review,
    ReviewMode,
    SessionCardState,
    Tag,
    User,
)
from tests.config import isolated_environment


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait_for_server(url: str, timeout: float = 5.0) -> None:
    deadline = time.time() + timeout
    last_err: Exception | None = None
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{url}/api/health", timeout=1) as resp:
                if resp.status == 200:
                    return
        except Exception as e:  # noqa: BLE001
            last_err = e
            time.sleep(0.05)
    raise RuntimeError(f"Server at {url} did not become healthy: {last_err}")


@pytest.fixture(scope="session")
def _e2e_env() -> Generator[tuple[Flask, str, str], None, None]:
    """Build app, start server thread, return (app, base_url, db_path)."""
    with isolated_environment():
        db_fd, db_path = tempfile.mkstemp(suffix=".db")

        # Flask-SQLAlchemy builds its engine inside create_app(), so the file
        # database must be in the config passed to it. Overriding the URI
        # afterwards left the threaded server on one shared in-memory
        # connection, and concurrent requests (e.g. several images at once)
        # failed with sqlite3.InterfaceError.
        class E2EConfig(Config):
            SQLALCHEMY_DATABASE_URI = f"sqlite:///{db_path}"

        app = create_app(E2EConfig)
        limiter.enabled = False
        app.config.update(
            TESTING=True,
            WTF_CSRF_ENABLED=False,
            WTF_CSRF_METHODS=[],
            WTF_CSRF_CHECK_DEFAULT=False,
            MEDIA_ROOT=tempfile.mkdtemp(prefix="calmcards-e2e-media-"),
            # Text mode uses the offline fake judge; nothing external is called.
            JUDGE_PROVIDER="fake",
            JUDGE_API_KEY="",
            JUDGE_LOG_PATH=str(Path(tempfile.mkdtemp(prefix="calmcards-e2e-judge-")) / "judge_log.jsonl"),
            CALMCARDS_CONFIG="",
            CALMCARDS_CONFIG_EXPLICIT=False,
            STT_PROVIDER="",
        )

        with app.app_context():
            db.create_all()
            db.session.add(User(
                username="testuser",
                password_hash=generate_password_hash("testpassword123"),
            ))
            db.session.commit()

        port = _free_port()
        server = make_server("127.0.0.1", port, app, threaded=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        url = f"http://127.0.0.1:{port}"
        _wait_for_server(url)

        yield app, url, db_path

        server.shutdown()
        thread.join(timeout=5)
        os.close(db_fd)
        Path(db_path).unlink(missing_ok=True)


@pytest.fixture(scope="session")
def app(_e2e_env: tuple[Flask, str, str]) -> Flask:
    return _e2e_env[0]


@pytest.fixture(scope="session")
def base_url(_e2e_env: tuple[Flask, str, str]) -> str:
    return _e2e_env[1]


@pytest.fixture(scope="session")
def test_user_id(app: Flask) -> int:
    with app.app_context():
        return User.query.filter_by(username="testuser").one().id


@pytest.fixture
def clean_user_data(app: Flask, test_user_id: int) -> Generator[None, None, None]:
    """Wipe per-user data before each test that opts in. Keeps the user itself."""
    with app.app_context():
        for session in PracticeSession.query.filter_by(user_id=test_user_id).all():
            SessionCardState.query.filter_by(session_id=session.id).delete()
        PracticeSession.query.filter_by(user_id=test_user_id).delete()
        review_ids = [r.id for r in Review.query.filter_by(user_id=test_user_id)]
        if review_ids:
            ReviewMode.query.filter(ReviewMode.review_id.in_(review_ids)).delete()
        Review.query.filter_by(user_id=test_user_id).delete()
        for card in Card.query.filter_by(user_id=test_user_id).all():
            card.tags = []
            db.session.delete(card)
        Tag.query.filter_by(user_id=test_user_id).delete()
        Media.query.filter_by(user_id=test_user_id).delete()
        db.session.commit()
    yield


DEFAULT_DECK_SIZE = 10


@pytest.fixture
def default_deck(
    app: Flask,
    test_user_id: int,
    clean_user_data: None,  # noqa: ARG001  — wipes state before seeding
) -> list[int]:
    """Seed a deterministic 10-card deck. Returns card IDs in insertion order.

    Card i has `front == f"Card {i} front"` and `back == f"Card {i} back"`.
    Tests that need exact content can rely on these patterns instead of
    handwriting fronts/backs at every call site.
    """
    ids = []
    with app.app_context():
        for i in range(DEFAULT_DECK_SIZE):
            card = Card(front=f"Card {i} front", back=f"Card {i} back", user_id=test_user_id)
            db.session.add(card)
            db.session.flush()
            ids.append(card.id)
        db.session.commit()
    return ids


@pytest.fixture(scope="session")
def browser_context_args(browser_context_args: dict, base_url: str) -> dict:
    return {
        **browser_context_args,
        "base_url": base_url,
        "viewport": {"width": 1280, "height": 720},
    }


def _login(page: Page, username: str = "testuser", password: str = "testpassword123") -> None:
    page.goto("/login")
    page.get_by_placeholder("Username").fill(username)
    page.get_by_placeholder("Password").fill(password)
    page.get_by_role("button", name="Login").click()
    page.wait_for_url(re.compile(r"/practice/?$"))


@pytest.fixture
def authenticated_page(browser: Browser, base_url: str) -> Generator[Page, None, None]:
    ctx = browser.new_context(base_url=base_url)
    page = ctx.new_page()
    _login(page)
    yield page
    ctx.close()
