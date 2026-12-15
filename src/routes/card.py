"""Card management routes."""
import io
import json
import uuid
from collections import Counter
from datetime import UTC

from flask import (
    Blueprint,
    abort,
    flash,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)
from flask_login import current_user, login_required
from sqlalchemy import bindparam, delete, or_, select, text
from sqlalchemy.orm import selectinload

from src.content.markdown import preprocess_markdown
from src.extensions import db
from src.models import Card, Review, ReviewMode, Tag
from src.sanitize import sanitize_card_content

card_bp = Blueprint('card', __name__, url_prefix='/cards')


def _parse_tags_input(tags_string):
    """Parse a comma-separated tags string into a list of stripped, lowered, non-empty tag names."""
    if not tags_string:
        return []
    return [t.strip().lower() for t in tags_string.split(',') if t.strip()]


def get_or_create_tags(user_id, tag_names):
    """Get or create Tag objects for the given tag names. Returns a list of Tag instances."""
    if not tag_names:
        return []

    # Retrieve all existing tags in a single query
    existing_tags = Tag.query.filter(
        Tag.user_id == user_id,
        Tag.name.in_(tag_names)
    ).all()

    tags_by_name = {tag.name: tag for tag in existing_tags}

    tags = []
    new_tags = []

    for name in tag_names:
        if name in tags_by_name:
            tags.append(tags_by_name[name])
        else:
            new_tag = Tag(name=name, user_id=user_id)
            tags_by_name[name] = new_tag
            new_tags.append(new_tag)
            tags.append(new_tag)

    if new_tags:
        db.session.add_all(new_tags)
        db.session.flush()

    return tags


def sweep_orphan_tags(user_id):
    """Delete Tag rows for this user that no longer have any linked cards.
    Call after card delete or after reassigning card.tags on an existing card."""
    db.session.execute(
        delete(Tag).where(
            Tag.user_id == user_id,
            ~Tag.cards.any(),
        )
    )


def delete_cards_for_user(user_id, cards):
    """Delete cards and related session/tag rows in a way that preserves ORM cleanup."""
    card_ids = [card.id for card in cards]
    if not card_ids:
        return 0

    db.session.execute(
        text(
            "DELETE FROM session_card_state WHERE card_id IN :card_ids"
        ).bindparams(bindparam("card_ids", expanding=True)),
        {"card_ids": card_ids},
    )
    db.session.execute(
        delete(ReviewMode).where(
            ReviewMode.review_id.in_(select(Review.id).where(Review.card_id.in_(card_ids)))
        )
    )
    db.session.execute(
        delete(Review).where(Review.card_id.in_(card_ids))
    )

    for card in cards:
        db.session.delete(card)

    sweep_orphan_tags(user_id)
    return len(card_ids)


