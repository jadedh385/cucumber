"""One culture line: its stages, contamination and open batches (U2.1 design
§4.2). Reads only; nothing is written.

G2 stubs: every function raises until G3.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime

from django.contrib.auth.models import User

G3 = "U2.1 G3"


@dataclass(frozen=True)
class StageReached:
    """One per ranked stage the line reached."""

    stage: str
    on: date
    batch_id: int  # the batch that got there first
    days_from_previous: int | None  # None for the first, or when it came first (F2)


@dataclass(frozen=True)
class Contaminated:
    """One row of the contamination log (F10)."""

    event_id: int
    batch_id: int
    action: str  # contamination, quarantine, release, loss
    child_id: int | None  # the batch a quarantine made
    on: datetime
    qty: int  # effective qty_out (0 for a release)
    unit: str  # the batch's count_unit
    reason: str  # "" when none
    note: str


@dataclass(frozen=True)
class Line:
    top_id: int
    batch_ids: tuple[int, ...]  # top first, then parent before child
    started_on: date | None  # the top's first effective Intake; None when voided
    stages: tuple[StageReached, ...]
    days_to_saleable: int | None  # `growth.lines()`'s rule (F2); None if not (yet)
    contaminated: tuple[Contaminated, ...]  # oldest first
    is_imported: bool
    is_voided: bool


@dataclass(frozen=True)
class LineRow:
    """One row of the plant page's Lines table (F12)."""

    top_id: int
    started_on: date
    furthest_stage: str
    open_batches: int
    thrown_away: dict[str, int]  # by count unit


def top_id(plant_id: int, batch_id: int) -> int:
    """The top of the batch's line, from one query (F4)."""
    raise NotImplementedError(G3)


def read_line(by_user: User, batch_id: int) -> Line:
    """The line the batch is in; Http404 when there is no such batch."""
    raise NotImplementedError(G3)


def plant_lines(by_user: User, plant_id: int) -> tuple[LineRow, ...]:
    """Newest line first; none for a voided top or one with no Intake (F12, F13)."""
    raise NotImplementedError(G3)


def thrown_away(rows: Iterable[Contaminated]) -> dict[str, int]:
    """Contamination and the log's losses, by count unit (F11)."""
    raise NotImplementedError(G3)


def quarantined(rows: Iterable[Contaminated]) -> dict[str, int]:
    """Quarantine rows, by count unit (F11)."""
    raise NotImplementedError(G3)
