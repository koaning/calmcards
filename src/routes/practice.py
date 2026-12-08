"""Practice session routes and FSRS integration."""
import json
import random
import uuid
from datetime import UTC, datetime, timedelta

from flask import (
    Blueprint,
    abort,
    flash,
    jsonify,
    make_response,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import current_user, login_required
from fsrs import Rating
from sqlalchemy import and_, func, or_
from sqlalchemy.orm import joinedload

from src.content.markdown import preprocess_markdown
from src.extensions import db
from src.models import Card, PracticeSession, ReviewMode, SessionCardState, Tag
from src.scheduling.choices import CORRECT_RATING, WRONG_RATING, build_options, single_tag
from src.scheduling.review import apply_rating
from src.scheduling.scheduler import calculate_session_stats

practice_bp = Blueprint('practice', __name__)

CARD_COUNT_CHOICES = (5, 10, 20, 50)
DEFAULT_CARD_COUNT = 20
MIN_CARD_COUNT = 5
MAX_CARD_COUNT = 100


def _wants_choice(src):
    """Whether the request asks for multiple choice (``choice=1``)."""
    return (src.get('choice') or '').lower() in ('1', 'true', 'on', 'yes')


def _params_from_request():
    """Read practice-session params from query string or form body."""
    src = request.values
    tags_param = (src.get('tags') or '').strip()

    card_count_raw = src.get('card_count')
    if card_count_raw:
        try:
            card_count = int(card_count_raw)
        except (TypeError, ValueError):
            abort(400, description='card_count must be an integer')
    else:
        card_count = DEFAULT_CARD_COUNT
    card_count = max(MIN_CARD_COUNT, min(MAX_CARD_COUNT, card_count))

    def str_to_bool(v):
        return v.lower() in ('1', 'true', 'on', 'yes')

    # Checkboxes only send a value if checked. Default to True if missing (direct link compatibility).
    include_new = True if src.get('include_new') is None else src.get('include_new', type=str_to_bool)
    flagged_only = src.get('flagged_only', False, type=str_to_bool)

    ratings = [r.strip() for r in src.get('ratings', '').split(',') if r.strip()]
    min_diff = src.get('min_difficulty', type=float)
    max_diff = src.get('max_difficulty', type=float)
    last_seen_days = src.get('last_seen_days', type=int)
    custom_session = src.get('custom_session', '0') in ('1', 'true', 'True', 'on')

    return tags_param, card_count, include_new, flagged_only, ratings, min_diff, max_diff, last_seen_days, custom_session


@practice_bp.route('/practice/', methods=['GET'])
@practice_bp.route('/practice', methods=['GET'])
@login_required
def practice_home():
    """Practice landing page: stats + Quick Start + customize form."""
    now = datetime.now(UTC)

    cards = Card.query.filter_by(user_id=current_user.id).all()

    due_count = 0
    new_count = 0
    flagged_count = 0
    for c in cards:
        nd = c.next_due
        if nd and nd.tzinfo is None:
            nd = nd.replace(tzinfo=UTC)
        if nd is None:
            new_count += 1
        elif nd <= now:
            due_count += 1
        if c.flagged:
            flagged_count += 1

    tags = Tag.query.filter_by(user_id=current_user.id).order_by(Tag.name).all()

    def iso_utc(dt):
        if dt is None:
            return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt.isoformat()

    practice_cards_data = [
        {
            'id': card.id,
            'flagged': card.flagged,
            'tags': [tag.name for tag in card.tags],
            'last_rating': card.last_rating,
            'difficulty': card.difficulty,
            'last_reviewed': iso_utc(card.last_reviewed),
            'next_due': iso_utc(card.next_due),
        }
        for card in cards
    ]
    return render_template(
        'practice.html',
        due_count=due_count,
        new_count=new_count,
        flagged_count=flagged_count,
        total_count=len(cards),
        quick_start_count=due_count + new_count,
        practice_cards_data=practice_cards_data,
        practice_now=now.isoformat(),
        tags=tags,
        card_count_choices=CARD_COUNT_CHOICES,
        default_card_count=DEFAULT_CARD_COUNT,
        min_card_count=MIN_CARD_COUNT,
        max_card_count=MAX_CARD_COUNT,
    )


@practice_bp.route('/practice/start', methods=['GET', 'POST'])
@login_required
def start_practice_session():
    """Start a new practice session, optionally filtered/customized."""
    (tags_param, card_count, include_new, flagged_only,
     ratings, min_diff, max_diff, last_seen_days, custom_session) = _params_from_request()
    practice_direction = request.values.get('direction', 'forward')
    if practice_direction not in {'forward', 'mixed'}:
        practice_direction = 'forward'
    tag_names = [t.strip().lower() for t in tags_param.split(',') if t.strip()] if tags_param else []

    # Resume an active session only on plain Quick Start (no customization).
    is_quick_start = (
        not custom_session
        and not tags_param
        and card_count == DEFAULT_CARD_COUNT
        and include_new is True
        and flagged_only is False
        and not ratings
        and min_diff is None
        and max_diff is None
        and last_seen_days is None
    )
    if is_quick_start:
        active_session = PracticeSession.query.filter_by(
            user_id=current_user.id,
            completed=False,
            tag_filter=None,
        ).first()
        if active_session:
            return redirect(url_for('practice.practice_session', token=active_session.session_token))

    # Get cards for this user, optionally filtered by tags / flagged / performance
    query = Card.query.filter_by(user_id=current_user.id)
    if tag_names:
        query = query.filter(Card.tags.any(Tag.name.in_(tag_names)))
    if flagged_only:
        query = query.filter(Card.flagged.is_(True))

    # Apply performance filters. These usually apply to cards that have been reviewed.
    # If include_new is True, we want to make sure new cards are NOT excluded by these filters.
    perf_filters = []
    if ratings:
        perf_filters.append(Card.last_rating.in_(ratings))
    if min_diff is not None:
        perf_filters.append(Card.difficulty >= min_diff)
    if max_diff is not None:
        perf_filters.append(Card.difficulty <= max_diff)
    if last_seen_days is not None:
        cutoff = datetime.now(UTC) - timedelta(days=last_seen_days)
        perf_filters.append(Card.last_reviewed >= cutoff)

    if perf_filters:
        if include_new:
            # Performance filters apply only to reviewed cards.
            # We include: (reviewed AND matches filters) OR (not reviewed).
            query = query.filter(or_(
                and_(Card.last_reviewed.is_not(None), *perf_filters),
                Card.last_reviewed.is_(None)
            ))
        else:
            # Performance filters apply only to reviewed cards.
            query = query.filter(and_(Card.last_reviewed.is_not(None), *perf_filters))

    cards = query.all()

    if not cards:
        flash('No cards to practice.')
        return redirect(url_for('practice.practice_home'))

    # Create a new practice session
    session = PracticeSession(
        user_id=current_user.id,
        start_time=datetime.now(UTC),
        last_activity=datetime.now(UTC),
        session_token=str(uuid.uuid4()),
        tag_filter=tags_param if tags_param else None
    )
    db.session.add(session)
    db.session.flush()

    # Separate due cards, new cards, and other filtered cards
    due_cards = []
    new_cards = []
    other_cards = []

    now = datetime.now(UTC)
    for card in cards:
        next_due = card.next_due
        if next_due and next_due.tzinfo is None:
            next_due = next_due.replace(tzinfo=UTC)

        if next_due and next_due <= now:
            due_cards.append(card)
        elif next_due is None:
            new_cards.append(card)
        else:
            other_cards.append(card)

    practice_cards = due_cards[:card_count]
    if include_new and len(practice_cards) < card_count:
        remaining_slots = card_count - len(practice_cards)
        practice_cards.extend(new_cards[:remaining_slots])

    if custom_session and len(practice_cards) < card_count:
        remaining_slots = card_count - len(practice_cards)
        practice_cards.extend(other_cards[:remaining_slots])

    if not practice_cards:
        flash('No cards are due for review.')
        db.session.rollback()
        return redirect(url_for('practice.practice_home'))

    # Preserve which cards qualify for the session, but vary their presentation order.
    random.shuffle(practice_cards)

    # Create card states for the session
    for i, card in enumerate(practice_cards):
        card_state = SessionCardState(
            session_id=session.id,
            card_id=card.id,
            status='pending',
            position=i
        )
        db.session.add(card_state)

    session.total_cards = len(practice_cards)
    db.session.commit()

    session_args = {'token': session.session_token}
    if practice_direction != 'forward':
        session_args['direction'] = practice_direction
    # Multiple choice draws its wrong options from one tag, so it only applies
    # when exactly one tag was picked.
    if _wants_choice(request.values) and single_tag(tags_param):
        session_args['choice'] = '1'
    return redirect(url_for('practice.practice_session', **session_args))


@practice_bp.route('/practice/session', methods=['GET'])
@login_required
def practice_session():
    """Display the current practice session."""
    token = request.args.get('token')
    if not token:
        flash('No session token provided')
        return redirect(url_for('card.view_cards'))

    session = PracticeSession.query.filter_by(session_token=token).first()
    if not session:
        abort(404)

    if session.user_id != current_user.id:
        abort(404)

    session.last_activity = datetime.now(UTC)

    if session.completed:
        return redirect(url_for('practice.end_session', token=token))

    show_back = request.args.get('show_back', '0') == '1'
    practice_direction = request.args.get('direction', 'forward')
    if practice_direction not in {'forward', 'mixed'}:
        practice_direction = 'forward'
    practice_choice = _wants_choice(request.args) and single_tag(session.tag_filter) is not None

    card_state = (SessionCardState.query
                 .filter(SessionCardState.session_id == session.id)
                 .filter(SessionCardState.status == 'pending')
                 .order_by(SessionCardState.position)
                 .first())

    if not card_state:
        card_state = (SessionCardState.query
                     .filter(SessionCardState.session_id == session.id)
                     .filter(SessionCardState.status == 'again')
                     .order_by(SessionCardState.position)
                     .first())

    if not card_state:
        session.completed = True
        session.end_time = datetime.now(UTC)
        db.session.commit()

        if request.headers.get('HX-Request') == 'true':
            stats = calculate_session_stats(session)
            return render_template('partials/session_complete.html', session=session, stats=stats)
        else:
            return jsonify({
                'redirect': url_for('practice.end_session', token=token)
            })

    card = db.session.get(Card, card_state.card_id)

    card_display = {
        'front': preprocess_markdown(card.front),
        'back': preprocess_markdown(card.back),
        'id': card.id,
        'state_id': card_state.id
    }

    progress = {
        'total': session.total_cards,
        'completed': min(session.cards_completed, session.total_cards),
        'remaining': max(0, session.total_cards - session.cards_completed)
    }

    db.session.commit()

    if request.headers.get('HX-Request') == 'true':
        return render_template(
            'partials/card_content.html',
            session=session,
            card=card_display,
            show_back=show_back,
            progress=progress
        )

    font_class_map = {'sans': '', 'serif': 'font-serif'}
    font_class = font_class_map.get(getattr(current_user, 'card_style', 'sans') or 'sans', '')

    return render_template(
        'practice_session.html',
        session=session,
        card=card_display,
        show_back=show_back,
        progress=progress,
        hide_header_footer=True,
        font_class=font_class,
        practice_direction=practice_direction,
        practice_choice=practice_choice,
    )


@practice_bp.route('/api/session/rate', methods=['POST'])
@login_required
def rate_card():
    """Rate a card and update FSRS state."""
    token = request.args.get('token')
    if not token:
        return jsonify({'error': 'No session token provided'}), 400

    session = (PracticeSession.query
              .filter_by(session_token=token)
              .filter_by(user_id=current_user.id)
              .first())

    if not session:
        return jsonify({'error': 'Session not found or not authorized'}), 404

    session.last_activity = datetime.now(UTC)

    rating_value = request.form.get('rating')
    card_state_id = request.form.get('card_state_id')
    mode = request.form.get('mode') or None

    if not rating_value or not card_state_id:
        return jsonify({'error': 'Missing rating or card state ID'}), 400

    try:
        rating = Rating[rating_value]
    except KeyError:
        return jsonify({'error': 'Invalid rating value'}), 400

    if mode not in (None, 'choice'):
        return jsonify({'error': 'Invalid mode'}), 400
    if mode == 'choice' and rating.name not in (CORRECT_RATING, WRONG_RATING):
        return jsonify({'error': f'Multiple choice rates {WRONG_RATING} or {CORRECT_RATING}'}), 400

    card_state = db.session.get(SessionCardState, card_state_id)
    if not card_state or card_state.session_id != session.id:
        return jsonify({'error': 'Card state not found or not part of this session'}), 404

    card = db.session.get(Card, card_state.card_id)
    if not card:
        return jsonify({'error': 'Card not found'}), 404

    now = datetime.now(UTC)
    review = apply_rating(card, current_user.id, rating, session_id=session.id, reviewed_at=now)
    if mode:
        db.session.add(ReviewMode(review=review, mode=mode))

    if rating == Rating.Again:
        max_position = db.session.query(func.max(SessionCardState.position)).filter_by(session_id=session.id).scalar() or 0
        card_state.position = max_position + 1
        card_state.status = 'again'
    else:
        card_state.status = 'completed'
        session.cards_completed += 1

    remaining_cards = (db.session.query(SessionCardState)
                      .filter(SessionCardState.session_id == session.id)
                      .filter(SessionCardState.status.in_(['pending', 'again']))
                      .count())

    if remaining_cards == 0:
        session.completed = True
        session.end_time = now
        db.session.commit()

        stats = calculate_session_stats(session)

        if request.headers.get('HX-Request'):
            return render_template('partials/session_complete.html', session=session, stats=stats)
        else:
            return jsonify({
                'redirect': url_for('practice.end_session', token=token)
            })

    db.session.commit()

    next_card_state = (SessionCardState.query
                      .filter_by(session_id=session.id, status='pending')
                      .order_by(SessionCardState.position)
                      .first())

    if not next_card_state:
        next_card_state = (SessionCardState.query
                          .filter_by(session_id=session.id, status='again')
                          .order_by(SessionCardState.position)
                          .first())

    if not next_card_state:
        session.completed = True
        session.end_time = datetime.now(UTC)
        db.session.commit()

        stats = calculate_session_stats(session)

        if request.headers.get('HX-Request'):
            return render_template('partials/session_complete.html', session=session, stats=stats)

        return redirect(url_for('card.view_cards'))

    next_card = db.session.get(Card, next_card_state.card_id)

    card_display = {
        'front': preprocess_markdown(next_card.front),
        'back': preprocess_markdown(next_card.back),
        'id': next_card.id,
        'state_id': next_card_state.id
    }

    progress = {
        'total': session.total_cards,
        'completed': min(session.cards_completed, session.total_cards),
        'remaining': max(0, session.total_cards - session.cards_completed)
    }

    if request.headers.get('HX-Request'):
        progress = {
            'total': session.total_cards,
            'completed': session.cards_completed,
            'remaining': max(0, session.total_cards - session.cards_completed)
        }

        response = make_response(render_template(
            'partials/card_content.html',
            session=session,
            card=card_display,
            show_back=False,
            progress=progress
        ))

        response.headers['HX-Trigger'] = json.dumps({
            'updateProgress': progress
        })

        return response

    return jsonify({
        'card': card_display,
        'progress': progress
    })


@practice_bp.route('/api/session/cards')
@login_required
def get_session_cards():
    """Get all cards for a practice session (frontend-driven practice)."""
    token = request.args.get('token')
    if not token:
        return jsonify({'error': 'No session token provided'}), 400

    session = (PracticeSession.query
               .filter_by(session_token=token)
               .filter_by(user_id=current_user.id)
               .first())

    if not session:
        return jsonify({'error': 'Session not found or not authorized'}), 404

    if session.completed:
        return jsonify({'error': 'Session already completed'}), 400

    card_states = (SessionCardState.query
                   .options(joinedload(SessionCardState.card).joinedload(Card.tags))
                   .filter_by(session_id=session.id)
                   .filter(SessionCardState.status.in_(['pending', 'again']))
                   .order_by(SessionCardState.position)
                   .options(joinedload(SessionCardState.card).joinedload(Card.tags))
                   .all())

    # Multiple choice: options for both directions, drawn from the session's one tag.
    choice_tag = single_tag(session.tag_filter) if _wants_choice(request.args) else None
    choice_pool = []
    if choice_tag:
        choice_pool = (Card.query
                       .filter_by(user_id=current_user.id)
                       .filter(Card.tags.any(Tag.name == choice_tag))
                       .all())

    cards_data = []
    for cs in card_states:
        card = cs.card
        choices = None
        if choice_tag:
            choices = {
                'forward': build_options(card, choice_pool, 'back'),
                'reverse': build_options(card, choice_pool, 'front'),
            }
        cards_data.append({
            'id': card.id,
            'cardId': card.id,
            'stateId': cs.id,
            # Display HTML (widgets expanded, as everywhere else cards render)
            # plus the raw Markdown for the edit modal.
            'front': preprocess_markdown(card.front),
            'back': preprocess_markdown(card.back),
            'front_raw': card.front,
            'back_raw': card.back,
            'status': cs.status,
            'flagged': card.flagged,
            'tags': [t.name for t in card.tags],
            'choices': choices,
        })

    # Build session label
    session_label = 'All Cards'
    if session.tag_filter:
        session_label = f'Tags: {session.tag_filter}'

    return jsonify({
        'session': {
            'token': session.session_token,
            'totalCards': session.total_cards,
            'cardsCompleted': session.cards_completed,
            'deckName': session_label
        },
        'cards': cards_data
    })


@practice_bp.route('/api/session/progress')
@login_required
def session_progress():
    """Get the current progress of a practice session."""
    token = request.args.get('token')
    if not token:
        return jsonify({'error': 'No session token provided'}), 400

    try:
        session = (PracticeSession.query
                  .filter_by(session_token=token)
                  .filter_by(user_id=current_user.id)
                  .first())

        if not session:
            return jsonify({'error': 'Session not found or not authorized'}), 404

        progress = {
            'total': session.total_cards,
            'completed': session.cards_completed,
            'remaining': max(0, session.total_cards - session.cards_completed)
        }

        if request.headers.get('HX-Request'):
            return render_template('partials/progress_bar.html', progress=progress)

        return jsonify(progress)

    except Exception:
        return jsonify({'error': 'An error occurred while fetching session progress'}), 500


@practice_bp.route('/api/session/end')
@login_required
def end_session():
    """End a practice session and show results."""
    token = request.args.get('token')
    if not token:
        flash('No session token provided')
        return redirect(url_for('card.view_cards'))

    session = (PracticeSession.query
              .filter_by(session_token=token)
              .filter_by(user_id=current_user.id)
              .first())

    if not session:
        flash('Session not found or not authorized')
        return redirect(url_for('card.view_cards'))

    if not session.completed:
        session.completed = True
        session.end_time = datetime.now(UTC)
        db.session.commit()

    stats = calculate_session_stats(session)

    return render_template('session_end.html', session=session, stats=stats)
