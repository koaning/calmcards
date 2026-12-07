"""Database behavior behind the local terminal reviewer."""

from datetime import UTC, datetime, timedelta

import pytest

from calmcards_cli.review_service import ReviewCardUnavailableError, ReviewService
from src.extensions import db
from src.models import Card, Review, Tag


def test_review_service_lists_tags_counts_and_cards(single_user):
    app = single_user["app"]
    user_id = single_user["user_id"]
    now = datetime.now(UTC)
    with app.app_context():
        tag = Tag(name="python", user_id=user_id)
        due = Card(front="Due", back="Answer", user_id=user_id, next_due=now - timedelta(days=1), tags=[tag])
        new = Card(front="New", back="New answer", user_id=user_id, tags=[tag])
        db.session.add_all([due, new])
        db.session.commit()

        service = ReviewService(user_id)
        overview = service.overview("python")
        cards = service.cards(tag="python", limit=20)

        assert service.tags() == ["python"]
        assert (overview.due_total, overview.new_total) == (1, 1)
        assert [card.front for card in cards] == ["Due", "New"]
        assert cards[0].tags == ("python",)


def test_review_service_rates_and_logs_an_independent_review(single_user):
    app = single_user["app"]
    user_id = single_user["user_id"]
    with app.app_context():
        card = Card(front="Q", back="A", user_id=user_id)
        db.session.add(card)
        db.session.commit()
        card_uuid = card.card_uuid

        ReviewService(user_id).rate(card_uuid, "Good")

        db.session.refresh(card)
        review = Review.query.filter_by(card_id=card.id).one()
        assert card.last_rating == "Good"
        assert card.next_due is not None
        assert review.rating == "Good"
        assert review.session_id is None


def test_review_service_rolls_back_failed_rating(single_user, monkeypatch):
    app = single_user["app"]
    user_id = single_user["user_id"]
    with app.app_context():
        card = Card(front="Q", back="A", user_id=user_id)
        db.session.add(card)
        db.session.commit()

        def broken_rating(target, *_args, **_kwargs):
            target.last_rating = "Again"
            raise RuntimeError("database busy")

        monkeypatch.setattr("calmcards_cli.review_service.apply_rating", broken_rating)

        with pytest.raises(RuntimeError, match="database busy"):
            ReviewService(user_id).rate(card.card_uuid, "Again")

        db.session.refresh(card)
        assert card.last_rating is None
        assert Review.query.count() == 0


def test_review_service_rejects_a_missing_card(single_user):
    app = single_user["app"]
    with app.app_context(), pytest.raises(ReviewCardUnavailableError):
        ReviewService(single_user["user_id"]).rate("missing", "Good")
