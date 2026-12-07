"""Unit tests for utility functions."""
from datetime import UTC, datetime, timedelta

import pytest
from werkzeug.exceptions import NotFound

from src.content.markdown import preprocess_markdown
from src.models import Card, Review
from src.sanitize import sanitize_card_content
from src.scheduling.scheduler import calculate_session_stats
from src.utils import format_duration, get_or_404


def test_preprocess_markdown_empty():
    """Test markdown preprocessing with empty content."""
    assert preprocess_markdown("") == ""
    assert preprocess_markdown(None) == ""


def test_preprocess_markdown_basic():
    """Test basic markdown preprocessing."""
    result = preprocess_markdown("**bold** text")
    assert result == "**bold** text"


def test_sanitize_card_content_chords():
    """Test sanitizing chord notation elements."""
    # Guitar (6 strings): C major x32010
    html_guitar = (
        '<fret-board frets="4" strings="6" chord="C">'
        '<string-note string="6" mute></string-note>'
        '<string-note string="5" fret="3" finger="3"></string-note>'
        '<string-note string="4" fret="2" finger="2"></string-note>'
        '<string-note string="3" open></string-note>'
        '<string-note string="2" fret="1" finger="1"></string-note>'
        '<string-note string="1" open></string-note>'
        '</fret-board>'
    )
    html_guitar_expected = (
        '<fret-board frets="4" strings="6" chord="C">'
        '<string-note string="6" mute=""></string-note>'
        '<string-note string="5" fret="3" finger="3"></string-note>'
        '<string-note string="4" fret="2" finger="2"></string-note>'
        '<string-note string="3" open=""></string-note>'
        '<string-note string="2" fret="1" finger="1"></string-note>'
        '<string-note string="1" open=""></string-note>'
        '</fret-board>'
    )
    assert sanitize_card_content(html_guitar) == html_guitar_expected

    html_with_li = '<fret-board chord="G"><ol><li value="3"></li></ol></fret-board>'
    assert sanitize_card_content(html_with_li) == html_with_li

    # Ukulele (4 strings): C major 0003
    html_uke = (
        '<fret-board frets="4" strings="4" chord="C">'
        '<string-note string="4" open></string-note>'
        '<string-note string="3" open></string-note>'
        '<string-note string="2" open></string-note>'
        '<string-note string="1" fret="3" finger="3"></string-note>'
        '</fret-board>'
    )
    html_uke_expected = (
        '<fret-board frets="4" strings="4" chord="C">'
        '<string-note string="4" open=""></string-note>'
        '<string-note string="3" open=""></string-note>'
        '<string-note string="2" open=""></string-note>'
        '<string-note string="1" fret="3" finger="3"></string-note>'
        '</fret-board>'
    )
    assert sanitize_card_content(html_uke) == html_uke_expected

    # Banjo (5 strings): C major 02012 in open G tuning
    html_banjo = (
        '<fret-board frets="4" strings="5" chord="C">'
        '<string-note string="5" open></string-note>'
        '<string-note string="4" fret="2" finger="2"></string-note>'
        '<string-note string="3" open></string-note>'
        '<string-note string="2" fret="1" finger="1"></string-note>'
        '<string-note string="1" fret="1" finger="1"></string-note>'
        '</fret-board>'
    )
    html_banjo_expected = (
        '<fret-board frets="4" strings="5" chord="C">'
        '<string-note string="5" open=""></string-note>'
        '<string-note string="4" fret="2" finger="2"></string-note>'
        '<string-note string="3" open=""></string-note>'
        '<string-note string="2" fret="1" finger="1"></string-note>'
        '<string-note string="1" fret="1" finger="1"></string-note>'
        '</fret-board>'
    )
    assert sanitize_card_content(html_banjo) == html_banjo_expected


