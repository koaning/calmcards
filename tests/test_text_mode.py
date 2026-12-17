"""Text mode: the judge clients, the judgement log, and the practice routes.

The real JEV service is never called: ``JevJudge`` gets a stub HTTP session,
and route tests use the offline ``FakeJudge`` or a monkeypatched judge.
"""
import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
import requests

from src import judge as judge_module
from src import judge_log
from src.judge import (
    CORRECT,
    INCORRECT,
    FakeJudge,
    JevJudge,
    Judge,
    JudgeError,
    Judgement,
    judge_from_config,
)
from src.models import Card, PracticeSession, Review, ReviewMode, SessionCardState, Tag

# ---------- Fixtures ----------


@pytest.fixture
def judge_config(app):
    """Restore the judge settings after a test changes them."""
    keys = ('JUDGE_PROVIDER', 'JUDGE_API_KEY', 'JUDGE_LOG_PATH')
    saved = {k: app.config.get(k) for k in keys}
    yield app.config
    app.config.update(saved)


@pytest.fixture
def log_file(judge_config, tmp_path):
    path = tmp_path / 'judge_log.jsonl'
    judge_config['JUDGE_LOG_PATH'] = str(path)
    return path


@pytest.fixture
def fake_judge(judge_config, log_file):
    judge_config['JUDGE_PROVIDER'] = 'fake'
    return log_file


@pytest.fixture
def logged_in(client, auth, test_user):
    auth.login()
    return client


def _start(client, **params):
    resp = client.get('/practice/start', query_string=params)
    assert resp.status_code == 302
    location = resp.headers['Location']
    return parse_qs(urlparse(location).query), location


def _session_state(token):
    session = PracticeSession.query.filter_by(session_token=token).one()
    state = SessionCardState.query.filter_by(session_id=session.id).order_by(SessionCardState.position).first()
    return session, state


def _lines(path):
    return [json.loads(line) for line in Path(path).read_text().splitlines()]


# ---------- JEV client ----------


class _Resp:
    def __init__(self, status, body):
        self.status_code = status
        self._body = body

    def json(self):
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


class _StubHTTP:
    def __init__(self, response=None, exc=None):
        self.response = response
        self.exc = exc
        self.calls = []

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if self.exc:
            raise self.exc
        return self.response


def _jev_body(choice, probs, confidence=0.9):
    return {
        'model': 'jev-1.14.0',
        'answers': {'verdict': {'type': 'choice', 'choice': choice,
                                'confidence': confidence, 'probabilities': probs}},
        'usage': {'input_tokens': 120, 'output_tokens': 12},
    }


def test_jev_request_follows_the_system_one_api():
    http = _StubHTTP(_Resp(200, _jev_body('correct', {'correct': 0.95, 'incorrect': 0.04, 'no_answer': 0.01})))
    judge = JevJudge('sk-test', base_url='https://jev.example/', model='jev-1.14.0', timeout=3, session=http)

    result = judge.judge(question='Capital of France?', reference='Paris', answer='paris')

    url, kwargs = http.calls[0]
    assert url == 'https://jev.example/v1/systemone'
    assert kwargs['headers'] == {'Authorization': 'Bearer sk-test'}
    assert kwargs['timeout'] == 3
    body = kwargs['json']
    assert body['model'] == 'jev-1.14.0'
    assert body['state'] == {'question': 'Capital of France?', 'reference_answer': 'Paris', 'learner_answer': 'paris'}
    question = body['questions']['verdict']
    assert question['type'] == 'choice'
    assert set(question['criteria']) == {'correct', 'incorrect', 'no_answer'}

    assert result.verdict == CORRECT
    assert result.confidence == pytest.approx(0.95)
    assert result.model == 'jev-1.14.0'
    assert result.raw['choice'] == 'correct'
    assert result.raw['jev_confidence'] == 0.9
    assert result.raw['usage'] == {'input_tokens': 120, 'output_tokens': 12}


