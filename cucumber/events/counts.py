"""U1.7 design §4.1: the Collection count sheet (SOP-6).

Every open batch of a Collection plant, by location, with its last Count and
whether it is overdue; the typed numbers saved as one `Count` per batch in one
operation.
"""

import calendar
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime

from django.contrib.auth.models import User

from cucumber.batches.models import Batch, BatchStatus
from cucumber.core.dates import BANGKOK
from cucumber.core.refusals import Refused, message_for, refuse
from cucumber.events.entries import (
    LogEntry,
    as_proposed,
    check_count_start,
    check_open_qty,
    new_event,
)
from cucumber.events.models import Event
from cucumber.events.projection import (
    Effective,
    first_below_zero,
    first_empty_cut,
    last_count_at,
)
from cucumber.events.services import (
    NewEvent,
    Saved,
    plants_of,
    save_once,
    write_operation,
)
from cucumber.events.writing import lock_batches
from cucumber.ids.formats import batch_full_name
from cucumber.ids.issuing import lock_plants
from cucumber.plants.models import PlantStatus
from cucumber.references.fixed import Action
from cucumber.references.models import Location

MAX_SHEET_ROWS = 300  # typed rows; 3× the G5 target of 100 (F5)
PLACES = (Location.LAB, Location.NURSERY)  # the sheet's order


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


class RowRefused(Refused):
    """A refusal on one row: its words name the batch, `field` is its row (F4)."""

    def __init__(self, rule: str, message: str, field: str) -> None:
        super().__init__(rule, message)
        self.field = field


# ------------------------------------------------------------------ reading
def due_on(counted: date) -> date:
    """`counted` + 1 calendar month, the day clamped to the month's end (F2)."""
    year = counted.year + counted.month // 12
    month = counted.month % 12 + 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(counted.day, last_day))


def bangkok_date(moment: datetime) -> date:
    return moment.astimezone(BANGKOK).date()


def sheet_row(batch: Batch, events: Sequence[Effective], today: date) -> SheetRow:
    """Never counted: due from the first entry's date (F2)."""
    counted = last_count_at(events)
    last_counted = bangkok_date(counted) if counted else None
    since = last_counted or (bangkok_date(events[0].occurred_at) if events else today)
    due = due_on(since)
    return SheetRow(batch, last_counted, due, is_overdue=today > due)


def sheet_rows(today: date) -> list[SheetRow]:
    """Open batches of Collection plants, by location, overdue first (AC1–AC4).

    Two queries, whatever the number of batches (F1).
    """
    batches = list(
        Batch.objects.filter(
            status=BatchStatus.OPEN, plant__status=PlantStatus.COLLECTION
        ).select_related("plant", "location", "stage")
    )
    events = Event.objects.effective_events_of([batch.pk for batch in batches])
    rows = [sheet_row(batch, events.get(batch.pk, []), today) for batch in batches]
    return sorted(
        rows,
        key=lambda row: (
            PLACES.index(row.batch.location_id),
            not row.is_overdue,
            row.batch.plant.sku_id or "",  # a Collection plant may have no SKU
            row.batch.plant_id,
            row.batch.plant_seq,
        ),
    )


def overdue_count(today: date) -> int:
    """How many sheet rows are overdue: the home tile's number (AC16)."""
    return sum(row.is_overdue for row in sheet_rows(today))


# ------------------------------------------------------------------ saving
def count_sheet(operation_id: uuid.UUID, recorded_by: User, sheet: CountSheet) -> Saved:
    """One `Count` per typed batch, in one operation: all or none (AC7)."""
    return save_once(
        operation_id,
        recorded_by,
        lambda: write_count_sheet(operation_id, recorded_by, sheet),
    )


def write_count_sheet(
    operation_id: uuid.UUID, recorded_by: User, sheet: CountSheet
) -> Saved:
    """The writes of `count_sheet`, inside its transaction; the preview calls it."""

    def entries() -> list[NewEvent]:
        if not sheet.counts:
            raise refuse("count_sheet_empty")
        if len(sheet.counts) > MAX_SHEET_ROWS:
            raise refuse("count_sheet_too_long")  # before any lock (F5)
        ids = set(sheet.counts)
        lock_plants(plants_of(ids))  # plants first, in id order (F3)
        locked = lock_batches(ids)  # then every batch, in one ascending call
        events = Event.objects.effective_events_of(ids)  # one read for all (D-M1)
        return [
            count_event(locked[pk], sheet, events.get(pk, [])) for pk in sorted(ids)
        ]

    return write_operation(operation_id, recorded_by, entries)


def count_event(
    batch: Batch, sheet: CountSheet, events: Sequence[Effective]
) -> NewEvent:
    """One row's Count, checked on the events read under the locks (F3, F15)."""
    entry = LogEntry(
        Action.COUNT,
        sheet.counts[batch.pk],
        occurred_at=sheet.occurred_at,
        staff_id=sheet.staff_id,
    )
    try:
        check_row(batch, entry, events)
    except Refused as refusal:
        raise in_row(batch, refusal) from None
    return new_event(batch.pk, entry)


def check_row(batch: Batch, entry: LogEntry, events: Sequence[Effective]) -> None:
    if batch.status == BatchStatus.VOIDED:
        raise Refused("batch_not_open", message_for("batch_voided"))  # A-S3
    check_open_qty(batch, entry.qty, least=0)
    proposed = as_proposed(entry)
    check_count_start(events, proposed)
    # Named here: refresh's own check fires after the inserts, naming no batch (D-M2).
    if first_below_zero([*events, proposed]) is not None:
        raise refuse("batch_count_not_negative")
    if first_empty_cut([*events, proposed]) is not None:
        raise refuse("subculture_nothing_to_cut")


def in_row(batch: Batch, refusal: Refused) -> RowRefused:
    """The refusal, under the batch's row and naming it (F4); plain text."""
    plant = batch.plant
    name = batch_full_name(
        plant.sku_id, batch.plant_id, batch.plant_seq, plant.full_name
    )
    message = message_for("count_row").format(batch=name, words=refusal.message)
    return RowRefused(refusal.rule, message, field=f"count-{batch.pk}")
