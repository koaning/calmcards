"""Helpers shared across the API route modules.

These exist to remove copy-paste between the internal browser API (``web``) and the
public versioned API (``public_v1``) — both parse the same card query parameters and
list non-orphan tags identically. The card *serializers* are intentionally NOT shared:
each surface has its own response contract (see the module docstrings).
"""
from flask import request
from sqlalchemy import case, or_

from src.models import Card, Tag

# Rating order shared by the internal and public card-sort endpoints.
RATING_RANK = case(
    (Card.last_rating == 'Again', 0),
    (Card.last_rating == 'Hard', 1),
    (Card.last_rating == 'Good', 2),
    (Card.last_rating == 'Easy', 3),
    else_=4,
)


def request_api_key():
    """Pull an API key from the ``Authorization: Bearer`` header, falling back to
    the ``X-API-Key`` header."""
    auth_header = request.headers.get('Authorization', '')
    if auth_header.lower().startswith('bearer '):
        return auth_header[7:].strip()
    return request.headers.get('X-API-Key', '').strip()


def apply_card_filters(query):
    """Apply search / tag / flagged / status filters from ``request.args`` to a Card query.

    Search is split on whitespace: ``#tag`` tokens become tag filters, the rest is
    plain text matched against the card front and back.
    """
    search_query = request.args.get('search', '')
    tags_param = request.args.get('tags', '')
    flagged_param = request.args.get('flagged')
    status_filter = request.args.get('status', 'all')

    if flagged_param in ('1', 'true', 'True'):
        query = query.filter(Card.flagged)
    elif flagged_param in ('0', 'false', 'False'):
        query = query.filter(~Card.flagged)

    tokens = search_query.split()
    hashtag_matches = [t[1:] for t in tokens if t.startswith('#') and len(t) > 1]
    text_query = ' '.join(t for t in tokens if not t.startswith('#'))

    tag_names = []
    if tags_param:
        tag_names.extend(t.strip().lower() for t in tags_param.split(',') if t.strip())
    if hashtag_matches:
        tag_names.extend(t.lower() for t in hashtag_matches)
    if tag_names:
        query = query.filter(Card.tags.any(Tag.name.in_(tag_names)))

    if text_query:
        query = query.filter(or_(
            Card.front.ilike(f'%{text_query}%'),
            Card.back.ilike(f'%{text_query}%'),
        ))

    if status_filter != 'all':
        if status_filter == 'no_reviews':
            query = query.filter(Card.last_rating.is_(None))
        else:
            query = query.filter(Card.last_rating == status_filter)

    return query


def non_orphan_tags(user_id):
    """Return the user's tags attached to at least one card, ordered by name.

    The ``Tag.cards.any()`` filter is defensive — it pairs with ``sweep_orphan_tags``
    at mutation sites so orphan tags never leak through autocomplete.
    """
    return (
        Tag.query
        .filter_by(user_id=user_id)
        .filter(Tag.cards.any())
        .order_by(Tag.name.asc())
        .all()
    )