@pytest.mark.parametrize('choice', ['incorrect', 'no_answer'])
def test_jev_incorrect_and_no_answer_are_incorrect(choice):
    probs = {'correct': 0.1, 'incorrect': 0.1, 'no_answer': 0.1, choice: 0.8}
    judge = JevJudge('k', session=_StubHTTP(_Resp(200, _jev_body(choice, probs))))

    result = judge.judge(question='q', reference='r', answer='a')

    assert result.verdict == INCORRECT
    assert result.confidence == pytest.approx(0.8)
    assert result.raw['choice'] == choice


@pytest.mark.parametrize('http', [
    _StubHTTP(exc=requests.Timeout('slow')),
    _StubHTTP(_Resp(401, {'error': 'bad key'})),
    _StubHTTP(_Resp(200, ValueError('not json'))),
    _StubHTTP(_Resp(200, {'answers': {}})),
    _StubHTTP(_Resp(200, _jev_body('maybe', {'maybe': 1.0}))),
])
def test_jev_failures_raise_judge_error(http):
    with pytest.raises(JudgeError):
        JevJudge('k', session=http).judge(question='q', reference='r', answer='a')


# ---------- Fake judge and configuration ----------


@pytest.mark.parametrize(('typed', 'reference', 'verdict'), [
    ('paris', 'Paris', CORRECT),
    ('  Pâris! ', 'Paris', CORRECT),
    ('Paris', 'Paris, France', CORRECT),
    ('Lyon', 'Paris', INCORRECT),
    ('Par', 'Paris', INCORRECT),
])
def test_fake_judge_matches_loosely(typed, reference, verdict):
    assert FakeJudge().judge(question='q', reference=reference, answer=typed).verdict == verdict


def test_missing_config_means_no_judge():
    assert judge_from_config({}) is None
    assert judge_from_config({'JUDGE_PROVIDER': 'jev', 'JUDGE_API_KEY': ''}) is None
    assert judge_from_config({'JUDGE_PROVIDER': 'nonsense', 'JUDGE_API_KEY': 'k'}) is None


def test_api_key_alone_selects_jev_with_defaults():
    judge = judge_from_config({'JUDGE_API_KEY': 'k'})
    assert isinstance(judge, JevJudge)
    assert judge.base_url == judge_module.DEFAULT_BASE_URL
    assert judge.model_name == judge_module.DEFAULT_MODEL

    custom = judge_from_config({'JUDGE_API_KEY': 'k', 'JUDGE_MODEL': 'jev-1.16.0',
                                'JUDGE_BASE_URL': 'https://api.us.typesafe.ai', 'JUDGE_TIMEOUT': '2.5'})
    assert (custom.model_name, custom.base_url, custom.timeout) == ('jev-1.16.0', 'https://api.us.typesafe.ai', 2.5)


def test_fake_provider_needs_no_key():
    assert isinstance(judge_from_config({'JUDGE_PROVIDER': 'fake'}), FakeJudge)


# ---------- Log ----------


def test_log_is_append_only_and_joins_grades(tmp_path):
    path = tmp_path / 'sub' / 'log.jsonl'
    judge_log.append_event('judgement', {'judgement_id': 'a', 'verdict': 'correct', 'suggested_rating': 'Good'}, path=path)
    judge_log.append_event('judgement', {'judgement_id': 'b', 'verdict': 'incorrect', 'suggested_rating': 'Again'}, path=path)
    judge_log.append_event('judgement', {'judgement_id': 'c', 'verdict': 'correct'}, path=path)
    judge_log.append_event('grade', {'judgement_id': 'a', 'final_rating': 'Good'}, path=path)
    judge_log.append_event('grade', {'judgement_id': 'b', 'final_rating': 'Hard'}, path=path)
    with path.open('a') as fh:
        fh.write('not json\n')

    assert len(path.read_text().splitlines()) == 6
    joined = {j['judgement_id']: j for j in judge_log.read_judgements(path)}
    assert (joined['a']['final_rating'], joined['a']['agrees'], joined['a']['overridden']) == ('Good', True, False)
    # Overrode the judge: it said incorrect, the learner counted it as right.
    assert (joined['b']['final_rating'], joined['b']['agrees'], joined['b']['overridden']) == ('Hard', False, True)
    assert (joined['c']['final_rating'], joined['c']['agrees'], joined['c']['overridden']) == (None, None, None)
    assert all('timestamp' in j for j in joined.values())


# ---------- Routes ----------


