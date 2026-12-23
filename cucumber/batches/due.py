"""U2.2 design §4.1: which Lab batches are due or overdue for a subculture.

Worked out on each request from the batch row and its effective events;
nothing is stored per batch (F1). Reads only.

Days, not months: `counts.due_on` adds a calendar month for the Collection
count; this adds the stage's days. The two are kept apart on purpose (F4).
"""

import logging
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from django.contrib.auth.models import User

from cucumber.accounts.permissions import Permission, require
from cucumber.batches.models import Batch, BatchOrigin, BatchStatus
from cucumber.events.counts import bangkok_date
from cucumber.events.models import Event
from cucumber.events.projection import Effective, medium_entry
from cucumber.plants.models import PlantStatus
from cucumber.references.fixed import Action
from cucumber.references.models import Location, Stage

logger = logging.getLogger(__name__)

STARTED_BY_SUBCULTURE = BatchOrigin.SUBCULTURE.value  # the words of AC13
STARTED_BY_START = "start"
NO_PLACE = 1 << 30  # a stage with no place in the order sorts last


@dataclass(frozen=True)
class DueRow:
    """One listed batch, read only (F8): U2.7 and U4.2 read these."""

    batch: Batch  # with plant and stage
    started_on: date  # Bangkok date of the clock start
    started_by: str  # "subculture" or "start"
    due_on: date
    days_late: int  # 0 = due today


def listed_batches() -> list[Batch]:
    """Who is listed (F2, AC8–AC11): one query on batch columns, no events."""
    return list(
        Batch.objects.filter(
            status=BatchStatus.OPEN,
            location=Location.LAB,
            quarantined=False,
            live_count__gt=0,
            stage__default_subculture_days__isnull=False,
        )
        .exclude(plant__status__in=(PlantStatus.RETIRED, PlantStatus.VOIDED))
        .select_related("plant", "stage", "parent_batch")
    )


def wants_parent(batch: Batch, events: Mapping[int, Sequence[Effective]]) -> bool:
    """A split or quarantine child has no medium entry of its own (F3)."""
    return batch.parent_batch_id is not None and not medium_entry(
        events.get(batch.pk, [])
    )


def with_ancestors(
    batches: Sequence[Batch], events: Mapping[int, Sequence[Effective]]
) -> tuple[dict[int, Batch], dict[int, Sequence[Effective]]]:
    """The batches and events, plus those of each ancestor a clock must walk to.

    One events query per level; the first level's rows came with the batches.
    """
    found = {batch.pk: batch for batch in batches}
    found |= {b.parent_batch.pk: b.parent_batch for b in batches if b.parent_batch}
    have: dict[int, Sequence[Effective]] = dict(events)
    read = {batch.pk for batch in batches}
    waiting = [batch for batch in batches if wants_parent(batch, have)]
    while waiting:
        ids = {b.parent_batch_id for b in waiting if b.parent_batch_id is not None}
        new = ids - read  # a parent cycle ends here instead of looping
        found |= Batch.objects.in_bulk(new - found.keys())
        have |= Event.objects.effective_events_of(new)
        read |= new
        waiting = [found[pk] for pk in new if wants_parent(found[pk], have)]
    return found, have


def clock_start(
    batch: Batch,
    batches: Mapping[int, Batch],
    events: Mapping[int, Sequence[Effective]],
) -> tuple[datetime, str] | None:
    """When the units got their medium, and how (F3, AC3).

    The batch's own `medium_entry`, else its parent's, up the chain (a split
    or quarantine child still sits on its parent's medium), else its first
    event (an imported batch). None when it has no event at all (F6).
    """
    giver: Batch | None = batch
    seen: set[int] = set()
    while giver is not None and giver.pk not in seen:
        seen.add(giver.pk)
        entry = medium_entry(events.get(giver.pk, []))
        if entry is not None:
            made = giver.origin == BatchOrigin.SUBCULTURE
            by = (
                STARTED_BY_SUBCULTURE
                if made and entry.action == Action.INTAKE
                else STARTED_BY_START
            )
            return entry.occurred_at, by
        giver = batches[giver.parent_batch_id] if giver.parent_batch_id else None
    own = events.get(batch.pk, [])
    return (own[0].occurred_at, STARTED_BY_START) if own else None


def due_row(
    batch: Batch, clock: tuple[datetime, str] | None, today: date
) -> DueRow | None:
    """The row if the batch is due or overdue on `today`, else None (AC1, AC5)."""
    days = batch.stage.default_subculture_days if batch.stage else None
    if days is None:
        return None  # a stage with no days is never alerted (AC2)
    if clock is None:
        logger.warning("Batch %s is open with units and has no events", batch.pk)
        return None
    started, started_by = clock
    start_day = bangkok_date(started)
    due = start_day + timedelta(days=days)
    if today < due:
        return None
    return DueRow(batch, start_day, started_by, due, (today - due).days)


def sort_key(row: DueRow) -> tuple[object, ...]:
    """Overdue first, most days late first, then due today (F12, G0 Q7)."""
    batch = row.batch
    place = batch.stage.sort_order if batch.stage else None
    return (
        -row.days_late,
        place is None,
        NO_PLACE if place is None else place,
        batch.plant.sku_id or "",  # a plant may have no SKU
        batch.plant_id,
        batch.plant_seq,
    )


def rows_on(today: date) -> list[DueRow]:
    """Every due row, sorted. Two queries, plus one per level of parent (F14)."""
    batches = listed_batches()
    events = Event.objects.effective_events_of([batch.pk for batch in batches])
    by_id, have = with_ancestors(batches, events)
    clocks = ((batch, clock_start(batch, by_id, have)) for batch in batches)
    rows = (due_row(batch, clock, today) for batch, clock in clocks)
    return sorted((row for row in rows if row is not None), key=sort_key)


def due_rows(by_user: User, today: date) -> list[DueRow]:
    """The list page's rows (AC13)."""
    require(by_user, Permission.VIEW_PLANTS)
    return rows_on(today)


def counts_of(rows: Collection[DueRow]) -> tuple[int, int]:
    """(overdue, due today) as batches, never units (F13)."""
    due_today = sum(row.days_late == 0 for row in rows)
    return len(rows) - due_today, due_today


def stages_with_days() -> bool:
    """Does any stage have days? Tells "nothing due" from "none set" (M3)."""
    return Stage.objects.filter(default_subculture_days__isnull=False).exists()


def due_counts(today: date) -> tuple[int, int]:
    """The home tile's numbers; the home view gates who sees it (F11)."""
    return counts_of(rows_on(today))
