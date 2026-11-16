"""U1.7 design §4.1: the Collection count sheet (SOP-6).

Every open batch of a Collection plant, by location, with its last Count and
whether it is overdue; the typed numbers saved as one `Count` per batch in one
operation.

G2 stubs: the dataclasses are real, the functions are built at G3.
"""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime

from django.contrib.auth.models import User

from cucumber.batches.models import Batch
from cucumber.events.services import Saved

MAX_SHEET_ROWS = 300  # 3× the G5 target of 100 (F5)


@dataclass(frozen=True)
class SheetRow:
    """One line of the sheet, read only."""

    batch: Batch  # with plant, location, stage
    last_counted: date | None  # Bangkok date of the latest effective Count
    due: date  # due_on(last_counted or the first entry's Bangkok date)
    is_overdue: bool


@dataclass(frozen=True)
class CountSheet:
    """What the sheet posts."""

    counts: Mapping[int, int]  # batch id → counted number; blank rows left out
    occurred_at: datetime | None = None
    staff_id: int | None = None


def due_on(counted: date) -> date:
    """`counted` + 1 calendar month, the day clamped to the month's end (F2)."""
    raise NotImplementedError("U1.7 G3")


def sheet_rows(today: date) -> list[SheetRow]:
    """Open batches of Collection plants, by location, overdue first (AC1–AC4)."""
    raise NotImplementedError("U1.7 G3")


def overdue_count(today: date) -> int:
    """How many sheet rows are overdue: the home tile's number (AC16)."""
    raise NotImplementedError("U1.7 G3")


def count_sheet(operation_id: uuid.UUID, recorded_by: User, sheet: CountSheet) -> Saved:
    """One `Count` per typed batch, in one operation: all or none (AC7)."""
    raise NotImplementedError("U1.7 G3")


def write_count_sheet(
    operation_id: uuid.UUID, recorded_by: User, sheet: CountSheet
) -> Saved:
    """The writes of `count_sheet`, inside its transaction; the preview calls it."""
    raise NotImplementedError("U1.7 G3")