def test_text_mode_hidden_without_config(logged_in, test_card, judge_config):
    page = logged_in.get('/practice').get_data(as_text=True)
    assert 'Type your answers' not in page

    params, _ = _start(logged_in, text='1')
    assert 'text' not in params  # falls back to a self-graded session

    token = params['token'][0]
    session_page = logged_in.get(f'/practice/session?token={token}&text=1').get_data(as_text=True)
    assert "'forward', false, false)" in session_page

    _, state = _session_state(token)
    resp = logged_in.post(f'/api/session/judge?token={token}', data={'card_state_id': state.id, 'answer': 'x'})
    assert resp.status_code == 404


def test_text_mode_offered_with_judge(logged_in, test_card, fake_judge):
    assert 'Type your answers' in logged_in.get('/practice').get_data(as_text=True)

    params, _ = _start(logged_in, text='1')
    assert params['text'] == ['1']
    token = params['token'][0]
    session_page = logged_in.get(f'/practice/session?token={token}&text=1').get_data(as_text=True)
    assert "'forward', false, true)" in session_page


def test_text_mode_drops_reverse_and_multiple_choice(logged_in, test_user, db_session, fake_judge):
    tag = Tag(name='flags', user_id=test_user.id)
    db_session.add(tag)
    db_session.flush()
    for name in ('Romania', 'Chad', 'Indonesia', 'Monaco'):
        card = Card(front=f'flag of {name}', back=name, user_id=test_user.id)
        card.tags = [tag]
        db_session.add(card)
    db_session.commit()

    params, _ = _start(logged_in, tags='flags', text='1', direction='mixed', choice='1')
    assert params['text'] == ['1']
    assert 'direction' not in params
    assert 'choice' not in params

    token = params['token'][0]
    # Even a hand-edited session URL keeps text mode forward-only and non-choice.
    session_page = logged_in.get(
        f'/practice/session?token={token}&text=1&direction=mixed&choice=1'
    ).get_data(as_text=True)
    assert "'forward', false, true)" in session_page

    cards_payload = logged_in.get(
        f'/api/session/cards?token={token}&text=1&choice=1'
    ).get_json()
    assert all(card['choices'] is None for card in cards_payload['cards'])


def test_judge_then_override_logs_both_lines(logged_in, test_card, fake_judge, db_session):
    params, _ = _start(logged_in, text='1')
    token = params['token'][0]
    session, state = _session_state(token)

    resp = logged_in.post(f'/api/session/judge?token={token}',
                          data={'card_state_id': state.id, 'answer': 'test back'})
    assert resp.status_code == 200
    data = resp.get_json()
    assert data['verdict'] == 'correct'
    assert data['suggested_rating'] == 'Good'
    assert 0 < data['confidence'] <= 1

    # The learner overrides the judge and rates Hard.
    resp = logged_in.post(f'/api/session/rate?token={token}', data={
        'card_state_id': state.id, 'rating': 'Hard', 'mode': 'text', 'judgement_id': data['judgement_id'],
    })
    assert resp.status_code == 200

    judgement, grade = _lines(fake_judge)
    assert judgement['event'] == 'judgement'
    assert judgement['judgement_id'] == data['judgement_id']
    assert judgement['card_id'] == test_card.id
    assert judgement['session_id'] == session.id
    assert judgement['deck'] is None
    assert judgement['front'] == 'Test Front'
    assert judgement['reference_answer'] == 'Test Back'
    assert judgement['typed_answer'] == 'test back'
    assert judgement['model'] == 'fake-judge'
    assert judgement['verdict'] == 'correct'
    assert judgement['confidence'] == data['confidence']
    assert judgement['latency_ms'] >= 0
    assert judgement['timestamp']

    assert grade == {**grade, 'event': 'grade', 'judgement_id': data['judgement_id'],
                     'card_id': test_card.id, 'final_rating': 'Hard'}
    assert judgement['suggested_rating'] == 'Good'
    [joined] = judge_log.read_judgements(fake_judge)
    assert joined['agrees'] is True        # Hard still says "I got it right"
    assert joined['overridden'] is True    # but it isn't the preselected Good

    review = Review.query.filter_by(card_id=test_card.id).one()
    assert review.rating == 'Hard'
    assert ReviewMode.query.filter_by(review_id=review.id).one().mode == 'text'