def test_format_duration_none():
    """Test duration formatting with None values."""
    assert format_duration(None, None) == "N/A"
    assert format_duration(datetime.now(UTC), None) == "N/A"
    assert format_duration(None, datetime.now(UTC)) == "N/A"


def test_format_duration_zero():
    """Test duration formatting with zero or negative duration."""
    now = datetime.now(UTC)
    assert format_duration(now, now) == "0s"
    assert format_duration(now + timedelta(seconds=5), now) == "0s"


def test_format_duration_seconds_only():
    """Test duration formatting with seconds only."""
    start = datetime.now(UTC)
    end = start + timedelta(seconds=45)
    assert format_duration(start, end) == "45s"


def test_format_duration_minutes_and_seconds():
    """Test duration formatting with minutes and seconds."""
    start = datetime.now(UTC)
    end = start + timedelta(minutes=5, seconds=30)
    assert format_duration(start, end) == "5m 30s"


def test_format_duration_exact_minutes():
    """Test duration formatting with exact minutes."""
    start = datetime.now(UTC)
    end = start + timedelta(minutes=3)
    assert format_duration(start, end) == "3m 0s"


def test_get_or_404_found_by_id(app, db_session, test_card):
    """Test get_or_404 when object is found by ID."""
    with app.app_context():
        result = get_or_404(Card, id=test_card.id)
        assert result.id == test_card.id
        assert result.front == test_card.front


def test_get_or_404_found_by_filter(app, db_session, test_card):
    """Test get_or_404 when object is found by filter criteria."""
    with app.app_context():
        result = get_or_404(Card, card_uuid=test_card.card_uuid)
        assert result.id == test_card.id


def test_get_or_404_not_found(app, db_session):
    """Test get_or_404 raises 404 when object not found."""
    with app.app_context(), pytest.raises(NotFound):
        get_or_404(Card, id=99999)


def _add_review(db_session, *, user_id, card_id, session_id, rating, reviewed_at, stability):
    review = Review(
        user_id=user_id,
        card_id=card_id,
        session_id=session_id,
        rating=rating,
        reviewed_at=reviewed_at,
        stability=stability,
        difficulty=5.0,
    )
    db_session.add(review)
    return review


def test_calculate_session_stats_basic_metrics(app, db_session, test_session, test_user, test_cards):
    """Sessions report total_cards, time_spent, and zero ratings when no Reviews exist."""
    with app.app_context():
        if test_session.start_time.tzinfo is None:
            test_session.start_time = test_session.start_time.replace(tzinfo=UTC)
        test_session.end_time = test_session.start_time + timedelta(minutes=5, seconds=30)
        db_session.commit()

        stats = calculate_session_stats(test_session)

        assert stats['total_cards'] == 5
        assert stats['time_spent'] == "5m 30s"
        assert stats['rating_counts'] == {'Again': 0, 'Hard': 0, 'Good': 0, 'Easy': 0}


def test_calculate_session_stats_counts_each_rating_event(
    app, db_session, test_session, test_user, test_cards
):
    """A card rated Again then Good contributes one count to each rating."""
    with app.app_context():
        if test_session.start_time.tzinfo is None:
            test_session.start_time = test_session.start_time.replace(tzinfo=UTC)

        card = test_cards[0]
        _add_review(
            db_session,
            user_id=test_user.id,
            card_id=card.id,
            session_id=test_session.id,
            rating='Again',
            reviewed_at=test_session.start_time + timedelta(seconds=10),
            stability=0.5,
        )
        _add_review(
            db_session,
            user_id=test_user.id,
            card_id=card.id,
            session_id=test_session.id,
            rating='Good',
            reviewed_at=test_session.start_time + timedelta(seconds=60),
            stability=1.5,
        )

        test_session.end_time = test_session.start_time + timedelta(minutes=2)
        db_session.commit()

        stats = calculate_session_stats(test_session)

        assert stats['rating_counts']['Again'] == 1
        assert stats['rating_counts']['Good'] == 1
