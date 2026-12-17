"""Practice session routes and FSRS integration."""
import json
import random
import time
import uuid
from collections import defaultdict
from datetime import UTC, datetime, timedelta

from flask import (
    Blueprint,
    abort,
    current_app,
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
from sqlalchemy import and_, func, insert, or_, select
from sqlalchemy.orm import joinedload

from src import judge_log
from src.content.markdown import preprocess_markdown
from src.extensions import db, limiter
from src.judge import JudgeError, get_judge, judge_available, suggested_rating
from src.models import Card, PracticeSession, ReviewMode, SessionCardState, Tag, card_tags
from src.scheduling.choices import CORRECT_RATING, WRONG_RATING, build_options, single_tag
from src.scheduling.review import apply_rating
from src.scheduling.scheduler import calculate_session_stats
from src.stt import (
    DEFAULT_MAX_AUDIO_BYTES,
    STTError,
    client_stt_config,
    get_transcriber,
    stt_available,
    warm_stt_in_background,
)

practice_bp = Blueprint('practice', __name__)

CARD_COUNT_CHOICES = (5, 10, 20, 50)
DEFAULT_CARD_COUNT = 20
MIN_CARD_COUNT = 5
MAX_CARD_COUNT = 100
# Longer typed answers are cut off before they reach the judge or the log.
MAX_TYPED_ANSWER = 2000


def _wants_choice(src):
    """Whether the request asks for multiple choice (``choice=1``)."""
    return (src.get('choice') or '').lower() in ('1', 'true', 'on', 'yes')


def _wants_text(src):
    """Whether the request asks for text mode (``text=1``) and a judge is configured."""
    return (src.get('text') or '').lower() in ('1', 'true', 'on', 'yes') and judge_available()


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

    card_rows = db.session.execute(
        select(
            Card.id,
            Card.flagged,
            Card.last_rating,
            Card.difficulty,
            Card.last_reviewed,
            Card.next_due,
        ).where(Card.user_id == current_user.id)
    ).all()

    tag_rows = db.session.execute(
        select(card_tags.c.card_id, Tag.name)
        .join(Tag, Tag.id == card_tags.c.tag_id)
        .where(Tag.user_id == current_user.id)
    ).all()
    tags_by_card = defaultdict(list)
    for card_id, tag_name in tag_rows:
        tags_by_card[card_id].append(tag_name)

    tags = db.session.execute(
        select(Tag.name).where(Tag.user_id == current_user.id).order_by(Tag.name)
    ).all()

    def iso_utc(dt):
        if dt is None:
            return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt.isoformat()

    due_count = 0
    new_count = 0
    flagged_count = 0
    practice_cards_data = []
    for card_id, flagged, last_rating, difficulty, last_reviewed, next_due in card_rows:
        nd = next_due
        if nd and nd.tzinfo is None:
            nd = nd.replace(tzinfo=UTC)
        if nd is None:
            new_count += 1
        elif nd <= now:
            due_count += 1
        if flagged:
            flagged_count += 1

        practice_cards_data.append({
            'id': card_id,
            'flagged': flagged,
            'tags': tags_by_card.get(card_id, []),
            'last_rating': last_rating,
            'difficulty': difficulty,
            'last_reviewed': iso_utc(last_reviewed),
            'next_due': iso_utc(next_due),
        })

    return render_template(
        'practice.html',
        due_count=due_count,
        new_count=new_count,
        flagged_count=flagged_count,
        total_count=len(card_rows),
        quick_start_count=due_count + new_count,
        practice_cards_data=practice_cards_data,
        practice_now=now.isoformat(),
        tags=tags,
        card_count_choices=CARD_COUNT_CHOICES,
        default_card_count=DEFAULT_CARD_COUNT,
        min_card_count=MIN_CARD_COUNT,
        max_card_count=MAX_CARD_COUNT,
        text_mode_available=judge_available(),
        stt_mode_available=stt_available(),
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
            resume_args = {'token': active_session.session_token}
            if _wants_text(request.values):
                resume_args['text'] = '1'
            return redirect(url_for('practice.practice_session', **resume_args))

    # Build filtered card-id query without hydrating full Card text/tags.
    now = datetime.now(UTC)
    now_naive = now.replace(tzinfo=None)
    base_stmt = select(Card.id).where(Card.user_id == current_user.id)
    if tag_names:
        base_stmt = base_stmt.where(Card.tags.any(Tag.name.in_(tag_names)))
    if flagged_only:
        base_stmt = base_stmt.where(Card.flagged.is_(True))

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
        cutoff = (now - timedelta(days=last_seen_days)).replace(tzinfo=None)
        perf_filters.append(Card.last_reviewed >= cutoff)

    if perf_filters:
        if include_new:
            # Performance filters apply only to reviewed cards.
            # We include: (reviewed AND matches filters) OR (not reviewed).
            base_stmt = base_stmt.where(or_(
                and_(Card.last_reviewed.is_not(None), *perf_filters),
                Card.last_reviewed.is_(None)
            ))
        else:
            # Performance filters apply only to reviewed cards.
            base_stmt = base_stmt.where(and_(Card.last_reviewed.is_not(None), *perf_filters))

    # Select up to card_count rows: due cards first, then new cards, then other (custom_session).
    practice_cards = list(db.session.execute(
        base_stmt.where(Card.next_due.is_not(None), Card.next_due <= now_naive).limit(card_count)
    ).all())

    if include_new and len(practice_cards) < card_count:
        remaining_slots = card_count - len(practice_cards)
        practice_cards.extend(db.session.execute(
            base_stmt.where(Card.next_due.is_(None)).limit(remaining_slots)
        ).all())

    if custom_session and len(practice_cards) < card_count:
        remaining_slots = card_count - len(practice_cards)
        practice_cards.extend(db.session.execute(
            base_stmt.where(Card.next_due.is_not(None), Card.next_due > now_naive).limit(remaining_slots)
        ).all())

    if not practice_cards:
        has_any = db.session.execute(base_stmt.limit(1)).first() is not None
        flash('No cards are due for review.' if has_any else 'No cards to practice.')
        return redirect(url_for('practice.practice_home'))

    # Preserve which cards qualify for the session, but vary their presentation order.
    random.shuffle(practice_cards)

    # Create a new practice session and bulk-insert its SessionCardState rows.
    session_token = str(uuid.uuid4())
    session = PracticeSession(
        user_id=current_user.id,
        start_time=now,
        last_activity=now,
        session_token=session_token,
        tag_filter=tags_param if tags_param else None,
        total_cards=len(practice_cards),
    )
    db.session.add(session)
    db.session.flush()

    db.session.execute(
        insert(SessionCardState),
        [
            {
                'session_id': session.id,
                'card_id': card.id,
                'status': 'pending',
                'position': i,
            }
            for i, card in enumerate(practice_cards)
        ],
    )
    db.session.commit()

    session_args = {'token': session_token}
    if practice_direction != 'forward':
        session_args['direction'] = practice_direction
    # Multiple choice draws its wrong options from one tag, so it only applies
    # when exactly one tag was picked.
    if _wants_choice(request.values) and single_tag(tags_param):
        session_args['choice'] = '1'
    # Text mode: type the answer and let the judge model grade it. Only offered
    # when a judge is configured; otherwise the session is plain self-grading.
    if _wants_text(request.values):
        session_args['text'] = '1'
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
    practice_text = _wants_text(request.args)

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
        practice_text=practice_text,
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

    if mode not in (None, 'choice', 'text'):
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

    # Text mode: record the grade that counted, linked to the judge's verdict,
    # so the log shows whether we agreed with the judge.
    judgement_id = (request.form.get('judgement_id') or '').strip()
    if mode == 'text' and judgement_id:
        judge_log.append_event('grade', {
            'judgement_id': judgement_id[:64],
            'card_id': card.id,
            'session_id': session.id,
            'final_rating': rating.name,
        })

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


@practice_bp.route('/api/session/judge', methods=['POST'])
@login_required
def judge_answer():
    """Text mode: grade a typed answer with the judge model and log the verdict.

    Returns the verdict, the judge's confidence and the rating it gives the
    card. The browser submits that rating via ``/api/session/rate`` (or Good,
    if the learner overrides a wrong verdict).
    """
    judge = get_judge()
    if judge is None:
        return jsonify({'error': 'Text mode is not configured'}), 404

    token = request.args.get('token')
    session = (PracticeSession.query
               .filter_by(session_token=token, user_id=current_user.id)
               .first()) if token else None
    if not session:
        return jsonify({'error': 'Session not found or not authorized'}), 404

    card_state = db.session.get(SessionCardState, request.form.get('card_state_id', type=int) or 0)
    if not card_state or card_state.session_id != session.id:
        return jsonify({'error': 'Card state not found or not part of this session'}), 404
    card = db.session.get(Card, card_state.card_id)

    answer = (request.form.get('answer') or '').strip()
    if not answer:
        return jsonify({'error': 'Type an answer first'}), 400
    answer = answer[:MAX_TYPED_ANSWER]

    # Reverse cards ask the back and expect the front.
    reverse = request.form.get('reverse') == '1'
    question, reference = (card.back, card.front) if reverse else (card.front, card.back)

    record = {
        'judgement_id': uuid.uuid4().hex,
        'card_id': card.id,
        'deck': session.tag_filter,
        'session_id': session.id,
        'reverse': reverse,
        'front': question,
        'reference_answer': reference,
        'typed_answer': answer,
        'model': judge.model_name,
    }
    if request.form.get('input_source') == 'voice':
        record['input_source'] = 'voice'
        stt_model = (request.form.get('stt_model') or '').strip()
        if stt_model:
            record['stt_model'] = stt_model[:120]
    started = time.perf_counter()
    try:
        result = judge.judge(question=question, reference=reference, answer=answer)
    except JudgeError as exc:
        record.update(verdict=None, confidence=None, error=str(exc)[:500],
                      latency_ms=round((time.perf_counter() - started) * 1000, 1))
        judge_log.append_event('judgement', record)
        return jsonify({'error': 'The judge could not be reached; grade this one yourself.',
                        'judgement_id': record['judgement_id']}), 502

    record.update(
        model=result.model or judge.model_name,
        verdict=result.verdict,
        confidence=result.confidence,
        latency_ms=round((time.perf_counter() - started) * 1000, 1),
        suggested_rating=suggested_rating(result.verdict),
        details=result.raw,
    )
    judge_log.append_event('judgement', record)
    return jsonify({
        'judgement_id': record['judgement_id'],
        'verdict': result.verdict,
        'confidence': result.confidence,
        'model': record['model'],
        'suggested_rating': record['suggested_rating'],
    })


@practice_bp.route('/api/session/transcribe', methods=['POST'])
@login_required
@limiter.limit('60 per minute')
def transcribe_answer():
    """Text mode: transcribe a short recorded voice answer for the active card."""
    transcriber = get_transcriber()
    if transcriber is None:
        return jsonify({'error': 'Voice input is not configured'}), 404

    token = request.args.get('token')
    session = (PracticeSession.query
               .filter_by(session_token=token, user_id=current_user.id)
               .first()) if token else None
    if not session:
        return jsonify({'error': 'Session not found or not authorized'}), 404

    card_state = db.session.get(SessionCardState, request.form.get('card_state_id', type=int) or 0)
    if not card_state or card_state.session_id != session.id:
        return jsonify({'error': 'Card state not found or not part of this session'}), 404
    card = db.session.get(Card, card_state.card_id)

    upload = request.files.get('audio')
    if upload is None:
        return jsonify({'error': 'No audio uploaded'}), 400

    max_bytes = int(current_app.config.get('STT_MAX_BYTES') or DEFAULT_MAX_AUDIO_BYTES)
    audio_bytes = upload.stream.read(max_bytes + 1)
    if len(audio_bytes) > max_bytes:
        return jsonify({'error': 'Recording is too large'}), 413
    if not audio_bytes:
        return jsonify({'error': 'No audio recorded'}), 400

    reverse = request.form.get('reverse') == '1'
    tags = [t.name for t in card.tags]
    started = time.perf_counter()
    try:
        result = transcriber.transcribe(audio_bytes, tags=tags, reverse=reverse)
    except STTError as exc:
        return jsonify({'error': str(exc)}), 422

    return jsonify({
        'text': result.text,
        'model': result.model,
        'language': result.language,
        'latency_ms': round((time.perf_counter() - started) * 1000, 1),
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
                   .options(joinedload(SessionCardState.card).selectinload(Card.tags))
                   .filter_by(session_id=session.id)
                   .filter(SessionCardState.status.in_(['pending', 'again']))
                   .order_by(SessionCardState.position)
                   .all())

    # Multiple choice: options for both directions, drawn from the session's one tag.
    choice_tag = single_tag(session.tag_filter) if _wants_choice(request.args) else None
    choice_pool = []
    if choice_tag:
        choice_pool = db.session.execute(
            select(Card.id, Card.front, Card.back)
            .where(Card.user_id == current_user.id, Card.tags.any(Tag.name == choice_tag))
        ).all()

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

    stt_cfg = client_stt_config() if judge_available() else None
    if _wants_text(request.args) and stt_cfg and stt_cfg.get('mode') == 'server':
        warm_stt_in_background(
            current_app.config,
            [c['tags'] for c in cards_data],
            include_reverse=(request.args.get('direction') == 'mixed'),
        )

    return jsonify({
        'session': {
            'token': session.session_token,
            'totalCards': session.total_cards,
            'cardsCompleted': session.cards_completed,
            'deckName': session_label
        },
        'cards': cards_data,
        'stt': stt_cfg,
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