def test_reverse_card_is_judged_against_the_front(logged_in, test_card, fake_judge):
    params, _ = _start(logged_in, text='1', direction='mixed')
    token = params['token'][0]
    _, state = _session_state(token)

    data = logged_in.post(f'/api/session/judge?token={token}', data={
        'card_state_id': state.id, 'answer': 'Test Front', 'reverse': '1',
    }).get_json()

    assert data['verdict'] == 'correct'
    [line] = _lines(fake_judge)
    assert (line['front'], line['reference_answer'], line['reverse']) == ('Test Back', 'Test Front', True)


def test_incorrect_suggests_again(logged_in, test_card, fake_judge):
    params, _ = _start(logged_in, text='1')
    token = params['token'][0]
    _, state = _session_state(token)

    data = logged_in.post(f'/api/session/judge?token={token}',
                          data={'card_state_id': state.id, 'answer': 'something else'}).get_json()
    assert (data['verdict'], data['suggested_rating']) == ('incorrect', 'Again')


def test_judge_failure_is_logged_and_reported(logged_in, test_card, fake_judge, monkeypatch):
    class Broken(Judge):
        model_name = 'broken-judge'

        def judge(self, **_kwargs):
            raise JudgeError('JEV returned HTTP 503')

    monkeypatch.setattr('src.routes.practice.get_judge', Broken)
    params, _ = _start(logged_in, text='1')
    token = params['token'][0]
    _, state = _session_state(token)

    resp = logged_in.post(f'/api/session/judge?token={token}', data={'card_state_id': state.id, 'answer': 'x'})

    assert resp.status_code == 502
    [line] = _lines(fake_judge)
    assert line['verdict'] is None
    assert line['error'] == 'JEV returned HTTP 503'
    assert line['model'] == 'broken-judge'


def test_judge_records_model_version_from_the_judge(logged_in, test_card, fake_judge, monkeypatch):
    class Versioned(Judge):
        model_name = 'jev-latest'

        def judge(self, **_kwargs):
            return Judgement(INCORRECT, 0.7, model='jev-1.14.0', raw={'choice': 'no_answer'})

    monkeypatch.setattr('src.routes.practice.get_judge', Versioned)
    params, _ = _start(logged_in, text='1')
    token = params['token'][0]
    _, state = _session_state(token)
    logged_in.post(f'/api/session/judge?token={token}', data={'card_state_id': state.id, 'answer': 'x'})

    [line] = _lines(fake_judge)
    assert line['model'] == 'jev-1.14.0'
    assert line['details'] == {'choice': 'no_answer'}


@pytest.mark.parametrize(('data', 'status'), [
    ({'answer': 'x'}, 404),                       # no card state
    ({'card_state_id': 'STATE', 'answer': '  '}, 400),  # empty answer
])
def test_judge_rejects_bad_requests(logged_in, test_card, fake_judge, data, status):
    params, _ = _start(logged_in, text='1')
    token = params['token'][0]
    _, state = _session_state(token)
    data = {k: (state.id if v == 'STATE' else v) for k, v in data.items()}

    assert logged_in.post(f'/api/session/judge?token={token}', data=data).status_code == status
    assert not fake_judge.exists()


def test_judge_rejects_other_users_session(logged_in, test_card, fake_judge, db_session):
    params, _ = _start(logged_in, text='1')
    token = params['token'][0]
    session, state = _session_state(token)
    session.user_id = session.user_id + 999
    db_session.commit()

    resp = logged_in.post(f'/api/session/judge?token={token}', data={'card_state_id': state.id, 'answer': 'x'})
    assert resp.status_code == 404


def test_plain_rating_writes_no_log(logged_in, test_card, fake_judge):
    params, _ = _start(logged_in)
    token = params['token'][0]
    _, state = _session_state(token)
    logged_in.post(f'/api/session/rate?token={token}', data={'card_state_id': state.id, 'rating': 'Good'})
    assert not fake_judge.exists()


def test_card_model_untouched():
    """Text mode needs no schema change: no new columns on existing tables."""
    assert 'typed_answer' not in Card.__table__.columns
