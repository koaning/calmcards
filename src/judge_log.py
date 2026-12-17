"""Append-only JSONL log of text-mode judgements.

Every judgement the judge model makes is written as one ``"event": "judgement"``
line. When the learner then grades the card, a second ``"event": "grade"`` line
records the rating that actually counted for scheduling, linked to the first by
``judgement_id``. Nothing is ever rewritten, so the file is safe to tail, copy or
read while the app is running.

``read_judgements`` joins the two kinds of line back together, which is all a
notebook (or a later review page) needs to measure how often we agree with the
judge.
"""
import json
import threading
from datetime import UTC, datetime
from pathlib import Path

from flask import current_app

from src.settings import effective_judge_settings

DEFAULT_LOG_PATH = Path(__file__).resolve().parent.parent / 'instance' / 'judge_log.jsonl'

# Ratings that mean "I got it right" when comparing a grade with a verdict.
PASSING_RATINGS = {'Hard', 'Good', 'Easy'}

_lock = threading.Lock()


def log_path():
    """Where the log lives: ``JUDGE_LOG_PATH``, ``[judge] log_path`` or ``instance/judge_log.jsonl``."""
    configured = effective_judge_settings(current_app.config).log_path
    return Path(configured) if configured else DEFAULT_LOG_PATH


def _now_iso():
    return datetime.now(UTC).isoformat()


def append_event(event, record, path=None):
    """Append one ``event`` line (``record`` plus a timestamp) to the log."""
    path = Path(path) if path else log_path()
    line = {'event': event, 'timestamp': _now_iso(), **record}
    data = json.dumps(line, ensure_ascii=False) + '\n'
    path.parent.mkdir(parents=True, exist_ok=True)
    with _lock, path.open('a', encoding='utf-8') as fh:
        fh.write(data)
    return line


def read_events(path=None):
    """Every line in the log, oldest first. Unreadable lines are skipped."""
    path = Path(path) if path else log_path()
    if not path.exists():
        return []
    events = []
    with path.open(encoding='utf-8') as fh:
        for line in fh:
            text = line.strip()
            if not text:
                continue
            try:
                events.append(json.loads(text))
            except json.JSONDecodeError:
                continue
    return events


def read_judgements(path=None):
    """Judgements joined with the grade the learner gave afterwards.

    Each judgement gets ``final_rating`` (``None`` if the card was never graded,
    e.g. the session was abandoned), ``agrees``: whether that grade points the
    same way as the verdict (a passing grade for "correct", Again for
    "incorrect"), and ``overridden``: whether the final grade differs from the
    one the verdict gave (the learner chose "I was right"). Both are ``None``
    when there is nothing to compare.
    """
    events = read_events(path)
    grades = {e['judgement_id']: e for e in events if e.get('event') == 'grade' and e.get('judgement_id')}
    joined = []
    for e in events:
        if e.get('event') != 'judgement':
            continue
        grade = grades.get(e.get('judgement_id'))
        final = grade.get('final_rating') if grade else None
        agrees = None
        if final and e.get('verdict') in ('correct', 'incorrect'):
            agrees = (final in PASSING_RATINGS) == (e['verdict'] == 'correct')
        suggested = e.get('suggested_rating')
        overridden = (final != suggested) if (final and suggested) else None
        joined.append({**e, 'final_rating': final, 'agrees': agrees, 'overridden': overridden})
    return joined
