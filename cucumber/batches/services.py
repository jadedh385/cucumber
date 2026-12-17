"""Rules for the batches app. Views call these; they never hold rules themselves.

U1.3 (design §4.1, §6): start a batch over the event core's `save_operation`,
and the batches that are empty but still open.
"""

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from django.contrib.auth.models import User
from django.db.models import Max, OuterRef, Subquery

from cucumber.batches.models import Batch, BatchOrigin, BatchStatus
from cucumber.core.refusals import refuse
from cucumber.events.models import Action, Event
from cucumber.events.projection import current_medium
from cucumber.events.services import NewBatch, NewEvent, Saved, save_operation
from cucumber.events.writing import checked_free_note
from cucumber.ids.issuing import lock_plants
from cucumber.plants.models import Plant, PlantStatus
from cucumber.references.fixed import SEED_STAGE, CountUnit
from cucumber.references.models import Location
from cucumber.references.reading import needs_medium

START_QTY_MAX = 10_000_000  # a typo guard (design §4.1)
PLANTS_PER_VESSEL_MAX = 10_000  # a typo guard; the column is a 32-bit integer


@dataclass(frozen=True)
class Start:
    """What the Start page asks for (design §4.1, §5.3)."""

    location_code: str
    stage_code: str | None
    count_unit: str
    container_type_code: str
    qty: int
    plants_per_vessel: int | None = None
    occurred_at: datetime | None = None
    media_code: str | None = None  # needed in the Lab before P4 (U1.7 AC17)
    note: str = ""  # the V.2 import's repeat key and history; no page sets it (U1.10a)


def check_estimate(count_unit: str, plants_per_vessel: int | None) -> None:
    """An estimate is for a vessel batch only, 1 to 10 000 (U1.3, U1.11 F6)."""
    if plants_per_vessel is not None and (
        count_unit != CountUnit.VESSEL
        or not 1 <= plants_per_vessel <= PLANTS_PER_VESSEL_MAX
    ):
        raise refuse("batch_estimate_vessel_only")


def check_start(start: Start) -> None:
    """The plain rules, before any write (§4.1); the database checks back them."""
    if not 1 <= start.qty <= START_QTY_MAX:
        raise refuse("start_qty_range")
    if start.count_unit not in CountUnit.values:
        raise refuse("batch_count_unit_valid")
    if start.count_unit == CountUnit.MG:
        raise refuse("batch_count_unit_retired")  # old lots only (U5.10)
    check_estimate(start.count_unit, start.plants_per_vessel)
    # Seeds too small to count are kept in vessels, so a lot may count them.
    if start.stage_code == SEED_STAGE and start.count_unit == CountUnit.PLANT:
        raise refuse("batch_seed_lot_unit")
    if start.location_code == Location.LAB and start.stage_code is None:
        raise refuse("batch_lab_needs_stage")


def start_batch(
    operation_id: uuid.UUID,
    by: User,
    plant_id: int,
    start: Start,
    *,
    staff_id: int | None = None,
) -> Saved:
    """A new `intake` batch for the plant, with its opening Intake (§4.1)."""
    check_start(start)
    note = checked_free_note(start.note)
    batch = NewBatch(
        plant_id=plant_id,
        origin=BatchOrigin.INTAKE,
        location_code=start.location_code,
        count_unit=start.count_unit,
        container_type_code=start.container_type_code,
        plants_per_vessel=start.plants_per_vessel,
    )
    is_lab = start.location_code == Location.LAB

    def entries() -> list[NewEvent]:
        # After the operation row, so a resend still gets "Already saved" (F16),
        # and under the plant's lock, so the status is the one the save sees.
        lock_plants({plant_id})
        status = Plant.objects.filter(pk=plant_id).values_list("status", flat=True)
        check_start_reads(start, status.first())
        return [
            NewEvent(
                Action.INTAKE,
                new_batch=batch,
                qty_in=start.qty,
                stage_to=start.stage_code,
                media_code=start.media_code if is_lab else None,  # F10
                occurred_at=start.occurred_at,
                staff_id=staff_id,
                note=note,
            )
        ]

    return save_operation(operation_id, by, entries)


def check_start_reads(start: Start, plant_status: str | None) -> None:
    """The Start rules that read the stages or the plant (U1.7 F11, F13)."""
    if needs_medium(start.location_code, start.stage_code) and not start.media_code:
        raise refuse("batch_needs_medium")
    is_blank_nursery = (
        start.location_code == Location.NURSERY and start.stage_code is None
    )
    # Judged as after the save (Q2 a): a Candidate with a source becomes
    # Collection; Retired, Voided and a Candidate with no source can't start
    # a batch at all and are refused in their own words by `take_new_batches`.
    if is_blank_nursery and plant_status == PlantStatus.PORTFOLIO:
        raise refuse("batch_blank_stage_collection_only")


# Their units leave the parent as they are, so with no medium of their own
# they are on the parent's.
ON_PARENTS_MEDIUM = (BatchOrigin.SPLIT, BatchOrigin.QUARANTINE)


def media_of(batches: Iterable[Batch]) -> dict[int, str | None]:
    """Each batch's medium code by batch id, else None; a Split or Quarantine
    batch with none of its own has its parent's, however far up that is.

    Two queries per step up the parents, however many batches are asked for.
    """
    media: dict[int, str | None] = {}
    looking_at = {batch.pk: batch for batch in batches}  # asked id -> batch read
    while looking_at:
        events = Event.objects.effective_events_of(
            {batch.pk for batch in looking_at.values()}
        )
        inheriting: dict[int, int] = {}  # asked id -> parent to read next
        for asked, batch in looking_at.items():
            media[asked] = current_medium(events.get(batch.pk, []))
            parent = batch.parent_batch_id
            if not media[asked] and batch.origin in ON_PARENTS_MEDIUM and parent:
                inheriting[asked] = parent
        parents = Batch.objects.in_bulk(set(inheriting.values()))
        looking_at = {asked: parents[pk] for asked, pk in inheriting.items()}
    return media


@dataclass(frozen=True)
class EmptyBatch:
    """A row of the empty-but-open list: the batch and when it reached 0."""

    batch: Batch
    reached_zero_at: datetime


def empty_but_open() -> list[EmptyBatch]:
    """Open batches at 0, oldest first by the date they reached 0 (§6).

    "Reached 0" is the `occurred_at` of the batch's latest effective event
    other than a Void or a Correction.
    """
    latest = (
        Event.objects.filter(batch_id=OuterRef("pk"), voided_by__isnull=True)
        .exclude(action__in=[Action.VOID, Action.CORRECTION])
        .values("batch_id")
        .annotate(at=Max("occurred_at"))
        .values("at")
    )
    batches = (
        Batch.objects.filter(status=BatchStatus.OPEN, live_count=0)
        .select_related("plant__genus", "location", "stage")
        .annotate(reached_zero_at=Subquery(latest))
        .order_by("reached_zero_at", "id")
    )
    return [EmptyBatch(batch, batch.reached_zero_at) for batch in batches]
