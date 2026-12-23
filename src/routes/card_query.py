"""Shared card filtering, sorting, tag lookup, and dashboard query helpers.

Placed in its own module outside ``src.routes.api`` so both ``src.routes.card``
and ``src.routes.api.*`` can import it without circular imports.
"""
from datetime import UTC, datetime

from flask import request
from sqlalchemy import case, or_
from sqlalchemy.orm import selectinload

from src.content.markdown import preprocess_markdown
from src.models import Card, Tag

# Rating order shared by the internal and public card-sort endpoints.
RATING_RANK = case(
    (Card.last_rating == 'Again', 0),
    (Card.last_rating == 'Hard', 1),
    (Card.last_rating == 'Good', 2),
    (Card.last_rating == 'Easy', 3),
    else_=4,
)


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


def apply_dashboard_card_sort(query, *, default_sort_by='id', default_sort_order='desc'):
    """Apply the dashboard's card sort from request args."""
    sort_by = request.args.get('sort_by', default_sort_by)
    sort_order = request.args.get('sort_order', default_sort_order)

    if sort_by == 'next_due':
        if sort_order == 'asc':
            return query.order_by(Card.next_due.is_(None), Card.next_due.asc())
        return query.order_by(Card.next_due.is_(None).desc(), Card.next_due.desc())
    if sort_by == 'last_reviewed':
        if sort_order == 'asc':
            return query.order_by(Card.last_reviewed.is_(None), Card.last_reviewed.asc())
        return query.order_by(Card.last_reviewed.is_(None).desc(), Card.last_reviewed.desc())
    if sort_by == 'last_rating':
        if sort_order == 'asc':
            return query.order_by(Card.last_rating.is_(None), RATING_RANK.asc(), Card.id.asc())
        return query.order_by(Card.last_rating.is_(None).desc(), RATING_RANK.desc(), Card.id.desc())
    if sort_by == 'difficulty':
        if sort_order == 'asc':
            return query.order_by(Card.difficulty.asc().nullslast())
        return query.order_by(Card.difficulty.desc().nullsfirst())
    return query.order_by(Card.id.asc()) if sort_order == 'asc' else query.order_by(Card.id.desc())


def query_dashboard_cards(
    user_id,
    *,
    default_per_page=50,
    default_sort_by='id',
    default_sort_order='desc',
):
    """Execute the filtered/sorted/paginated card query shared by ``/cards`` and ``/api/cards``."""
    query = Card.query.filter_by(user_id=user_id)
    query = apply_card_filters(query)
    query = apply_dashboard_card_sort(
        query,
        default_sort_by=default_sort_by,
        default_sort_order=default_sort_order,
    )

    total = query.count()

    now = datetime.now(UTC)
    due_count = query.filter(
        Card.next_due.is_(None) | (Card.next_due <= now)
    ).count()

    page = max(1, request.args.get('page', 1, type=int))
    per_page = request.args.get('per_page', default_per_page, type=int)
    per_page = max(1, min(per_page, 200))
    cards = (
        query.options(selectinload(Card.tags))
        .offset((page - 1) * per_page)
        .limit(per_page)
        .all()
    )

    result = []
    for card in cards:
        due_str = None
        if card.next_due:
            nd = card.next_due if card.next_due.tzinfo else card.next_due.replace(tzinfo=UTC)
            due_str = nd.isoformat()

        last_reviewed_str = None
        if card.last_reviewed:
            lr = card.last_reviewed if card.last_reviewed.tzinfo else card.last_reviewed.replace(tzinfo=UTC)
            last_reviewed_str = lr.isoformat()

        result.append({
            'id': card.id,
            'front': preprocess_markdown(card.front),
            'back': preprocess_markdown(card.back),
            'front_raw': card.front,
            'back_raw': card.back,
            'tags': [t.name for t in card.tags],
            'last_rating': card.last_rating,
            'flagged': card.flagged,
            'due_str': due_str,
            'last_reviewed_str': last_reviewed_str,
            'difficulty': card.difficulty,
        })

    return {
        'cards': result,
        'total': total,
        'due_count': due_count,
        'page': page,
        'per_page': per_page,
        'has_more': page * per_page < total,
    }
