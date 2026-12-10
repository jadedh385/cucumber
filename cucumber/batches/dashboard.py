"""The Dashboard's six charts (U5.3 design §4.3). Reads only.

Charts 2–6 are the Metrics tables' own cells (AC3): nothing here works out a
rate, a factor or a median. Chart 1, units in each stage now, is its own read.
"""

from dataclasses import dataclass

from django.contrib.auth.models import User

from cucumber.batches.growth import FactorCell, StageCell
from cucumber.batches.metrics import Cell, Period, Scope
from cucumber.batches.models import Batch


@dataclass(frozen=True)
class NowCell:
    """One bar of chart 1: the open batches at one stage, in one count unit."""

    stage: str  # "" = no stage
    count_unit: str
    is_quarantined: bool
    batches: int
    units: int


@dataclass(frozen=True)
class Board:
    now: tuple[NowCell, ...]  # chart 1
    weeks: tuple[Cell, ...]  # chart 2
    output: tuple[Cell, ...]  # chart 3
    media: tuple[Cell, ...]  # chart 4
    factors: tuple[FactorCell, ...]  # chart 5
    stages: tuple[StageCell, ...]  # chart 6
    my_weeks: tuple[Cell, ...] | None  # None unless "Just me"
    my_output: tuple[Cell, ...] | None
    my_media: tuple[Cell, ...] | None


def stage_now(by_user: User, plant_pk: int | None) -> tuple[NowCell, ...]:
    """Open batches with units left, by stage and count unit (AC2, F9)."""
    raise NotImplementedError("U5.3 G3")


def now_behind(
    by_user: User,
    plant_pk: int | None,
    stage: str,
    unit: str,
    is_quarantined: bool,
) -> tuple[Batch, ...]:
    """The open batches behind one chart 1 bar; none is a 404."""
    raise NotImplementedError("U5.3 G3")


def board(
    by_user: User, period: Period, scope: Scope, stages_period: Period | None = None
) -> Board:
    """All six charts. Chart 6 reads `stages_period` when given (F17)."""
    raise NotImplementedError("U5.3 G3")
