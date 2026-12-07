from datetime import UTC, datetime
from types import SimpleNamespace

from fsrs import Card as FSRSCard
from fsrs import Rating, Scheduler

from src.scheduling.fsrs_state import (
    PHASE_BY_INT,
    PHASE_BY_NAME,
    CardSchedulerState,
)


def test_phase_int_string_constants_are_inverses():
    for i, name in PHASE_BY_INT.items():
        assert PHASE_BY_NAME[name] == i
    assert set(PHASE_BY_INT) == {1, 2, 3}
    assert set(PHASE_BY_NAME) == {"learning", "review", "relearning"}


def test_from_fsrs_card_extracts_all_fields():
    now = datetime(2026, 4, 27, 12, 0, tzinfo=UTC)
    fsrs_card = FSRSCard(
        state=2,
        step=None,
        stability=12.5,
        difficulty=4.2,
        due=now,
        last_review=now,
    )
    state = CardSchedulerState.from_fsrs_card(fsrs_card)
    assert state.phase == "review"
    assert state.stability == 12.5
    assert state.difficulty == 4.2
    assert state.next_due == now
    assert state.last_reviewed == now


def test_to_fsrs_kwargs_omits_none_so_constructor_defaults_apply():
    state = CardSchedulerState()
    kwargs = state.to_fsrs_kwargs()
    assert kwargs == {}
    fresh = FSRSCard(**kwargs)
    assert fresh.state.value == 1  # FSRS default is Learning


def test_to_fsrs_kwargs_round_trips_phase_string_back_to_state_int():
    for phase, expected_int in PHASE_BY_NAME.items():
        state = CardSchedulerState(phase=phase)
        kwargs = state.to_fsrs_kwargs()
        assert kwargs["state"] == expected_int


def test_unknown_phase_string_is_skipped_in_kwargs():
    state = CardSchedulerState(phase="quantum")
    assert "state" not in state.to_fsrs_kwargs()


def test_unknown_state_int_from_fsrs_card_yields_none_phase():
    stub = SimpleNamespace(
        state=99, step=None, stability=None, difficulty=None,
        due=None, last_review=None,
    )
    state = CardSchedulerState.from_fsrs_card(stub)
    assert state.phase is None


def test_full_round_trip_via_fsrs_review_preserves_state():
    now = datetime(2026, 4, 27, 12, 0, tzinfo=UTC)
    scheduler = Scheduler()

    fresh = FSRSCard(due=now)
    reviewed, _ = scheduler.review_card(fresh, Rating.Good, review_datetime=now)

    state = CardSchedulerState.from_fsrs_card(reviewed)
    rebuilt = FSRSCard(**state.to_fsrs_kwargs())

    # FSRS keeps state as int when the kwargs constructor is used and
    # coerces to State enum during review_card; compare on numeric value.
    rebuilt_state = rebuilt.state.value if hasattr(rebuilt.state, "value") else rebuilt.state
    assert rebuilt_state == reviewed.state.value
    assert rebuilt.stability == reviewed.stability
    assert rebuilt.difficulty == reviewed.difficulty
    assert rebuilt.due == reviewed.due
    assert rebuilt.last_review == reviewed.last_review


def test_from_card_with_all_none_fields():
    card = SimpleNamespace(
        phase=None, step=None, stability=None, difficulty=None,
        last_reviewed=None, next_due=None,
    )
    state = CardSchedulerState.from_card(card)
    assert state.phase is None
    assert state.to_fsrs_kwargs() == {}


def test_write_to_assigns_all_columns():
    now = datetime(2026, 4, 27, 12, 0, tzinfo=UTC)
    card = SimpleNamespace(
        phase=None, step=None, stability=None, difficulty=None,
        last_reviewed=None, next_due=None,
    )
    state = CardSchedulerState(
        phase="review", step=None, stability=8.0, difficulty=5.5,
        last_reviewed=now, next_due=now,
    )
    state.write_to(card)
    assert card.phase == "review"
    assert card.step is None
    assert card.stability == 8.0
    assert card.difficulty == 5.5
    assert card.last_reviewed == now
    assert card.next_due == now


def test_write_to_does_not_clobber_existing_datetimes_with_none():
    """Mirrors the rate_card flow: route writes `card.last_reviewed = now`
    before FSRS runs; if FSRS leaves last_review None, the wrapper must not
    blank it out."""
    earlier = datetime(2026, 4, 26, 12, 0, tzinfo=UTC)
    card = SimpleNamespace(
        phase="learning", step=0, stability=1.0, difficulty=4.0,
        last_reviewed=earlier, next_due=earlier,
    )
    state = CardSchedulerState(
        phase="learning", step=0, stability=1.0, difficulty=4.0,
        last_reviewed=None, next_due=None,
    )
    state.write_to(card)
    assert card.last_reviewed == earlier
    assert card.next_due == earlier


def test_datetime_round_trip_preserves_utc():
    now = datetime(2026, 4, 27, 12, 0, tzinfo=UTC)
    card = SimpleNamespace(
        phase="review", step=None, stability=10.0, difficulty=4.0,
        last_reviewed=now, next_due=now,
    )
    state = CardSchedulerState.from_card(card)
    fsrs_card = FSRSCard(**state.to_fsrs_kwargs())
    assert fsrs_card.due == now
    assert fsrs_card.last_review == now
    rebuilt = CardSchedulerState.from_fsrs_card(fsrs_card)
    assert rebuilt.next_due.tzinfo is not None
    assert rebuilt.next_due == now
