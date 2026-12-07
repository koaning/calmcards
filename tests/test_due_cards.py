"""Shared due-card selection used by API and terminal clients."""

from datetime import UTC, datetime, timedelta

from src.extensions import db
from src.models import Card, Tag, User
from src.scheduling.due import select_due_cards


def _card(user_id, front, *, next_due=None, created_at=None, tags=()):
    card = Card(
        front=front,
        back=f"{front} back",
        user_id=user_id,
        next_due=next_due,
        created_at=created_at or datetime.now(UTC),
    )
    card.tags = list(tags)
    db.session.add(card)
    return card


def test_select_due_cards_orders_due_then_new_and_reports_unbounded_totals(db_session, test_user):
    now = datetime.now(UTC)
    oldest = _card(test_user.id, "oldest due", next_due=now - timedelta(days=3))
    recent = _card(test_user.id, "recent due", next_due=now - timedelta(hours=1))
    first_new = _card(test_user.id, "first new", created_at=now - timedelta(days=2))
    _card(test_user.id, "second new", created_at=now - timedelta(days=1))
    _card(test_user.id, "future", next_due=now + timedelta(days=1))
    db_session.commit()

    selection = select_due_cards(test_user.id, limit=3)

    assert [card.id for card in selection.cards] == [oldest.id, recent.id, first_new.id]
    assert selection.due_total == 2
    assert selection.new_total == 2


def test_select_due_cards_filters_tags_and_excludes_new_when_requested(db_session, test_user):
    now = datetime.now(UTC)
    python = Tag(name="python", user_id=test_user.id)
    rust = Tag(name="rust", user_id=test_user.id)
    db_session.add_all([python, rust])
    _card(test_user.id, "python due", next_due=now - timedelta(days=1), tags=[python])
    _card(test_user.id, "python new", tags=[python])
    _card(test_user.id, "rust due", next_due=now - timedelta(days=1), tags=[rust])
    db_session.commit()

    selection = select_due_cards(test_user.id, tag_names=[" PYTHON "], include_new=False)

    assert [card.front for card in selection.cards] == ["python due"]
    assert selection.due_total == 1
    assert selection.new_total == 0


def test_select_due_cards_never_reads_another_owners_cards(db_session, test_user):
    other = User(username="other")
    db_session.add(other)
    db_session.flush()
    _card(other.id, "not mine")
    db_session.commit()

    selection = select_due_cards(test_user.id)

    assert selection.cards == []
    assert selection.due_total == 0
    assert selection.new_total == 0


def test_select_due_cards_skip_filters_before_limit_and_counts(db_session, test_user):
    now = datetime.now(UTC).replace(tzinfo=None)
    skipped = [Card(front=f'skip {i}', back='b', user_id=test_user.id, next_due=now - timedelta(days=10 - i))
               for i in range(3)]
    kept = Card(front='keep', back='b', user_id=test_user.id, next_due=now - timedelta(days=1))
    new = Card(front='skip new', back='b', user_id=test_user.id)
    db_session.add_all([*skipped, kept, new])
    db_session.commit()

    selection = select_due_cards(test_user.id, limit=2, skip=lambda card: card.front.startswith('skip'))

    assert [card.front for card in selection.cards] == ['keep']
    assert (selection.due_total, selection.new_total, selection.skipped_total) == (1, 0, 4)