@card_bp.route('/')
@login_required
def view_cards():
    """View all cards with pagination, sorting, filtering, and tag filtering."""
    view_mode = request.args.get('view', 'deck')
    if view_mode != 'table':
        view_mode = 'deck'
    default_per_page = 15 if view_mode == 'table' else 10
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', default_per_page, type=int)
    sort_by = request.args.get('sort_by', 'id')
    sort_order = request.args.get('sort_order', 'asc')
    status_filter = request.args.get('status', 'all')
    search_query = request.args.get('search', '')
    tags_param = request.args.get('tags', '')

    # Start building the query
    query = Card.query.options(selectinload(Card.tags)).filter_by(user_id=current_user.id)

    # Apply tag filtering
    tag_names = _parse_tags_input(tags_param)
    if tag_names:
        query = query.filter(Card.tags.any(Tag.name.in_(tag_names)))

    # Apply search if provided
    if search_query:
        query = query.filter(or_(
            Card.front.ilike(f'%{search_query}%'),
            Card.back.ilike(f'%{search_query}%')
        ))

    # Apply status filter
    if status_filter != 'all':
        if status_filter == 'no_reviews':
            query = query.filter(Card.last_rating.is_(None))
        else:
            query = query.filter(Card.last_rating == status_filter)

    # Apply sorting
    if sort_by == 'next_due':
        if sort_order == 'asc':
            query = query.order_by(Card.next_due.is_(None), Card.next_due.asc())
        else:
            query = query.order_by(Card.next_due.is_(None).desc(), Card.next_due.desc())
    elif sort_by == 'last_reviewed':
        if sort_order == 'asc':
            query = query.order_by(Card.last_reviewed.is_(None), Card.last_reviewed.asc())
        else:
            query = query.order_by(Card.last_reviewed.is_(None).desc(), Card.last_reviewed.desc())
    else:
        query = query.order_by(Card.id.asc()) if sort_order == 'asc' else query.order_by(Card.id.desc())

    # Paginate the results
    pagination = query.paginate(page=page, per_page=per_page, error_out=False)
    cards = pagination.items

    card_statuses = []
    for card in cards:
        card_display = {
            'id': card.id,
            'front': preprocess_markdown(card.front),
            'back': preprocess_markdown(card.back),
            'user_id': card.user_id,
            'tags': [t.name for t in card.tags]
        }

        last_rating = card.last_rating
        next_due = card.next_due
        last_reviewed = card.last_reviewed

        if next_due:
            if next_due.tzinfo is None:
                next_due = next_due.replace(tzinfo=UTC)
            due_str = next_due.isoformat()
        else:
            due_str = None

        if last_reviewed:
            if last_reviewed.tzinfo is None:
                last_reviewed = last_reviewed.replace(tzinfo=UTC)
            last_reviewed_str = last_reviewed.isoformat()
        else:
            last_reviewed_str = None

        card_statuses.append({
            'card': card_display,
            'last_rating': last_rating,
            'due_str': due_str,
            'last_reviewed_str': last_reviewed_str
        })

    status_options = ['all', 'no_reviews', 'Again', 'Hard', 'Good', 'Easy']

    total_card_count = Card.query.filter_by(user_id=current_user.id).count()

    # Get all tags for the user (for the filter UI)
    all_tags = Tag.query.filter_by(user_id=current_user.id).order_by(Tag.name).all()

    return render_template(
        'cards.html',
        view_mode=view_mode,
        card_statuses=card_statuses,
        pagination=pagination,
        current_page=page,
        per_page=per_page,
        sort_by=sort_by,
        sort_order=sort_order,
        status_filter=status_filter,
        search_query=search_query,
        status_options=status_options,
        total_card_count=total_card_count,
        all_tags=all_tags,
        active_tags=tag_names,
        tags_param=tags_param
    )


@card_bp.route('/add', methods=['GET', 'POST'])
@login_required
def add_card():
    """Add a new card."""
    if request.method == 'GET':
        card_count = Card.query.filter_by(user_id=current_user.id).count()
        all_tags = Tag.query.filter_by(user_id=current_user.id).order_by(Tag.name).all()
        return render_template('add_card.html', card_count=card_count, all_tags=all_tags)

    # POST
    front = sanitize_card_content(request.form['front'])
    back = sanitize_card_content(request.form['back'])
    tags_input = request.form.get('tags', '')

    card = Card(front=front, back=back, user_id=current_user.id)

    tag_names = _parse_tags_input(tags_input)
    if tag_names:
        card.tags = get_or_create_tags(current_user.id, tag_names)

    db.session.add(card)
    db.session.commit()

    if request.form.get('add_another'):
        return redirect(url_for('card.add_card'))
    return redirect(url_for('card.view_cards'))


