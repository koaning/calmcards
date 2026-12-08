import uuid
from datetime import UTC, datetime

from flask_login import UserMixin

from src.extensions import db

# Many-to-many join table for Card <-> Tag
card_tags = db.Table('card_tags',
    db.Column('card_id', db.Integer, db.ForeignKey('card.id'), primary_key=True),
    db.Column('tag_id', db.Integer, db.ForeignKey('tag.id'), primary_key=True)
)


class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True, index=True)
    username = db.Column(db.String(150), unique=True, nullable=False)
    password_hash = db.Column(db.String(256), nullable=True)

    created_at = db.Column(db.DateTime, default=lambda: datetime.now(UTC), nullable=False)
    last_login = db.Column(db.DateTime, nullable=True)
    card_style = db.Column(db.String(30), default='sans', nullable=False, server_default='sans')

    # Relationships
    cards = db.relationship('Card', backref='owner', lazy=True)
    tags = db.relationship('Tag', backref='owner', lazy=True)
    practice_sessions = db.relationship('PracticeSession', backref='user', lazy=True)
    api_keys = db.relationship(
        'ApiKey', backref='user', lazy=True, cascade='all, delete-orphan',
        order_by='ApiKey.created_at.desc()',
    )


class ApiKey(db.Model):
    """A named API key. Revoking a key deletes its row.

    Only the lookup token and a hash of the full key are stored; the plaintext
    key is shown to the user once at creation time.
    """
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)
    name = db.Column(db.String(100), nullable=False)
    lookup = db.Column(db.String(32), unique=True, nullable=False, index=True)
    key_hash = db.Column(db.String(256), nullable=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(UTC), nullable=False)
    last_used_at = db.Column(db.DateTime, nullable=True)


class Tag(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)

    __table_args__ = (
        db.UniqueConstraint('user_id', 'name', name='_user_tag_name_uc'),
    )


