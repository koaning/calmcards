"""Shared due-card selection for browser-independent review clients."""

from dataclasses import dataclass
from datetime import UTC, datetime

from src.models import Card, Tag


@dataclass(frozen=True)
class DueCardSelection:
    """Cards selected for review plus the unbounded eligible totals."""

    cards: list[Card]
    due_total: int
    new_total: int
    skipped_total: int = 0


def select_due_cards(user_id, *, limit=20, tag_names=(), include_new=True, skip=None):
    """Return overdue cards first, followed by new cards up to ``limit``.

    Tags use the same OR semantics as the public review API: a card matching
    any requested tag qualifies. Totals are calculated before applying the
    limit so clients can show an accurate session overview.

    ``skip`` is an optional ``card -> bool``; matching cards are left out of
    both the cards and the totals, and counted in ``skipped_total``. It is
    applied before the limit, so skipped cards never crowd out the rest.
    """
    normalized_tags = [str(name).strip().lower() for name in tag_names if str(name).strip()]
    base = Card.query.filter_by(user_id=user_id)
    if normalized_tags:
        base = base.filter(Card.tags.any(Tag.name.in_(normalized_tags)))

    now = datetime.now(UTC).replace(tzinfo=None)
    due_query = base.filter(Card.next_due.is_not(None), Card.next_due <= now)
    if skip is not None:
        return _select_skipping(base, due_query, limit, include_new, skip)
    due_total = due_query.count()
    cards = due_query.order_by(Card.next_due.asc(), Card.id.asc()).limit(limit).all()

    new_total = base.filter(Card.next_due.is_(None)).count() if include_new else 0
    if include_new and len(cards) < limit:
        cards += (
            base.filter(Card.next_due.is_(None))
            .order_by(Card.created_at.asc(), Card.id.asc())
            .limit(limit - len(cards))
            .all()
        )

    return DueCardSelection(cards=cards, due_total=due_total, new_total=new_total)


def _select_skipping(base, due_query, limit, include_new, skip):
    """``select_due_cards`` with a Python-side ``skip`` filter (loads every eligible card)."""
    due = due_query.order_by(Card.next_due.asc(), Card.id.asc()).all()
    new = (
        base.filter(Card.next_due.is_(None)).order_by(Card.created_at.asc(), Card.id.asc()).all()
        if include_new else []
    )
    kept_due = [card for card in due if not skip(card)]
    kept_new = [card for card in new if not skip(card)]
    return DueCardSelection(
        cards=(kept_due + kept_new)[:limit],
        due_total=len(kept_due),
        new_total=len(kept_new),
        skipped_total=len(due) + len(new) - len(kept_due) - len(kept_new),
    )
