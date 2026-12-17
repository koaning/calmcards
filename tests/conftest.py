import os
import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from flask_login import login_user

# Import our test configuration first
from tests.config import isolated_environment

# Use the isolated environment for all tests
with isolated_environment():
    from werkzeug.security import generate_password_hash

    from src.app import create_app
    from src.extensions import db, limiter
    from src.models import Card, PracticeSession, SessionCardState, Tag, User

    # Create the Flask app using the factory
    flask_app = create_app()

# Global variable to store the temporary database path
_db_fd = None
_db_path = None


@pytest.fixture(autouse=True)
def rate_limits_disabled():
    """Keep rate limits off and buckets clean unless a test explicitly opts in."""
    limiter.enabled = False
    limiter.reset()
    yield
    limiter.enabled = False
    limiter.reset()


@pytest.fixture(scope='session')
def app():
    """Create and configure a Flask app for testing."""
    global _db_fd, _db_path

    with isolated_environment():
        # Create a temporary database file for SQLite
        _db_fd, _db_path = tempfile.mkstemp()

        # Configure the app for testing
        flask_app.config['TESTING'] = True
        flask_app.config['SQLALCHEMY_DATABASE_URI'] = f'sqlite:///{_db_path}'
        flask_app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
        flask_app.config['WTF_CSRF_ENABLED'] = False
        flask_app.config['PRESERVE_CONTEXT_ON_EXCEPTION'] = False
        # Uploaded images go to a throwaway directory, never instance/media.
        flask_app.config['MEDIA_ROOT'] = tempfile.mkdtemp(prefix='calmcards-media-')
        # Text mode stays off unless a test turns on a (fake) judge, whatever
        # JUDGE_* the developer has in their environment; never log to instance/.
        flask_app.config.update(JUDGE_PROVIDER='', JUDGE_API_KEY='', JUDGE_BASE_URL='',
                                JUDGE_MODEL='', JUDGE_TIMEOUT='',
                                JUDGE_LOG_PATH=str(Path(tempfile.mkdtemp(prefix='calmcards-judge-')) / 'judge_log.jsonl'),
                                CALMCARDS_CONFIG='', CALMCARDS_CONFIG_EXPLICIT=False,
                                STT_PROVIDER='', STT_MODEL='', STT_QUANTIZATION=None,
                                STT_LANGUAGE='', STT_REVERSE_LANGUAGE='', STT_MODELS_DIR='', STT_TAGS=None)

        # Disable CSRF protection for tests
        flask_app.config['WTF_CSRF_METHODS'] = []  # Disable CSRF for all methods
        flask_app.config['WTF_CSRF_CHECK_DEFAULT'] = False

        # Create the database and the database tables
        with flask_app.app_context():
            db.create_all()

        yield flask_app

        # Close and remove the temporary database
        os.close(_db_fd)
        Path(_db_path).unlink()

@pytest.fixture(scope='function')
def app_context(app):
    """Provide an application context for the test."""
    with app.app_context() as ctx:
        yield ctx

@pytest.fixture(scope='function')
def db_session(app, app_context):
    """Create a fresh database session for each test."""
    # Clear all tables before each test
    for table in reversed(db.metadata.sorted_tables):
        db.session.execute(table.delete())
    db.session.commit()

    yield db.session

    # Clean up after the test
    db.session.rollback()
    for table in reversed(db.metadata.sorted_tables):
        db.session.execute(table.delete())
    db.session.commit()

@pytest.fixture
def client(app):
    """Create a test client for the app."""
    with app.test_client() as client:
        # Enable session handling
        yield client

@pytest.fixture
def runner(app):
    """A test CLI runner for the app."""
    return app.test_cli_runner()

@pytest.fixture
def auth(client):
    """Authentication helper for tests."""
    class AuthActions:
        def __init__(self, client):
            self._client = client

        def login(self, username='testuser', password='password'):
            return self._client.post(
                '/login',
                data={'username': username, 'password': password}
            )

        def logout(self):
            return self._client.post('/logout')

    return AuthActions(client)

@pytest.fixture
def test_user(db_session):
    """Create a test user in the database."""
    user = User(
        username='testuser',
        password_hash=generate_password_hash('password'),
    )
    db_session.add(user)
    db_session.commit()

    return user

@pytest.fixture
def test_card(db_session, test_user):
    """Create a test card in the database."""
    card = Card(
        front='Test Front',
        back='Test Back',
        user_id=test_user.id
    )
    db_session.add(card)
    db_session.commit()

    return card

@pytest.fixture
def test_cards(db_session, test_user):
    """Create test cards in the database."""
    cards = []
    for i in range(5):
        card = Card(
            front=f'Test Front {i}',
            back=f'Test Back {i}',
            user_id=test_user.id
        )
        db_session.add(card)
        cards.append(card)

    db_session.commit()

    return cards

@pytest.fixture
def test_tag(db_session, test_user):
    """Create a test tag in the database."""
    tag = Tag(
        name='test-tag',
        user_id=test_user.id
    )
    db_session.add(tag)
    db_session.commit()
    return tag

@pytest.fixture
def test_card_with_tags(db_session, test_user, test_tag):
    """Create a test card with tags in the database."""
    card = Card(
        front='Tagged Front',
        back='Tagged Back',
        user_id=test_user.id
    )
    card.tags = [test_tag]
    db_session.add(card)
    db_session.commit()
    return card

@pytest.fixture
def test_practice_session(test_user, test_card, db_session):
    """Create a test practice session."""
    # Create a practice session
    practice_session = PracticeSession(
        user_id=test_user.id,
        start_time=datetime.now(UTC),
        total_cards=1,
        cards_completed=0,
        session_token=str(uuid.uuid4())
    )
    db_session.add(practice_session)
    db_session.flush()  # Get the ID without committing

    # Create a session card state
    session_card_state = SessionCardState(
        session_id=practice_session.id,
        card_id=test_card.id,
        status='pending',
        position=0
    )
    db_session.add(session_card_state)
    db_session.commit()

    return practice_session

@pytest.fixture
def test_session(db_session, test_user, test_cards):
    """Create a test practice session in the database."""
    session = PracticeSession(
        user_id=test_user.id,
        start_time=datetime.now(UTC),
        last_activity=datetime.now(UTC),
        total_cards=len(test_cards),
        cards_completed=0,
        session_token=str(uuid.uuid4())
    )
    db_session.add(session)
    db_session.commit()

    # Create card states for the session
    for i, card in enumerate(test_cards):
        card_state = SessionCardState(
            session_id=session.id,
            card_id=card.id,
            status='pending',
            position=i
        )
        db_session.add(card_state)

    db_session.commit()

    return session

@pytest.fixture
def logged_in_client(client, auth, test_user, app):
    """A test client that is logged in."""
    with app.test_request_context():
        login_user(test_user)

    # Also perform a regular login through the auth fixture
    auth.login()
    return client