class Card(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    front = db.Column(db.Text, nullable=False)
    back = db.Column(db.Text, nullable=False)
    card_uuid = db.Column(db.String(36), nullable=False, index=True, default=lambda: str(uuid.uuid4()))
    # FSRS scheduler state, flattened from a former JSON `state` blob.
    # phase is NULL for cards that have never been reviewed; otherwise
    # 'learning' / 'review' / 'relearning' (mirrors fsrs.State enum 1/2/3).
    phase = db.Column(db.String(20), nullable=True)
    step = db.Column(db.SmallInteger, nullable=True)
    stability = db.Column(db.Float, nullable=True)
    difficulty = db.Column(db.Float, nullable=True, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)
    last_reviewed = db.Column(db.DateTime, nullable=True)
    next_due = db.Column(db.DateTime, nullable=True, index=True)
    times_reviewed = db.Column(db.Integer, default=0, nullable=False)
    last_rating = db.Column(db.String(20), nullable=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(UTC), nullable=False)
    flagged = db.Column(db.Boolean, default=False, nullable=False)
    updated_at = db.Column(db.DateTime, default=lambda: datetime.now(UTC), onupdate=lambda: datetime.now(UTC), nullable=False)

    # Many-to-many relationship with tags
    tags = db.relationship('Tag', secondary=card_tags, lazy='subquery',
                           backref=db.backref('cards', lazy=True))

    __table_args__ = (
        db.UniqueConstraint('user_id', 'card_uuid', name='_user_card_uuid_uc'),
        db.Index('idx_card_due_date', 'user_id', 'next_due'),
    )


class PracticeSession(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)
    start_time = db.Column(db.DateTime, default=lambda: datetime.now(UTC), nullable=False)
    last_activity = db.Column(db.DateTime, default=lambda: datetime.now(UTC), nullable=False)
    end_time = db.Column(db.DateTime, nullable=True)
    completed = db.Column(db.Boolean, default=False, index=True, nullable=False)
    session_token = db.Column(db.String(36), unique=True, index=True, nullable=False)
    tag_filter = db.Column(db.Text, nullable=True)  # Comma-separated tag names used for this session

    # Session progress tracking
    total_cards = db.Column(db.Integer, default=0, nullable=False)
    cards_completed = db.Column(db.Integer, default=0, nullable=False)

    # Relationships
    card_states = db.relationship('SessionCardState', backref='session', lazy=True, cascade='all, delete-orphan')


class SessionCardState(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    session_id = db.Column(db.Integer, db.ForeignKey('practice_session.id'), nullable=False, index=True)
    card_id = db.Column(db.Integer, db.ForeignKey('card.id'), nullable=False, index=True)
    status = db.Column(db.String(20), default='pending', index=True, nullable=False)
    position = db.Column(db.Integer)

    __table_args__ = (
        db.Index('idx_session_status', 'session_id', 'status'),
        db.Index('idx_session_position', 'session_id', 'position'),
    )

    # Relationship
    card = db.relationship('Card')


class Review(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)
    card_id = db.Column(db.Integer, db.ForeignKey('card.id'), nullable=False, index=True)
    session_id = db.Column(db.Integer, db.ForeignKey('practice_session.id'), nullable=True, index=True)
    rating = db.Column(db.String(20), nullable=False)
    reviewed_at = db.Column(db.DateTime, default=lambda: datetime.now(UTC), nullable=False, index=True)
    stability = db.Column(db.Float, nullable=True)
    difficulty = db.Column(db.Float, nullable=True)

    __table_args__ = (
        db.Index('idx_review_user_date', 'user_id', 'reviewed_at'),
    )


class ReviewMode(db.Model):
    """How a ``Review`` was produced, when it wasn't a plain flashcard.

    A review without a row here was a flashcard rating. Kept in its own table
    (rather than a column on ``review``) so ``db.create_all()`` can add it to an
    existing database without a rebuild.
    """
    id = db.Column(db.Integer, primary_key=True)
    review_id = db.Column(db.Integer, db.ForeignKey('review.id'), nullable=False, unique=True, index=True)
    # 'choice' = multiple choice.
    mode = db.Column(db.String(20), nullable=False)

    review = db.relationship('Review')


class PairingRequest(db.Model):
    """A pending device pairing (device-code flow).

    The device holds ``device_token``; only its SHA-256 is stored. No API key
    exists until the device polls after approval: the key is created and
    returned once, and this row is deleted at the same moment.
    """
    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(9), unique=True, nullable=False, index=True)
    device_token_hash = db.Column(db.String(64), unique=True, nullable=False, index=True)
    device_name = db.Column(db.String(100), nullable=True)
    status = db.Column(db.String(20), default='pending', nullable=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(UTC), nullable=False)
    expires_at = db.Column(db.DateTime, nullable=False, index=True)
    # Set on approval; the key itself is minted when the device polls.
    user_id = db.Column(db.Integer, db.ForeignKey('user.id', ondelete='CASCADE'), nullable=True)
    key_name = db.Column(db.String(100), nullable=True)


class Media(db.Model):
    """An image uploaded by a user, stored on disk content-addressed by SHA-256.

    The file lives at ``MEDIA_ROOT/<hash[:2]>/<hash>`` (the sanitised original)
    with a ``<hash>.device`` sibling: a small PNG/JPEG the handheld client can
    decode. Identical bytes are stored once on disk; each owner gets their own
    row, which is what grants access to ``/media/<hash>``.
    """
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id', ondelete='CASCADE'), nullable=False, index=True)
    hash = db.Column(db.String(64), nullable=False, index=True)
    mime = db.Column(db.String(50), nullable=False)
    bytes = db.Column(db.Integer, nullable=False)
    width = db.Column(db.Integer, nullable=False)
    height = db.Column(db.Integer, nullable=False)
    device_mime = db.Column(db.String(50), nullable=False)
    device_width = db.Column(db.Integer, nullable=False)
    device_height = db.Column(db.Integer, nullable=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(UTC), nullable=False)

    __table_args__ = (
        db.UniqueConstraint('user_id', 'hash', name='_user_media_hash_uc'),
    )
