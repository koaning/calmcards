"""Seed a small local-only deck for trying CalmCards interactions."""

from src.calmcards_cli.local import local_app_context, sole_user
from src.extensions import db
from src.models import Card, Tag

DEMO_TAGS = ('numbers', 'spanish')
DEMO_CARDS = (
    ('Uno', 'One'),
    ('Dos', 'Two'),
    ('Tres', 'Three'),
    ('Cuatro', 'Four'),
    ('Cinco', 'Five'),
    ('Seis', 'Six'),
    ('Siete', 'Seven'),
    ('Ocho', 'Eight'),
    ('Nueve', 'Nine'),
    ('Diez', 'Ten'),
    ('Once', 'Eleven'),
    ('Doce', 'Twelve'),
    ('Trece', 'Thirteen'),
    ('Catorce', 'Fourteen'),
    ('Quince', 'Fifteen'),
    ('Dieciséis', 'Sixteen'),
    ('Diecisiete', 'Seventeen'),
    ('Dieciocho', 'Eighteen'),
    ('Diecinueve', 'Nineteen'),
    ('Veinte', 'Twenty'),
)


with local_app_context():
    user = sole_user()

    tags = []
    for tag_name in DEMO_TAGS:
        tag = Tag.query.filter_by(user_id=user.id, name=tag_name).first()
        if tag is None:
            tag = Tag(name=tag_name, user_id=user.id)
            db.session.add(tag)
            db.session.flush()
        tags.append(tag)

    added = 0
    for front, back in DEMO_CARDS:
        existing = Card.query.filter_by(user_id=user.id, front=front, back=back).first()
        if existing is None:
            db.session.add(Card(front=front, back=back, user_id=user.id, tags=tags))
            added += 1

    db.session.commit()
    print(f"Added {added} demo cards to #numbers + #spanish for '{user.username}'.")
