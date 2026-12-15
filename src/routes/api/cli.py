"""First-generation CLI API — API-key (Bearer) authenticated, under ``/api/cli``.

Used by the published ``calmcards`` PyPI package and the Pi extension. Cards are
addressed by integer id and tags are returned with per-tag card counts, matching the
terminal UX. This is a distinct contract from the uuid-based ``public_v1`` API; the two
are intentionally not merged.
"""
from flask import jsonify, request
from sqlalchemy import func
from sqlalchemy.orm import selectinload

from src.api_keys import find_user_for_api_key
from src.content.markdown import preprocess_markdown
from src.extensions import db
from src.models import Card, Tag
from src.routes.api import api_bp
from src.routes.api._shared import request_api_key
from src.routes.card import get_or_create_tags, sweep_orphan_tags
from src.sanitize import sanitize_card_content


def _cli_api_user_id():
    user = find_user_for_api_key(request_api_key())
    if not user:
        return None, (jsonify({
            'success': False,
            'error': 'Invalid or missing API key',
        }), 401)

    user_id = user.id
    if db.session.dirty:
        db.session.commit()
    return user_id, None


def _parse_tag_names(tags_input):
    if not tags_input:
        return []
    if isinstance(tags_input, str):
        raw_tags = tags_input.split(',')
    elif isinstance(tags_input, list):
        raw_tags = tags_input
    else:
        return []
    return [str(tag).strip().lower() for tag in raw_tags if str(tag).strip()]


def _cli_card_payload(card):
    return {
        'id': card.id,
        'front': preprocess_markdown(card.front),
        'back': preprocess_markdown(card.back),
        'front_raw': card.front,
        'back_raw': card.back,
        'tags': sorted(tag.name for tag in card.tags),
    }


@api_bp.route('/cli/tags')
def api_cli_tags():
    """List tags for API-key authenticated CLI clients."""
    user_id, error = _cli_api_user_id()
    if error:
        return error

    rows = (
        db.session.query(Tag.name, func.count(Card.id).label('card_count'))
        .outerjoin(Tag.cards)
        .filter(Tag.user_id == user_id)
        .group_by(Tag.id, Tag.name)
        .order_by(Tag.name)
        .all()
    )

    return jsonify({
        'success': True,
        'tags': [
            {'name': row.name, 'card_count': row.card_count}
            for row in rows
        ],
    })


@api_bp.route('/cli/cards')
def api_cli_cards():
    """Fetch cards for API-key authenticated CLI clients."""
    user_id, error = _cli_api_user_id()
    if error:
        return error

    tag_name = request.args.get('tag', '').strip().lower()
    query = Card.query.options(selectinload(Card.tags)).filter_by(user_id=user_id).order_by(Card.id)
    if tag_name:
        query = query.filter(Card.tags.any(Tag.name == tag_name))

    return jsonify({
        'success': True,
        'cards': [
            {
                'front': card.front,
                'back': card.back,
                'card_uuid': card.card_uuid,
                'tags': sorted(tag.name for tag in card.tags),
            }
            for card in query.all()
        ],
    })


@api_bp.route('/cli/cards', methods=['POST'])
def api_cli_create_card():
    """Create a card for API-key authenticated CLI clients."""
    user_id, error = _cli_api_user_id()
    if error:
        return error

    payload = request.get_json(silent=True) or {}
    front = sanitize_card_content(payload.get('front', ''))
    back = sanitize_card_content(payload.get('back', ''))
    tag_names = _parse_tag_names(payload.get('tags', []))

    if not front or not back:
        return jsonify({
            'success': False,
            'error': 'Both front and back are required',
        }), 400

    card = Card(front=front, back=back, user_id=user_id)
    if tag_names:
        card.tags = get_or_create_tags(user_id, tag_names)

    db.session.add(card)
    db.session.commit()
    return jsonify({
        'success': True,
        'card': _cli_card_payload(card),
    })


@api_bp.route('/cli/cards/<int:card_id>', methods=['PATCH'])
def api_cli_update_card(card_id):
    """Update a card for API-key authenticated CLI clients."""
    user_id, error = _cli_api_user_id()
    if error:
        return error

    card = Card.query.filter_by(id=card_id, user_id=user_id).first()
    if not card:
        return jsonify({
            'success': False,
            'error': 'Card not found',
        }), 404

    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return jsonify({
            'success': False,
            'error': 'JSON object required',
        }), 400
    if not any(field in payload for field in ('front', 'back', 'tags')):
        return jsonify({
            'success': False,
            'error': 'Provide at least one of front, back, or tags',
        }), 400

    if 'front' in payload:
        front = sanitize_card_content(payload.get('front', ''))
        if not front:
            return jsonify({'success': False, 'error': 'Card front cannot be empty'}), 400
        card.front = front
    if 'back' in payload:
        back = sanitize_card_content(payload.get('back', ''))
        if not back:
            return jsonify({'success': False, 'error': 'Card back cannot be empty'}), 400
        card.back = back
    if 'tags' in payload:
        tag_names = _parse_tag_names(payload.get('tags', []))
        card.tags = get_or_create_tags(user_id, tag_names) if tag_names else []
        sweep_orphan_tags(user_id)

    db.session.commit()
    return jsonify({
        'success': True,
        'card': _cli_card_payload(card),
    })
