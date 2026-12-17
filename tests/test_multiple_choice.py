"""Multiple choice in practice sessions: options, the one-tag rule, and scheduling."""
from urllib.parse import parse_qs, urlparse

import pytest

from src.models import Card, PracticeSession, Review, ReviewMode, SessionCardState, Tag
from src.scheduling.choices import DISTRACTORS, build_options, is_short_answer, single_tag

COUNTRIES = ['Romania', 'Chad', 'Indonesia', 'Monaco', 'Poland', 'Ireland']


def _flag_deck(db_session, user, *, tag_name='flags', names=COUNTRIES):
    tag = Tag(name=tag_name, user_id=user.id)
    db_session.add(tag)
    db_session.flush()
    cards = []
    for name in names:
        card = Card(front=f'flag of {name}', back=name, user_id=user.id)
        card.tags = [tag]
        cards.append(card)
    db_session.add_all(cards)
    db_session.commit()
    return tag, cards


def _query(location):
    return parse_qs(urlparse(location).query)


def _session(token):
    return PracticeSession.query.filter_by(session_token=token).one()


# ---------- Option building ----------

def test_build_options_has_one_correct_answer_and_distractors(app_context, test_user, db_session):
    _, cards = _flag_deck(db_session, test_user)

    options = build_options(cards[0], cards, 'back')

    assert len(options) == DISTRACTORS + 1
    assert [o['content'] for o in options if o['correct']] == ['Romania']
    wrong = [o['content'] for o in options if not o['correct']]
    assert len(set(wrong)) == DISTRACTORS
    assert set(wrong) <= set(COUNTRIES[1:])


def test_build_options_reverse_uses_fronts(app_context, test_user, db_session):
    _, cards = _flag_deck(db_session, test_user)

    options = build_options(cards[0], cards, 'front')

    assert [o['content'] for o in options if o['correct']] == ['flag of Romania']
    assert all(o['content'].startswith('flag of ') for o in options)


def test_build_options_needs_enough_distinct_answers(app_context, test_user, db_session):
    # Three other cards, but two share an answer: only two distinct distractors.
    _, cards = _flag_deck(db_session, test_user, names=['Romania', 'Chad', 'chad ', 'Monaco'])

    assert build_options(cards[0], cards, 'back') is None


def test_build_options_skips_long_answers(app_context, test_user, db_session):
    _, cards = _flag_deck(db_session, test_user)
    cards[0].back = 'Romania\nCapital: Bucharest'

    assert build_options(cards[0], cards, 'back') is None


@pytest.mark.parametrize('text, expected', [
    ('Romania', True),
    ('![](/media/' + 'a' * 64 + ')', True),
    ('![Flag of the Republic of Côte d\'Ivoire](/media/' + 'a' * 64 + ')', True),
    ('![a](/x.png) and some text ' + 'x' * 60, False),
    ('', False),
    ('two\nlines', False),
    ('x' * 81, False),
])
def test_is_short_answer(text, expected):
    assert is_short_answer(text) is expected


@pytest.mark.parametrize('tag_filter, expected', [
    ('flags', 'flags'),
    (' Flags ', 'flags'),
    ('flags,flags', 'flags'),
    ('flags,spanish', None),
    ('', None),
    (None, None),
])
def test_single_tag(tag_filter, expected):
    assert single_tag(tag_filter) == expected


# ---------- Starting a session: the one-tag rule ----------

def test_start_keeps_choice_with_exactly_one_tag(app_context, logged_in_client, test_user, db_session):
    _flag_deck(db_session, test_user)

    response = logged_in_client.get('/practice/start?tags=flags&choice=1')

    assert _query(response.location)['choice'] == ['1']


@pytest.mark.parametrize('tags', ['', 'flags,spanish'])
def test_start_drops_choice_without_exactly_one_tag(app_context, logged_in_client, test_user, db_session, tags):
    _flag_deck(db_session, test_user)
    _flag_deck(db_session, test_user, tag_name='spanish', names=['perro', 'gato', 'casa', 'mesa'])

    response = logged_in_client.get(f'/practice/start?tags={tags}&choice=1')

    assert response.status_code == 302
    assert 'choice' not in _query(response.location)


def test_practice_page_disables_choice_checkbox_without_one_tag(app_context, logged_in_client, test_user, db_session):
    _flag_deck(db_session, test_user)

    html = logged_in_client.get('/practice').get_data(as_text=True)

    assert 'Include multiple choice' in html
    assert ':disabled="!choiceAvailable"' in html
    assert 'this.selectedTags.length === 1' in html


# ---------- Session cards ----------

def _start(client, tags, choice=True):
    url = f'/practice/start?tags={tags}' + ('&choice=1' if choice else '')
    response = client.get(url)
    return _query(response.location)['token'][0]


