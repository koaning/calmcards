"""Internal browser API — session-cookie authenticated (``@login_required`` + CSRF).

These endpoints power the dashboard and practice UI (see ``templates/cards.html`` and
``templates/practice_session.html``). They are not a public API: cards are addressed by
integer id, responses include preprocessed markdown for rendering, and auth is the user's
login session. External integrations should use ``public_v1`` instead.
"""
from flask import abort, jsonify, request
from flask_login import current_user, login_required
from sqlalchemy.orm import selectinload

from src.content.markdown import preprocess_markdown
from src.extensions import db
from src.models import Card
from src.routes.api import api_bp
from src.routes.api._shared import non_orphan_tags
from src.routes.card import delete_cards_for_user, get_or_create_tags, sweep_orphan_tags
from src.routes.card_query import query_dashboard_cards
from src.sanitize import sanitize_card_content


@api_bp.route('/preprocess_markdown', methods=['POST'])
@login_required
def api_preprocess_markdown():
    """Preprocess raw markdown for live preview on the card editor."""
    content = request.json.get('content', '')
    preprocessed = preprocess_markdown(content)
    return jsonify({'preprocessed': preprocessed})


@api_bp.route('/quick_edit_card/<int:card_id>', methods=['POST'])
@login_required
def quick_edit_card(card_id):
    """Quick edit API endpoint for practice sessions."""
    card = db.session.get(Card, card_id)

    if not card:
        abort(404)

    # Check if the card belongs to the current user
    if card.user_id != current_user.id:
        abort(404)

    # Update the card content with sanitization to prevent XSS
    card.front = sanitize_card_content(request.form.get('front', ''))
    card.back = sanitize_card_content(request.form.get('back', ''))

    # Update tags if provided
    tags_input = request.form.get('tags')
    if tags_input is not None:
        tag_names = [t.strip().lower() for t in tags_input.split(',') if t.strip()]
        card.tags = get_or_create_tags(current_user.id, tag_names) if tag_names else []
        sweep_orphan_tags(current_user.id)

    try:
        db.session.commit()
        return jsonify({
            'success': True,
            'message': 'Card updated successfully',
            'tags': [t.name for t in card.tags],
            'front': preprocess_markdown(card.front),
            'back': preprocess_markdown(card.back),
            'front_raw': card.front,
            'back_raw': card.back,
        })
    except Exception:
        db.session.rollback()
        return jsonify({'success': False, 'error': 'Failed to update card'}), 500


@api_bp.route('/cards/<int:card_id>/delete', methods=['POST'])
@login_required
def api_delete_card(card_id):
    """Delete a card via API."""
    card = db.session.get(Card, card_id)
    if not card or card.user_id != current_user.id:
        abort(404)

    try:
        delete_cards_for_user(current_user.id, [card])
        db.session.commit()
        return jsonify({'success': True})
    except Exception:
        db.session.rollback()
        return jsonify({'success': False, 'error': 'Failed to delete card'}), 500


@api_bp.route('/user/card_style', methods=['POST'])
@login_required
def api_set_card_style():
    """Update the user's preferred card style."""
    style = request.json.get('style', 'sans') if request.is_json else request.form.get('style', 'sans')
    if style not in ('sans', 'serif'):
        return jsonify({'success': False, 'error': 'Invalid style'}), 400
    current_user.card_style = style
    db.session.commit()
    return jsonify({'success': True, 'card_style': style})


@api_bp.route('/cards/<int:card_id>/flag', methods=['POST'])
@login_required
def api_toggle_flag(card_id):
    """Toggle the flagged status of a card."""
    card = db.session.get(Card, card_id)
    if not card or card.user_id != current_user.id:
        abort(404)
    card.flagged = not card.flagged
    db.session.commit()
    return jsonify({'success': True, 'flagged': card.flagged})


def _coerce_id_list(raw):
    """Coerce a JSON-supplied list of card ids into a list of ints, dropping junk."""
    if not isinstance(raw, list):
        return []
    out = []
    for v in raw:
        try:
            out.append(int(v))
        except (TypeError, ValueError):
            continue
    return out


