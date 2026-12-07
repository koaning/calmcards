"""FSRS scheduler state for one Card row.

Bridges the FSRS library's int-coded `state` enum and Python datetimes with
the Card row's column shape: a string `phase` plus per-field columns.

The FSRS State enum has only Learning/Review/Relearning. A card with no
review history has `phase=None` here (and NULL in the DB).
"""

from datetime import datetime
from typing import Any

from pydantic import BaseModel

PHASE_BY_INT: dict[int, str] = {
    1: "learning",
    2: "review",
    3: "relearning",
}
PHASE_BY_NAME: dict[str, int] = {v: k for k, v in PHASE_BY_INT.items()}


class CardSchedulerState(BaseModel):
    phase: str | None = None
    step: int | None = None
    stability: float | None = None
    difficulty: float | None = None
    last_reviewed: datetime | None = None
    next_due: datetime | None = None

    @classmethod
    def from_card(cls, card: Any) -> "CardSchedulerState":
        return cls(
            phase=card.phase,
            step=card.step,
            stability=card.stability,
            difficulty=card.difficulty,
            last_reviewed=card.last_reviewed,
            next_due=card.next_due,
        )

    @classmethod
    def from_fsrs_card(cls, fsrs_card: Any) -> "CardSchedulerState":
        state_val = getattr(fsrs_card, "state", None)
        if hasattr(state_val, "value"):
            state_val = state_val.value
        return cls(
            phase=PHASE_BY_INT.get(state_val) if state_val is not None else None,
            step=getattr(fsrs_card, "step", None),
            stability=getattr(fsrs_card, "stability", None),
            difficulty=getattr(fsrs_card, "difficulty", None),
            last_reviewed=getattr(fsrs_card, "last_review", None),
            next_due=getattr(fsrs_card, "due", None),
        )

    def to_fsrs_kwargs(self) -> dict[str, Any]:
        """Kwargs for ``FSRSCard(**...)``. Omits None entries so the FSRS
        constructor's own defaults handle uninitialised fields."""
        kwargs: dict[str, Any] = {}
        if self.phase in PHASE_BY_NAME:
            kwargs["state"] = PHASE_BY_NAME[self.phase]
        if self.step is not None:
            kwargs["step"] = self.step
        if self.stability is not None:
            kwargs["stability"] = self.stability
        if self.difficulty is not None:
            kwargs["difficulty"] = self.difficulty
        if self.next_due is not None:
            kwargs["due"] = self.next_due
        if self.last_reviewed is not None:
            kwargs["last_review"] = self.last_reviewed
        return kwargs

    def write_to(self, card: Any) -> None:
        card.phase = self.phase
        card.step = self.step
        card.stability = self.stability
        card.difficulty = self.difficulty
        # Datetimes guarded so we don't clobber a value the route just set
        # (rate_card writes `card.last_reviewed = now` before invoking FSRS).
        if self.last_reviewed is not None:
            card.last_reviewed = self.last_reviewed
        if self.next_due is not None:
            card.next_due = self.next_due
