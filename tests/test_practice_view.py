"""Tests for the /practice landing page and customizable session-start params."""
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import pytest
from bs4 import BeautifulSoup

from src.models import Card, PracticeSession, SessionCardState, Tag
from src.routes.practice import DEFAULT_CARD_COUNT, MAX_CARD_COUNT, MIN_CARD_COUNT


def _make_card(db_session, user, *, front='c', back='b', next_due=None, flagged=False, tags=None):
    card = Card(front=front, back=back, user_id=user.id, next_due=next_due, flagged=flagged)
    if tags:
        card.tags = list(tags)
    db_session.add(card)
    db_session.commit()
    return card


def _make_cards(db_session, user, count, *, front_prefix='c', back='b', next_due=None, flagged=False, tags=None):
    cards = [
        Card(front=f'{front_prefix}{i}', back=back, user_id=user.id, next_due=next_due, flagged=flagged)
        for i in range(count)
    ]
    if tags:
        for card in cards:
            card.tags = list(tags)
    db_session.add_all(cards)
    db_session.commit()
    return cards


def _soup(response):
    return BeautifulSoup(response.data, 'html.parser')


def _page_text(response):
    return _soup(response).get_text(' ', strip=True)


def _extract_token(redirect_location):
    return parse_qs(urlparse(redirect_location).query)['token'][0]


def _started_session(response):
    assert response.status_code == 302
    assert urlparse(response.location).path == '/practice/session'
    session = PracticeSession.query.filter_by(session_token=_extract_token(response.location)).first()
    assert session is not None
    return session


# ---------- Landing page ----------

def test_practice_home_renders_with_stats(app_context, logged_in_client, test_user, db_session):
    past = datetime.now(UTC) - timedelta(days=1)
    future = datetime.now(UTC) + timedelta(days=2)
    _make_card(db_session, test_user, next_due=past)
    _make_card(db_session, test_user, next_due=past, flagged=True)
    _make_card(db_session, test_user, next_due=None)
    _make_card(db_session, test_user, next_due=future, flagged=True)

    response = logged_in_client.get('/practice')

    assert response.status_code == 200
    text = _page_text(response)
    assert 'Cards in this run' in text
    assert 'Start flashcards' in text
    assert 'Start mixed practice' not in text
    assert 'Match a tag' not in text
    assert 'Start custom session' not in text
    assert 'Practice ahead' not in text
    assert 'Cards in session' not in text
    assert '2 due now' in text
    assert '1 new' in text
    assert '4 total' in text
    assert _soup(response).find(attrs={'x-text': 'runCount'}).get_text(strip=True) == '3'


def test_practice_home_lists_user_tags(app_context, logged_in_client, test_user, db_session):
    db_session.add_all([
        Tag(name='spanish', user_id=test_user.id),
        Tag(name='biology', user_id=test_user.id),
    ])
    db_session.commit()

    response = logged_in_client.get('/practice')

    assert response.status_code == 200
    tag_picker = _soup(response).find(attrs={'x-data': lambda value: value and 'allTags' in value})
    assert tag_picker is not None
    assert "'spanish'" in tag_picker['x-data']
    assert "'biology'" in tag_picker['x-data']


def test_practice_home_requires_login(client):
    response = client.get('/practice')

    assert response.status_code == 302
    assert '/login' in response.location


def test_practice_home_renders_with_zero_cards(app_context, logged_in_client, test_user):
    response = logged_in_client.get('/practice')

    assert response.status_code == 200
    assert 'Cards in this run' in _page_text(response)


def test_practice_home_disables_quick_start_without_due_or_new_cards(app_context, logged_in_client, test_user, db_session):
    future = datetime.now(UTC) + timedelta(days=2)
    _make_card(db_session, test_user, next_due=future)

    response = logged_in_client.get('/practice')

    button = next(
        (button for button in _soup(response).find_all('button') if 'Start flashcards' in button.get_text(' ', strip=True)),
        None,
    )
    assert button is not None
    assert button.has_attr('disabled')
    assert 'cursor-not-allowed' in button['class']


def test_practice_home_has_single_start_button(app_context, logged_in_client, test_user, db_session):
    past = datetime.now(UTC) - timedelta(days=1)
    _make_card(db_session, test_user, next_due=past)

    response = logged_in_client.get('/practice')

    buttons = [button.get_text(' ', strip=True) for button in _soup(response).find_all('button', attrs={'type': 'submit'})]
    assert buttons.count('Start flashcards') == 1
    assert buttons.count('Start flashcards') == 1
    assert not any('mixed' in label.lower() for label in buttons)


def test_practice_home_only_exposes_tag_filter(app_context, logged_in_client, test_user, db_session):
    db_session.add(Tag(name='biology', user_id=test_user.id))
    db_session.commit()

    response = logged_in_client.get('/practice')
    soup = _soup(response)
    text = _page_text(response)

    assert 'Tags optional' in text
    assert 'Flagged cards only' not in text
    assert 'Filter by performance' not in text
    assert 'Filter by difficulty' not in text
    assert 'Filter by last seen' not in text
    assert soup.find('button', attrs={'@click': lambda value: value and 'toggleHelp' in value}) is None
    assert soup.find(attrs={'data-uidotsh-pick': True}) is None


