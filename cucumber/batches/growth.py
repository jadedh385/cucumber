"""Multiplication, stages and weeks to saleable, worked out from events (U5.1b
design §4.2). No writes.

Stubs until G3; the contracts are in design §15.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum

from django.contrib.auth.models import User

from cucumber.batches.metrics import Period

NOT_BUILT = "U5.1b G3"


class Growth(StrEnum):
    """One per table; apart from `metrics.By`, whose lines are other things."""

    FACTOR = "factor"
    STAGE = "stage"
    SALEABLE = "saleable"


class StayEnd(StrEnum):
    FINISHED = "finished"  # the batch itself moved on, so it has days (F9)
    RUNNING = "running"
    ENDED = "ended"  # without a time


class LineEnd(StrEnum):
    ARRIVED = "arrived"
    NOT_YET = "not_yet"
    ENDED = "ended"  # nothing left open, never saleable


@dataclass(frozen=True)
class SessionCounted:
    """One subculture session whose children count the parent's unit (F1, F2)."""

    event_id: int  # the subculture event
    batch_id: int  # the parent
    shown_id: str
    plant_pk: int
    plant_label: str
    count_unit: str
    day: date
    used: int
    made: int
    cycle_days: int | None  # None: no put-on date, or an imported one (F5, F14)


@dataclass(frozen=True)
class Stay:
    """One batch in one stage, from the first time it entered (F7–F10)."""

    batch_id: int
    shown_id: str
    stage: str
    rank: int  # the stage's `sort_order`
    entered_on: date
    moved_on: date | None  # the batch or a descendant first reached higher
    end: StayEnd
    days: int | None  # only when FINISHED
    is_open: bool  # the batch or a descendant is


@dataclass(frozen=True)
class LineCounted:
    """One Intake batch and everything descended from it (F12, F13)."""

    batch_id: int  # the top
    shown_id: str
    plant_pk: int
    plant_label: str
    started_on: date
    end: LineEnd
    saleable_on: date | None
    saleable_batch_id: int | None
    saleable_shown_id: str | None
    days: int | None  # only when ARRIVED


@dataclass(frozen=True)
class FactorCell:
    key: str  # str(plant_pk)
    count_unit: str
    sessions: int
    used: int
    made: int
    factor: Decimal | None  # None below MIN_BATCHES sessions
    with_cycle: int
    cycle_days: Decimal | None  # median; None below MIN_BATCHES with a cycle


@dataclass(frozen=True)
class StageCell:
    key: str  # the stage code
    entered: int
    moved_on: int
    still_open: int  # not moved on, and open
    percent: Decimal | None  # None below MIN_BATCHES entered
    finished: int
    running: int
    ended: int
    median_days: Decimal | None  # None below MIN_BATCHES finished


@dataclass(frozen=True)
class SaleableCell:
    key: str  # str(plant_pk)
    lines: int
    arrived: int
    not_yet: int
    ended: int
    median_weeks: Decimal | None  # None below MIN_BATCHES arrived


Counted = SessionCounted | Stay | LineCounted


def factors(by_user: User, period: Period) -> tuple[SessionCounted, ...]:
    """The same-unit sessions subcultured in `period`, oldest first."""
    raise NotImplementedError(NOT_BUILT)


def stays(by_user: User, period: Period) -> tuple[Stay, ...]:
    """The stays entered in `period`, oldest first; none at the highest stage."""
    raise NotImplementedError(NOT_BUILT)


def lines(by_user: User, period: Period) -> tuple[LineCounted, ...]:
    """The lines started in `period`, oldest first."""
    raise NotImplementedError(NOT_BUILT)


def factor_cells(sessions: Iterable[SessionCounted]) -> tuple[FactorCell, ...]:
    """By plant label, then count unit. Pure."""
    raise NotImplementedError(NOT_BUILT)


def stage_cells(found: Iterable[Stay]) -> tuple[StageCell, ...]:
    """In stage order. Pure."""
    raise NotImplementedError(NOT_BUILT)


def saleable_cells(found: Iterable[LineCounted]) -> tuple[SaleableCell, ...]:
    """By plant label. Pure."""
    raise NotImplementedError(NOT_BUILT)


def behind(
    by_user: User, by: Growth, period: Period, key: str, unit: str
) -> tuple[Counted, ...]:
    """What is behind one line; a line that isn't there is a 404. `unit` is
    empty but for FACTOR."""
    raise NotImplementedError(NOT_BUILT)