@api_bp.route('/cards/bulk_flag', methods=['POST'])
@login_required
def api_bulk_flag():
    """Set flagged=True/False on a set of cards owned by the current user."""
    data = request.get_json(silent=True) or {}
    ids = _coerce_id_list(data.get('ids'))
    flagged = bool(data.get('flagged'))
    if not ids:
        return jsonify({'success': False, 'error': 'No card ids provided'}), 400

    cards = Card.query.filter(Card.user_id == current_user.id, Card.id.in_(ids)).all()
    for c in cards:
        c.flagged = flagged
    db.session.commit()
    return jsonify({'success': True, 'count': len(cards), 'flagged': flagged})


@api_bp.route('/cards/bulk_delete', methods=['POST'])
@login_required
def api_bulk_delete():
    """Delete a set of cards owned by the current user."""
    data = request.get_json(silent=True) or {}
    ids = _coerce_id_list(data.get('ids'))
    if not ids:
        return jsonify({'success': False, 'error': 'No card ids provided'}), 400

    owned = (
        db.session.query(Card.id)
        .filter(Card.user_id == current_user.id, Card.id.in_(ids))
        .all()
    )
    owned_ids = [r[0] for r in owned]
    if not owned_ids:
        return jsonify({'success': True, 'count': 0})

    try:
        cards = Card.query.filter(
            Card.user_id == current_user.id, Card.id.in_(owned_ids)
        ).all()
        deleted_count = delete_cards_for_user(current_user.id, cards)
        db.session.commit()
    except Exception:
        db.session.rollback()
        return jsonify({'success': False, 'error': 'Failed to delete cards'}), 500

    return jsonify({'success': True, 'count': deleted_count})


@api_bp.route('/cards/bulk_tag', methods=['POST'])
@login_required
def api_bulk_tag():
    """Add and/or remove tags on a set of cards owned by the current user.

    Body: {ids: [int], add_tags: [str], remove_tags: [str]}
    """
    data = request.get_json(silent=True) or {}
    ids = _coerce_id_list(data.get('ids'))
    if not ids:
        return jsonify({'success': False, 'error': 'No card ids provided'}), 400

    add_names = [
        str(t).strip().lower()
        for t in (data.get('add_tags') or [])
        if str(t).strip()
    ]
    remove_names = {
        str(t).strip().lower()
        for t in (data.get('remove_tags') or [])
        if str(t).strip()
    }

    cards = (
        Card.query
        .options(selectinload(Card.tags))
        .filter(Card.user_id == current_user.id, Card.id.in_(ids))
        .all()
    )
    if not cards:
        return jsonify({'success': True, 'count': 0})

    add_tags = (
        get_or_create_tags(current_user.id, add_names) if add_names else []
    )

    for c in cards:
        if remove_names:
            c.tags = [t for t in c.tags if t.name not in remove_names]
        if add_tags:
            existing = {t.id for t in c.tags}
            for t in add_tags:
                if t.id not in existing:
                    c.tags.append(t)

    sweep_orphan_tags(current_user.id)
    db.session.commit()
    return jsonify({'success': True, 'count': len(cards)})


@api_bp.route('/cards', methods=['POST'])
@login_required
def api_create_card():
    """Create a new card via JSON API."""
    front = sanitize_card_content(request.form.get('front', ''))
    back = sanitize_card_content(request.form.get('back', ''))
    tags_input = request.form.get('tags', '')

    card = Card(front=front, back=back, user_id=current_user.id)

    if tags_input:
        tag_names = [t.strip().lower() for t in tags_input.split(',') if t.strip()]
        if tag_names:
            card.tags = get_or_create_tags(current_user.id, tag_names)

    db.session.add(card)
    db.session.commit()

    return jsonify({
        'success': True,
        'card': {
            'id': card.id,
            'front': preprocess_markdown(card.front),
            'back': preprocess_markdown(card.back),
            'front_raw': card.front,
            'back_raw': card.back,
            'tags': [t.name for t in card.tags],
            'last_rating': None,
            'flagged': False,
            'due_str': None,
            'last_reviewed_str': None,
            'difficulty': None,
        }
    })


@api_bp.route('/cards')
@login_required
def api_cards():
    """JSON endpoint for fetching filtered/sorted cards (used by dashboard deck)."""
    return jsonify(query_dashboard_cards(current_user.id))


@api_bp.route('/tags')
@login_required
def api_tags():
    """Return the current user's non-orphan tag names (sorted) for autocomplete."""
    return jsonify({'tags': [t.name for t in non_orphan_tags(current_user.id)]})