@card_bp.route('/upload', methods=['GET', 'POST'])
@login_required
def upload_cards():
    """Upload multiple cards from a JSON file."""
    if request.method == 'GET':
        return render_template('upload_cards.html')

    # POST request - handle file upload
    if 'file' not in request.files:
        flash('No file uploaded', 'error')
        return render_template('upload_cards.html')

    file = request.files['file']
    if file.filename == '':
        flash('No file selected', 'error')
        return render_template('upload_cards.html')

    if not file.filename.lower().endswith('.json'):
        flash('Please upload a JSON file', 'error')
        return render_template('upload_cards.html')

    try:
        data = json.load(file)

        # Handle both formats: array of cards OR object with cards
        cards_data = []
        if isinstance(data, list):
            cards_data = data
        elif isinstance(data, dict) and 'cards' in data:
            cards_data = data.get('cards', [])
        else:
            flash('JSON file must contain either an array of cards or an object with cards', 'error')
            return render_template('upload_cards.html')

        if not cards_data:
            flash('No cards found in the file', 'error')
            return render_template('upload_cards.html')

        # Parse, sanitize, and validate all cards before touching the database.
        parsed_cards = []
        uploaded_uuids = set()
        all_tag_names = set()

        for card_data in cards_data:
            if not isinstance(card_data, dict) or 'front' not in card_data or 'back' not in card_data:
                continue

            front = sanitize_card_content(str(card_data['front']).strip())
            back = sanitize_card_content(str(card_data['back']).strip())

            if not front or not back:
                continue

            # Extract card_uuid if present
            card_uuid = card_data.get('card_uuid')
            if card_uuid:
                card_uuid = str(card_uuid).strip()
                if not card_uuid:
                    card_uuid = None
                elif len(card_uuid) > 36:
                    flash(f'Error: card_uuid "{card_uuid[:20]}..." is too long (max 36 characters). Upload aborted.', 'error')
                    db.session.rollback()
                    return render_template('upload_cards.html')

            # Extract tags from card data
            card_tag_names = []
            if 'tags' in card_data and isinstance(card_data['tags'], list):
                card_tag_names = list(dict.fromkeys(
                    str(t).strip().lower() for t in card_data['tags'] if str(t).strip()
                ))
            if 'category' in card_data and card_data['category']:
                cat = str(card_data['category']).strip().lower()
                if cat and cat not in card_tag_names:
                    card_tag_names.append(cat)

            if card_uuid:
                uploaded_uuids.add(card_uuid)
            all_tag_names.update(card_tag_names)
            parsed_cards.append((front, back, card_uuid, card_tag_names))

        # Prefetch existing fronts/UUIDs, matched cards for update, and all tags in bulk.
        existing_rows = db.session.execute(
            select(Card.card_uuid, Card.front).where(Card.user_id == current_user.id)
        ).all()
        front_counts = Counter(existing_front.strip().lower() for _, existing_front in existing_rows)
        existing_uuids = {existing_uuid for existing_uuid, _ in existing_rows}

        matched_uuids = uploaded_uuids & existing_uuids
        cards_by_uuid = {}
        if matched_uuids:
            matched_cards = (
                Card.query
                .options(selectinload(Card.tags))
                .filter(Card.user_id == current_user.id, Card.card_uuid.in_(matched_uuids))
                .all()
            )
            cards_by_uuid = {c.card_uuid: c for c in matched_cards}

        tags_by_name = (
            {t.name: t for t in get_or_create_tags(current_user.id, sorted(all_tag_names))}
            if all_tag_names else {}
        )

        # Process cards with UUID-aware logic without per-card autoflush queries.
        new_cards_added = 0
        cards_updated = 0
        duplicates_skipped = 0
        new_cards = []

        with db.session.no_autoflush:
            for front, back, card_uuid, card_tag_names in parsed_cards:
                # Priority 1: Check for UUID match
                if card_uuid and card_uuid in cards_by_uuid:
                    existing_card = cards_by_uuid[card_uuid]
                    front_counts[existing_card.front.strip().lower()] -= 1
                    existing_card.front = front
                    existing_card.back = back
                    front_counts[front.lower()] += 1
                    if card_tag_names:
                        existing_card.tags = [tags_by_name[name] for name in card_tag_names]
                    cards_updated += 1
                    continue

                # Priority 2: Check for duplicate by front text
                normalized_front = front.lower()
                if front_counts[normalized_front] > 0:
                    duplicates_skipped += 1
                else:
                    assigned_uuid = card_uuid or str(uuid.uuid4())

                    new_card = Card(
                        front=front,
                        back=back,
                        user_id=current_user.id,
                        card_uuid=assigned_uuid
                    )
                    if card_tag_names:
                        new_card.tags = [tags_by_name[name] for name in card_tag_names]
                    new_cards.append(new_card)
                    cards_by_uuid[assigned_uuid] = new_card
                    front_counts[normalized_front] += 1
                    new_cards_added += 1

        if new_cards:
            db.session.add_all(new_cards)

        sweep_orphan_tags(current_user.id)
        db.session.commit()

        messages = []
        if new_cards_added > 0:
            messages.append(f'{new_cards_added} new cards added')
        if cards_updated > 0:
            messages.append(f'{cards_updated} cards updated')
        if duplicates_skipped > 0:
            messages.append(f'{duplicates_skipped} duplicates skipped')

        if messages:
            flash('. '.join(messages).capitalize() + '.', 'success')
        else:
            flash('No valid cards found in the file.', 'warning')

        return redirect(url_for('card.view_cards'))

    except json.JSONDecodeError as e:
        flash(f'Invalid JSON file format: {str(e)}. Please check your file syntax.', 'error')
        return render_template('upload_cards.html')
    except Exception:
        flash('An error occurred while uploading cards. Please try again.', 'error')
        return render_template('upload_cards.html')


