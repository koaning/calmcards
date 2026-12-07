"""Tests for the API-key review endpoints used by device clients."""
from datetime import UTC, datetime, timedelta

import pytest

from src.api_keys import create_api_key
from src.content.plain_text import markdown_to_plain_text, needs_browser
from src.models import Card, Review, Tag, User


@pytest.fixture
def api_key(test_user, db_session):
    _, key = create_api_key(test_user, 'Test')
    db_session.commit()
    return key


@pytest.fixture
def headers(api_key):
    return {'Authorization': f'Bearer {api_key}'}


def _card(db_session, user, front, next_due=None, tags=()):
    card = Card(front=front, back=f'{front} back', user_id=user.id, next_due=next_due)
    for name in tags:
        tag = Tag.query.filter_by(user_id=user.id, name=name).first() or Tag(name=name, user_id=user.id)
        card.tags.append(tag)
    db_session.add(card)
    db_session.commit()
    return card


def test_review_endpoints_require_api_key(client, test_card):
    assert client.get('/api/v1/review/due.json').status_code == 401
    response = client.post(f'/api/v1/review/{test_card.card_uuid}.json', json={'rating': 'Good'})
    assert response.status_code == 401


def test_due_lists_overdue_oldest_first_then_new(client, headers, db_session, test_user):
    now = datetime.now(UTC)
    later = _card(db_session, test_user, 'due recently', next_due=now - timedelta(hours=1))
    oldest = _card(db_session, test_user, 'due long ago', next_due=now - timedelta(days=3))
    _card(db_session, test_user, 'not due yet', next_due=now + timedelta(days=2))
    new = _card(db_session, test_user, 'brand new')

    response = client.get('/api/v1/review/due.json', headers=headers)

    assert response.status_code == 200
    data = response.get_json()
    assert [c['card_uuid'] for c in data['cards']] == [oldest.card_uuid, later.card_uuid, new.card_uuid]
    assert data['due_total'] == 2
    assert data['new_total'] == 1


def test_due_respects_limit_tags_and_include_new(client, headers, db_session, test_user):
    now = datetime.now(UTC)
    _card(db_session, test_user, 'python due', next_due=now - timedelta(days=1), tags=['python'])
    _card(db_session, test_user, 'rust due', next_due=now - timedelta(days=1), tags=['rust'])
    _card(db_session, test_user, 'python new', tags=['python'])

    data = client.get('/api/v1/review/due.json?tags=python', headers=headers).get_json()
    assert [c['front'] for c in data['cards']] == ['python due', 'python new']

    data = client.get('/api/v1/review/due.json?tags=python&include_new=0', headers=headers).get_json()
    assert [c['front'] for c in data['cards']] == ['python due']

    data = client.get('/api/v1/review/due.json?limit=1', headers=headers).get_json()
    assert len(data['cards']) == 1


def test_due_includes_plain_text(client, headers, db_session, test_user):
    card = Card(front='**What** is `x`?', back='See [docs](https://example.com)', user_id=test_user.id)
    db_session.add(card)
    db_session.commit()

    data = client.get('/api/v1/review/due.json', headers=headers).get_json()
    entry = data['cards'][0]
    assert entry['front_text'] == '**What** is x?'
    assert entry['back_text'] == 'See docs'


def test_due_marks_cards_that_need_a_browser(client, headers, db_session, test_user):
    chord = Card(front='Which chord?', back='<fret-board chord="C"></fret-board>', user_id=test_user.id)
    plain = Card(front='Plain', back='**bold** answer', user_id=test_user.id)
    db_session.add_all([chord, plain])
    db_session.commit()

    cards = client.get('/api/v1/review/due.json', headers=headers).get_json()['cards']
    by_uuid = {c['card_uuid']: c for c in cards}
    assert by_uuid[chord.card_uuid]['needs_browser'] is True
    assert by_uuid[chord.card_uuid]['back_text'] == '[chord diagram: C]'
    assert by_uuid[plain.card_uuid]['needs_browser'] is False


def test_due_can_skip_cards_that_need_a_browser(client, headers, db_session, test_user):
    past = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=1)
    chord = Card(front='<fret-board chord="C"></fret-board>', back='C', user_id=test_user.id, next_due=past)
    plain = Card(front='Plain', back='answer', user_id=test_user.id)
    db_session.add_all([chord, plain])
    db_session.commit()

    data = client.get('/api/v1/review/due.json?skip_browser=1&limit=1', headers=headers).get_json()
    assert [c['card_uuid'] for c in data['cards']] == [plain.card_uuid]
    assert (data['due_total'], data['new_total'], data['skipped_total']) == (0, 1, 1)

    data = client.get('/api/v1/review/due.json', headers=headers).get_json()
    assert len(data['cards']) == 2 and data['skipped_total'] == 0


def test_due_includes_flag(client, headers, db_session, test_user):
    card = _card(db_session, test_user, 'Flag me')
    card.flagged = True
    db_session.commit()

    entry = client.get('/api/v1/review/due.json', headers=headers).get_json()['cards'][0]
    assert entry['flagged'] is True


def test_due_ignores_other_users_cards(client, headers, db_session):
    other = User(username='other')
    db_session.add(other)
    db_session.commit()
    _card(db_session, other, 'not mine')

    data = client.get('/api/v1/review/due.json', headers=headers).get_json()
    assert data['cards'] == []


