"""Multiple-choice options for practice cards.

A card can be asked as multiple choice when its answer side is short (one line
of at most ``SHORT_ANSWER_MAX`` characters, or a single image) and the
tag it is practised under holds at least ``DISTRACTORS`` other distinct short
answers to use as wrong options.

The distractors come from every card with that tag, not just the cards in the
session, so a small due pile still gets a full set of options.
"""
import random
import re

from src.content.markdown import preprocess_markdown

SHORT_ANSWER_MAX = 80
DISTRACTORS = 3

# A lone Markdown image, e.g. ``![Flag of Romania](/media/<sha256>)``. Counts as
# short whatever its length: a media URL alone is 76 characters.
_LONE_IMAGE = re.compile(r'!\[[^\]\n]*\]\([^)\s]+\)')

# Scheduling weights: picking the right answer from a list is easier than
# recalling it, so a correct pick counts as Hard rather than Good.
CORRECT_RATING = 'Hard'
WRONG_RATING = 'Again'


def _normalize(text):
    return ' '.join((text or '').split()).casefold()


def is_short_answer(text):
    """True if ``text`` fits on an option button: one short line, or a single image."""
    stripped = (text or '').strip()
    if not stripped or '\n' in stripped:
        return False
    return len(stripped) <= SHORT_ANSWER_MAX or bool(_LONE_IMAGE.fullmatch(stripped))


def build_options(card, pool, side, rng=random):
    """Options for asking ``card`` with ``side`` ('front' or 'back') as the answer.

    Returns a shuffled list of ``{'content': ..., 'correct': bool}`` with one
    correct option and ``DISTRACTORS`` wrong ones, or ``None`` when the card's
    answer is too long or ``pool`` has too few distinct short answers.
    """
    answer = getattr(card, side)
    if not is_short_answer(answer):
        return None

    correct_key = _normalize(answer)
    distinct = {}
    for other in pool:
        text = getattr(other, side)
        key = _normalize(text)
        if other.id == card.id or key == correct_key or key in distinct:
            continue
        if is_short_answer(text):
            distinct[key] = text.strip()
    if len(distinct) < DISTRACTORS:
        return None

    wrong = rng.sample(sorted(distinct.values()), DISTRACTORS)
    options = [{'content': preprocess_markdown(answer.strip()), 'correct': True}]
    options += [{'content': preprocess_markdown(text), 'correct': False} for text in wrong]
    rng.shuffle(options)
    return options


def single_tag(tag_filter):
    """The one tag in a comma-separated tag filter, or ``None`` for zero or several."""
    names = [t.strip().lower() for t in (tag_filter or '').split(',') if t.strip()]
    return names[0] if len(set(names)) == 1 else None