@card_bp.route('/<int:card_id>/delete', methods=['POST'])
@login_required
def delete_card(card_id):
    """Delete a card."""
    card = db.session.get(Card, card_id)

    if not card or card.user_id != current_user.id:
        abort(404)

    try:
        delete_cards_for_user(current_user.id, [card])
        db.session.commit()

        flash('Card deleted successfully.')
    except Exception:
        db.session.rollback()
        flash('Error deleting card. Please try again.', 'error')

    return redirect(url_for('card.view_cards'))


@card_bp.route('/export')
@login_required
def export_cards():
    """Export cards to JSON format, optionally filtered by tags."""
    tags_param = request.args.get('tags', '')
    tag_names = _parse_tags_input(tags_param)

    query = Card.query.filter_by(user_id=current_user.id).options(selectinload(Card.tags))
    if tag_names:
        query = query.filter(Card.tags.any(Tag.name.in_(tag_names)))

    cards = query.all()
    export_data = {
        'cards': [
            {
                'card_uuid': card.card_uuid,
                'front': card.front,
                'back': card.back,
                'tags': [t.name for t in card.tags]
            } for card in cards
        ]
    }

    filename = "cards"
    if tag_names:
        filename = f"cards_{'_'.join(tag_names)}"

    return send_file(
        io.BytesIO(json.dumps(export_data, indent=2).encode('utf-8')),
        mimetype='application/json',
        as_attachment=True,
        download_name=f"{filename}.json"
    )


@card_bp.route('/import', methods=['GET', 'POST'])
@login_required
def import_cards():
    """Import cards from JSON file."""
    if request.method == 'POST':
        if 'file' not in request.files:
            flash('No file part', 'error')
            return redirect(request.url)
        file = request.files['file']
        if file.filename == '':
            flash('No selected file', 'error')
            return redirect(request.url)
        if file:
            try:
                data = json.load(file)
                cards = data.get('cards', [])

                # If the file has a deck_name, use it as a tag
                import_tag_name = None
                deck_name = data.get('deck_name', data.get('deck', ''))
                custom_tag = request.form.get('import_tag', '').strip().lower()
                if custom_tag:
                    import_tag_name = custom_tag
                elif deck_name:
                    import_tag_name = deck_name.strip().lower()

                if not cards:
                    flash('No cards found in the import file', 'error')
                    return redirect(request.url)

                # Prefetch/create all referenced tags in a single batch.
                parsed_import = []
                all_import_tag_names = set()
                if import_tag_name:
                    all_import_tag_names.add(import_tag_name)

                for c in cards:
                    front = c['front']
                    back = c['back']
                    card_tag_names = []
                    if 'tags' in c and isinstance(c['tags'], list):
                        card_tag_names = [str(t).strip().lower() for t in c['tags'] if str(t).strip()]
                    combined = list(dict.fromkeys(([import_tag_name] if import_tag_name else []) + card_tag_names))
                    all_import_tag_names.update(combined)
                    parsed_import.append((front, back, combined))

                tags_by_name = (
                    {t.name: t for t in get_or_create_tags(current_user.id, sorted(all_import_tag_names))}
                    if all_import_tag_names else {}
                )

                new_cards = []
                for front, back, combined in parsed_import:
                    card = Card(front=front, back=back, user_id=current_user.id)
                    if combined:
                        card.tags = [tags_by_name[name] for name in combined]
                    new_cards.append(card)

                db.session.add_all(new_cards)
                db.session.commit()
                flash(f'Successfully imported {len(cards)} cards!', 'success')
                return redirect(url_for('card.view_cards'))
            except json.JSONDecodeError:
                flash('Invalid JSON file', 'error')
                return redirect(request.url)
            except KeyError as e:
                flash(f'Missing required field in JSON: {str(e)}', 'error')
                return redirect(request.url)
            except Exception as e:
                flash(f'Error importing cards: {str(e)}', 'error')
                return redirect(request.url)

    return render_template('import_cards.html')