# ---------- Post-login redirect ----------

def test_post_login_redirects_to_practice(client, test_user):
    response = client.post(
        '/login',
        data={'username': 'testuser', 'password': 'password'},
    )

    assert response.status_code == 302
    assert response.location.rstrip('/').endswith('/practice')


# ---------- Quick start (no params) ----------

def test_quick_start_includes_due_then_new(app_context, logged_in_client, test_user, db_session):
    past = datetime.now(UTC) - timedelta(days=1)
    _make_cards(db_session, test_user, 3, next_due=past, front_prefix='d')
    _make_cards(db_session, test_user, 2, next_due=None, front_prefix='n')

    response = logged_in_client.get('/practice/start')

    session = _started_session(response)
    assert session.total_cards == 5


def test_new_session_shuffles_the_selected_cards(app_context, logged_in_client, test_user, db_session, monkeypatch):
    past = datetime.now(UTC) - timedelta(days=1)
    _make_cards(db_session, test_user, 5, next_due=past)
    shuffled_ids = []

    def reverse_cards(cards):
        shuffled_ids.extend(card.id for card in cards)
        cards.reverse()

    monkeypatch.setattr('src.routes.practice.random.shuffle', reverse_cards)

    response = logged_in_client.get('/practice/start')

    session = _started_session(response)
    session_card_ids = [
        state.card_id
        for state in SessionCardState.query.filter_by(session_id=session.id)
        .order_by(SessionCardState.position)
        .all()
    ]
    assert session_card_ids == list(reversed(shuffled_ids))


def test_quick_start_does_not_include_future_due_cards(app_context, logged_in_client, test_user, db_session):
    future = datetime.now(UTC) + timedelta(days=1)
    _make_cards(db_session, test_user, 3, next_due=future, front_prefix='f')

    response = logged_in_client.get('/practice/start')

    assert response.status_code == 302
    assert '/practice/session' not in response.location
    assert response.location.rstrip('/').endswith('/practice')
    assert PracticeSession.query.count() == 0


def test_plain_quick_start_resumes_active_session(app_context, logged_in_client, test_user, db_session):
    past = datetime.now(UTC) - timedelta(days=1)
    _make_card(db_session, test_user, next_due=past)

    r1 = logged_in_client.get('/practice/start')
    r2 = logged_in_client.get('/practice/start')

    assert _extract_token(r1.location) == _extract_token(r2.location)


def test_custom_session_marker_does_not_resume_quick_start(app_context, logged_in_client, test_user, db_session):
    past = datetime.now(UTC) - timedelta(days=1)
    _make_cards(db_session, test_user, 3, next_due=past, front_prefix='d')

    r1 = logged_in_client.get('/practice/start')
    r2 = logged_in_client.get('/practice/start?custom_session=1')

    assert _extract_token(r1.location) != _extract_token(r2.location)


# ---------- card_count param ----------

@pytest.mark.parametrize(
    ('requested_count', 'seed_count', 'expected_count'),
    [
        pytest.param('5', 10, 5, id='requested_count_is_used'),
        pytest.param('99999', 120, MAX_CARD_COUNT, id='oversized_count_clamps_to_max'),
        pytest.param('0', 5, MIN_CARD_COUNT, id='below_minimum_count_clamps_to_min'),
    ],
)
def test_card_count_param_controls_session_size(
    app_context,
    logged_in_client,
    test_user,
    db_session,
    requested_count,
    seed_count,
    expected_count,
):
    past = datetime.now(UTC) - timedelta(days=1)
    _make_cards(db_session, test_user, seed_count, next_due=past, front_prefix='d')

    response = logged_in_client.get(f'/practice/start?card_count={requested_count}')

    session = _started_session(response)
    assert session.total_cards == expected_count


def test_non_numeric_card_count_is_rejected(app_context, logged_in_client, test_user, db_session):
    past = datetime.now(UTC) - timedelta(days=1)
    _make_card(db_session, test_user, next_due=past)

    response = logged_in_client.get('/practice/start?card_count=not-a-number')

    assert response.status_code == 400


# ---------- include_new / flagged_only / tags ----------

def test_include_new_zero_excludes_new_cards(app_context, logged_in_client, test_user, db_session):
    past = datetime.now(UTC) - timedelta(days=1)
    _make_card(db_session, test_user, next_due=past, front='d1')
    _make_cards(db_session, test_user, 2, next_due=None, front_prefix='n')

    response = logged_in_client.get('/practice/start?include_new=0')

    session = _started_session(response)
    assert session.total_cards == 1