def test_review_updates_fsrs_state_and_logs_review(client, headers, db_session, test_card):
    response = client.post(
        f'/api/v1/review/{test_card.card_uuid}.json', headers=headers, json={'rating': 'Good'},
    )

    assert response.status_code == 200
    body = response.get_json()['card']
    assert body['last_rating'] == 'Good'
    assert body['next_due_at'] is not None

    db_session.refresh(test_card)
    assert test_card.times_reviewed == 1
    assert test_card.phase is not None
    assert test_card.stability is not None
    review = Review.query.filter_by(card_id=test_card.id).one()
    assert review.rating == 'Good'
    assert review.session_id is None


def test_review_rejects_bad_input(client, headers, test_card):
    url = f'/api/v1/review/{test_card.card_uuid}.json'
    assert client.post(url, headers=headers, json={'rating': 'Perfect'}).status_code == 400
    assert client.post(url, headers=headers, data='nope').status_code == 400
    assert client.post(url, headers=headers, json={'rating': 'Good', 'reviewed_at': 'yesterday'}).status_code == 400
    assert client.post('/api/v1/review/missing.json', headers=headers, json={'rating': 'Good'}).status_code == 404


def test_review_replays_offline_timestamp(client, headers, db_session, test_card):
    reviewed_at = datetime.now(UTC) - timedelta(hours=2)

    response = client.post(
        f'/api/v1/review/{test_card.card_uuid}.json',
        headers=headers,
        json={'rating': 'Easy', 'reviewed_at': reviewed_at.isoformat().replace('+00:00', 'Z')},
    )

    assert response.status_code == 200
    review = Review.query.filter_by(card_id=test_card.id).one()
    assert abs(review.reviewed_at.replace(tzinfo=UTC) - reviewed_at) < timedelta(seconds=1)


def test_review_clamps_future_timestamp(client, headers, db_session, test_card):
    future = datetime.now(UTC) + timedelta(days=30)

    response = client.post(
        f'/api/v1/review/{test_card.card_uuid}.json',
        headers=headers,
        json={'rating': 'Good', 'reviewed_at': future.isoformat()},
    )

    assert response.status_code == 200
    review = Review.query.filter_by(card_id=test_card.id).one()
    assert review.reviewed_at.replace(tzinfo=UTC) <= datetime.now(UTC)


def test_review_rejects_stale_timestamp(client, headers, db_session, test_card):
    url = f'/api/v1/review/{test_card.card_uuid}.json'
    assert client.post(url, headers=headers, json={'rating': 'Good'}).status_code == 200

    stale = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    response = client.post(url, headers=headers, json={'rating': 'Again', 'reviewed_at': stale})

    assert response.status_code == 409
    assert Review.query.filter_by(card_id=test_card.id).count() == 1


def test_review_replay_is_idempotent(client, headers, db_session, test_card):
    reviewed_at = (datetime.now(UTC) - timedelta(minutes=5)).isoformat()
    url = f'/api/v1/review/{test_card.card_uuid}.json'
    payload = {'rating': 'Good', 'reviewed_at': reviewed_at}

    assert client.post(url, headers=headers, json=payload).status_code == 200
    assert client.post(url, headers=headers, json=payload).status_code == 200

    assert Review.query.filter_by(card_id=test_card.id).count() == 1
    db_session.refresh(test_card)
    assert test_card.times_reviewed == 1


@pytest.mark.parametrize('markdown, expected', [
    ('# Title\n\nBody', 'Title\n\nBody'),
    ('- one\n- two', '• one\n• two'),
    ('![cat](cat.png) and ![](x.png)', '[image: cat] and [image]'),
    ('```python\nprint(1)\n```', 'print(1)'),
    ('snake_case_name stays', 'snake_case_name stays'),
    ('*em* and _em_ and ~~gone~~', 'em and em and gone'),
    ('<b>bold</b> &amp; more', '**bold** & more'),
    ('**strong** and __also__', '**strong** and **also**'),
    ('<strong>x</strong> <i>y</i>', '**x** y'),
    ('***both***', '**both**'),
    ('** spaced **', '**spaced**'),
    ('****', ''),
    ('a \x02 b', 'a  b'),
    ('> quoted', 'quoted'),
    ('<fret-board chord="Am"><string-note string="1" open></string-note></fret-board>', '[chord diagram: Am]'),
    ('<fret-board strings="6"></fret-board>', '[chord diagram]'),
])
def test_markdown_to_plain_text(markdown, expected):
    assert markdown_to_plain_text(markdown) == expected


@pytest.mark.parametrize('markdown, expected', [
    ('', False),
    (None, False),
    ('**bold**, *em*, `code` and a [link](https://x.y)', False),
    ('Prices: $5 and $10', False),
    ('![cat](cat.png) <b>bold</b> <kbd>Ctrl</kbd><br>', False),
    ('```py\nx = 1\n```', False),
    ('<terminal title="Shell">ls</terminal>', False),
    ('```html\n<fret-board chord="C"></fret-board>\n```', False),
    ('Use `<div>` for blocks', False),
    ('<fret-board chord="C"></fret-board>', True),
    ('$x^2$', True),
    ('$$\\int f$$', True),
    ('<div class="p-4">callout</div>', True),
    ('<table><tr><td>a</td></tr></table>', True),
])
def test_needs_browser(markdown, expected):
    assert needs_browser(markdown) is expected