def test_session_cards_include_options_from_the_tag_only(app_context, logged_in_client, test_user, db_session):
    _flag_deck(db_session, test_user)
    _, spanish = _flag_deck(db_session, test_user, tag_name='spanish', names=['perro', 'gato', 'casa', 'mesa'])
    token = _start(logged_in_client, 'flags')

    data = logged_in_client.get(f'/api/session/cards?token={token}&choice=1').get_json()

    assert len(data['cards']) == len(COUNTRIES)
    for card in data['cards']:
        forward = card['choices']['forward']
        assert len(forward) == DISTRACTORS + 1
        assert [o['content'] for o in forward if o['correct']] == [card['back']]
        assert {o['content'] for o in forward} <= set(COUNTRIES)
        assert card['choices']['reverse'] is not None


def test_session_cards_have_no_options_without_choice(app_context, logged_in_client, test_user, db_session):
    _flag_deck(db_session, test_user)
    token = _start(logged_in_client, 'flags', choice=False)

    data = logged_in_client.get(f'/api/session/cards?token={token}').get_json()

    assert all(card['choices'] is None for card in data['cards'])


def test_session_cards_ignore_choice_for_multi_tag_session(app_context, logged_in_client, test_user, db_session):
    _flag_deck(db_session, test_user)
    _flag_deck(db_session, test_user, tag_name='spanish', names=['perro', 'gato', 'casa', 'mesa'])
    token = _start(logged_in_client, 'flags,spanish')

    # Even a hand-edited URL asking for choice gets no options.
    data = logged_in_client.get(f'/api/session/cards?token={token}&choice=1').get_json()

    assert all(card['choices'] is None for card in data['cards'])


def test_session_page_passes_choice_flag(app_context, logged_in_client, test_user, db_session):
    _flag_deck(db_session, test_user)
    token = _start(logged_in_client, 'flags')

    on = logged_in_client.get(f'/practice/session?token={token}&choice=1').get_data(as_text=True)
    off = logged_in_client.get(f'/practice/session?token={token}').get_data(as_text=True)

    assert "'forward', true, false)" in on
    assert "'forward', false, false)" in off


# ---------- Rating ----------

def _first_state(token):
    return (SessionCardState.query
            .filter_by(session_id=_session(token).id)
            .order_by(SessionCardState.position)
            .first())


@pytest.mark.parametrize('rating, status', [('Hard', 'completed'), ('Again', 'again')])
def test_choice_rating_is_scheduled_and_logged(app_context, logged_in_client, test_user, db_session, rating, status):
    _flag_deck(db_session, test_user)
    token = _start(logged_in_client, 'flags')
    state = _first_state(token)

    response = logged_in_client.post(
        f'/api/session/rate?token={token}',
        data={'card_state_id': state.id, 'rating': rating, 'mode': 'choice'},
    )

    assert response.status_code == 200
    card = db_session.get(Card, state.card_id)
    assert card.last_rating == rating
    assert card.next_due is not None
    assert db_session.get(SessionCardState, state.id).status == status
    review = Review.query.filter_by(card_id=card.id).one()
    assert ReviewMode.query.filter_by(review_id=review.id).one().mode == 'choice'


@pytest.mark.parametrize('rating', ['Good', 'Easy'])
def test_choice_rating_only_allows_again_or_hard(app_context, logged_in_client, test_user, db_session, rating):
    _flag_deck(db_session, test_user)
    token = _start(logged_in_client, 'flags')
    state = _first_state(token)

    response = logged_in_client.post(
        f'/api/session/rate?token={token}',
        data={'card_state_id': state.id, 'rating': rating, 'mode': 'choice'},
    )

    assert response.status_code == 400
    assert Review.query.count() == 0


def test_unknown_mode_is_rejected(app_context, logged_in_client, test_user, db_session):
    _flag_deck(db_session, test_user)
    token = _start(logged_in_client, 'flags')
    state = _first_state(token)

    response = logged_in_client.post(
        f'/api/session/rate?token={token}',
        data={'card_state_id': state.id, 'rating': 'Good', 'mode': 'typing'},
    )

    assert response.status_code == 400


def test_flashcard_rating_logs_no_mode(app_context, logged_in_client, test_user, db_session):
    _flag_deck(db_session, test_user)
    token = _start(logged_in_client, 'flags')
    state = _first_state(token)

    logged_in_client.post(
        f'/api/session/rate?token={token}',
        data={'card_state_id': state.id, 'rating': 'Good'},
    )

    assert Review.query.count() == 1
    assert ReviewMode.query.count() == 0


def test_deleting_card_removes_review_modes(app_context, logged_in_client, test_user, db_session):
    _flag_deck(db_session, test_user)
    token = _start(logged_in_client, 'flags')
    state = _first_state(token)
    logged_in_client.post(
        f'/api/session/rate?token={token}',
        data={'card_state_id': state.id, 'rating': 'Hard', 'mode': 'choice'},
    )
    assert ReviewMode.query.count() == 1

    response = logged_in_client.post(f'/api/cards/{state.card_id}/delete')

    assert response.status_code == 200
    assert ReviewMode.query.count() == 0