def test_flagged_only_filters_to_flagged_cards(app_context, logged_in_client, test_user, db_session):
    past = datetime.now(UTC) - timedelta(days=1)
    _make_card(db_session, test_user, next_due=past, flagged=True, front='df1')
    _make_card(db_session, test_user, next_due=past, flagged=True, front='df2')
    _make_card(db_session, test_user, next_due=past, flagged=False, front='d3')

    response = logged_in_client.get('/practice/start?flagged_only=1')

    session = _started_session(response)
    assert session.total_cards == 2


def test_tag_filter_limits_to_matching_cards(app_context, logged_in_client, test_user, db_session):
    tag = Tag(name='math', user_id=test_user.id)
    db_session.add(tag)
    db_session.commit()
    past = datetime.now(UTC) - timedelta(days=1)
    _make_card(db_session, test_user, next_due=past, front='tagged', tags=[tag])
    _make_card(db_session, test_user, next_due=past, front='untagged')

    response = logged_in_client.get('/practice/start?tags=math')

    session = _started_session(response)
    assert session.total_cards == 1
    assert session.tag_filter == 'math'


def test_start_can_include_reverse_cards(app_context, logged_in_client, test_user, db_session):
    _make_card(db_session, test_user)

    response = logged_in_client.get('/practice/start?direction=mixed')

    assert parse_qs(urlparse(response.location).query)['direction'] == ['mixed']


# ---------- Active-session resume behaviour ----------

def test_customized_start_does_not_reuse_active_quick_start(app_context, logged_in_client, test_user, db_session):
    past = datetime.now(UTC) - timedelta(days=1)
    _make_cards(db_session, test_user, 10, next_due=past, front_prefix='d')

    r1 = logged_in_client.get('/practice/start')
    r2 = logged_in_client.get('/practice/start?card_count=5')

    t1, t2 = _extract_token(r1.location), _extract_token(r2.location)
    assert t1 != t2
    assert _started_session(r2).total_cards == 5


def test_customized_start_does_not_include_future_due_cards_without_practice_ahead(app_context, logged_in_client, test_user, db_session):
    future = datetime.now(UTC) + timedelta(days=1)
    _make_cards(db_session, test_user, 3, next_due=future, front_prefix='f')

    response = logged_in_client.get('/practice/start?card_count=5')

    assert response.status_code == 302
    assert '/practice/session' not in response.location
    assert response.location.rstrip('/').endswith('/practice')
    assert PracticeSession.query.count() == 0


def test_practice_ahead_can_include_future_due_cards(app_context, logged_in_client, test_user, db_session):
    future = datetime.now(UTC) + timedelta(days=1)
    _make_cards(db_session, test_user, 3, next_due=future, front_prefix='f')

    response = logged_in_client.get('/practice/start?custom_session=1')

    session = _started_session(response)
    assert session.total_cards == 3


# ---------- Empty-cards redirect ----------

def test_start_with_no_cards_redirects_to_practice_home(app_context, logged_in_client, test_user):
    response = logged_in_client.get('/practice/start')

    assert response.status_code == 302
    assert '/practice/session' not in response.location
    assert response.location.rstrip('/').endswith('/practice')


# ---------- Navbar ----------

def test_navbar_has_practice_link(app_context, logged_in_client, test_user):
    response = logged_in_client.get('/practice')

    assert response.status_code == 200
    links = {
        element.get_text(' ', strip=True): element.get('href')
        for element in _soup(response).find_all('a')
    }
    assert links['Practice'].rstrip('/') == '/practice'
    assert links['Cards View'].rstrip('/') == '/cards'
    assert links['Table View'].rstrip('/') == '/cards/?view=table'


def test_practice_home_clamps_initial_run_count_and_renders_default_controls(
    app_context, logged_in_client, test_user, db_session
):
    past = datetime.now(UTC) - timedelta(days=1)
    _make_cards(db_session, test_user, DEFAULT_CARD_COUNT + 5, next_due=past, front_prefix='d')

    response = logged_in_client.get('/practice')

    assert response.status_code == 200
    soup = _soup(response)
    text = _page_text(response)
    assert soup.find(attrs={'x-text': 'runCount'}).get_text(strip=True) == str(DEFAULT_CARD_COUNT)
    assert f'{DEFAULT_CARD_COUNT + 5} due now' in text
    assert f'{DEFAULT_CARD_COUNT + 5} total' in text

    count_input = soup.find('input', id='card_count_input')
    assert count_input is not None
    assert count_input.get('value') == str(DEFAULT_CARD_COUNT)

    mc_label = soup.find('label', attrs={'data-testid': 'multiple-choice-option'})
    assert mc_label is not None
    assert 'cursor-not-allowed' in mc_label.get('class', [])
    assert 'opacity-60' in mc_label.get('class', [])
    mc_checkbox = mc_label.find('input', attrs={'type': 'checkbox'})
    assert mc_checkbox is not None
    assert mc_checkbox.has_attr('disabled')
    assert mc_checkbox.get('aria-disabled') == 'true'


def test_practice_match_route_is_gone(app_context, logged_in_client, test_user, db_session):
    db_session.add(Tag(name='biology', user_id=test_user.id))
    db_session.commit()

    assert logged_in_client.get('/practice/match?tag=biology').status_code == 404
