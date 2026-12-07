"""Local database operations for the single-user CalmCards CLI."""
# ruff: noqa: PLC0415

import json
import sys
from contextlib import contextmanager
from datetime import date, datetime, time
from pathlib import Path

import typer
from dotenv import find_dotenv, load_dotenv
from sqlalchemy import func
from werkzeug.security import generate_password_hash

MIN_PASSWORD_LENGTH = 8


def _load_environment():
    load_dotenv(find_dotenv(usecwd=True), override=False)


def _project_root():
    """Find the checkout that owns the local database and application code."""
    root = Path.cwd().resolve()
    if not (root / "src" / "app.py").is_file():
        raise typer.BadParameter("Run this command from the CalmCards application directory.")
    return root


def local_app():
    """Create the application configured for the current CalmCards checkout."""
    root = _project_root()
    _load_environment()
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from src.app import create_app

    return create_app()


def enable_single_user_mode(app, user_id):
    """Sign every request to ``app`` in as the user with ``user_id``."""
    from src.app import enable_single_user_mode as enable

    enable(app, user_id)


@contextmanager
def local_app_context():
    """Yield an application context for the database in the current checkout."""
    app = local_app()
    with app.app_context():
        yield app


def initialize_database():
    """Create any missing tables in the local database."""
    from src.extensions import db

    db.create_all()


def sole_user():
    """Return CalmCards' one and only local owner."""
    from src.models import User

    users = User.query.order_by(User.id).limit(2).all()
    if not users:
        raise typer.BadParameter("CalmCards is not initialized. Run `calmcards init` first.")
    if len(users) > 1:
        raise typer.BadParameter("CalmCards supports one local owner; found multiple accounts.")
    return users[0]


def user_named(username):
    """Return the account called ``username``."""
    from src.models import User

    user = User.query.filter_by(username=username).first()
    if not user:
        raise typer.BadParameter(f"No user named '{username}'.")
    return user


def is_initialized():
    """Return whether the local database already has an owner record."""
    from src.models import User

    return User.query.first() is not None


def create_user(username, password):
    """Create the password-authenticated local owner."""
    from src.extensions import db
    from src.models import User

    if len(password) < MIN_PASSWORD_LENGTH:
        raise typer.BadParameter(f"Password must be at least {MIN_PASSWORD_LENGTH} characters long.")
    if User.query.first():
        raise typer.BadParameter("CalmCards is already initialized and supports one local owner.")
    if User.query.filter_by(username=username).first():
        raise typer.BadParameter(f"A user named '{username}' already exists.")

    user = User(username=username, password_hash=generate_password_hash(password))
    db.session.add(user)
    db.session.commit()
    return user


def set_user_password(user, password):
    """Replace a local user's password after local confirmation."""
    from src.extensions import db

    if len(password) < MIN_PASSWORD_LENGTH:
        raise typer.BadParameter(f"Password must be at least {MIN_PASSWORD_LENGTH} characters long.")

    user.password_hash = generate_password_hash(password)
    db.session.commit()


def add_card_for_owner(owner, front, back, tag_names):
    from src.extensions import db
    from src.models import Card
    from src.routes.card import get_or_create_tags
    from src.sanitize import sanitize_card_content

    front = sanitize_card_content(front)
    back = sanitize_card_content(back)
    if not front or not back:
        raise typer.BadParameter("Both front and back are required.")

    card = Card(front=front, back=back, user_id=owner.id)
    card.tags = get_or_create_tags(owner.id, tag_names)
    db.session.add(card)
    db.session.commit()
    return card


def cards_for_tag(owner, tag_name):
    from src.models import Card, Tag

    return (
        Card.query.filter_by(user_id=owner.id)
        .filter(Card.tags.any(Tag.name == tag_name))
        .order_by(Card.id)
        .all()
    )


def update_card_for_owner(owner, card_id, front=None, back=None, tag_names=None):
    from src.extensions import db
    from src.models import Card
    from src.routes.card import get_or_create_tags, sweep_orphan_tags
    from src.sanitize import sanitize_card_content

    card = Card.query.filter_by(id=card_id, user_id=owner.id).first()
    if not card:
        raise typer.BadParameter(f"Card #{card_id} was not found.")

    if front is not None:
        front = sanitize_card_content(front)
        if not front:
            raise typer.BadParameter("Card front cannot be empty.")
        card.front = front
    if back is not None:
        back = sanitize_card_content(back)
        if not back:
            raise typer.BadParameter("Card back cannot be empty.")
        card.back = back
    if tag_names is not None:
        card.tags = get_or_create_tags(owner.id, tag_names)
        sweep_orphan_tags(owner.id)

    db.session.commit()
    return card


def tag_counts_for_owner(owner):
    from src.extensions import db
    from src.models import Card, Tag

    return (
        db.session.query(Tag.name, func.count(Card.id).label("card_count"))
        .outerjoin(Tag.cards)
        .filter(Tag.user_id == owner.id)
        .group_by(Tag.id, Tag.name)
        .order_by(Tag.name)
        .all()
    )


def add_image_for_owner(owner, path):
    """Store the image at ``path`` for the owner and return its ``Media`` row."""
    from flask import current_app

    from src.media import InvalidImage
    from src.routes.media import save_image

    path = Path(path)
    if not path.is_file():
        raise typer.BadParameter(f"No such file: {path}")
    max_bytes = current_app.config["MEDIA_MAX_BYTES"]
    if path.stat().st_size > max_bytes:
        raise typer.BadParameter(f"Image is larger than {max_bytes // (1024 * 1024)} MB.")
    try:
        return save_image(owner.id, path.read_bytes())
    except InvalidImage as exc:
        raise typer.BadParameter(str(exc)) from exc


def _json_value(value):
    if isinstance(value, (date, datetime, time)):
        return value.isoformat()
    raise TypeError(f"Cannot export {type(value).__name__} values")


def export_database(out_dir):
    """Write every table in the database to ``out_dir/<table>.jsonl``.

    The tables are read from the database itself rather than from the models,
    so the export is exactly what is stored, even if the code has moved on.
    Returns a ``{table name: row count}`` mapping.
    """
    from sqlalchemy import MetaData, select

    from src.extensions import db

    out_dir = Path(out_dir)
    if out_dir.exists() and any(out_dir.iterdir()):
        raise typer.BadParameter(f"{out_dir} is not empty.")
    out_dir.mkdir(parents=True, exist_ok=True)

    metadata = MetaData()
    metadata.reflect(bind=db.engine)
    counts = {}
    with db.engine.connect() as conn:
        for table in metadata.sorted_tables:
            query = select(table).order_by(*(table.primary_key.columns or table.columns))
            count = 0
            with (out_dir / f"{table.name}.jsonl").open("w", encoding="utf-8") as f:
                for row in conn.execute(query).mappings():
                    f.write(json.dumps(dict(row), default=_json_value, ensure_ascii=False) + "\n")
                    count += 1
            counts[table.name] = count
    return counts
