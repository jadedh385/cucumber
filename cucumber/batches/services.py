"""Rules for the batches app. Views call these; they never hold rules themselves.

U1.3 (design §4.1, §6): start a batch over the event core's `save_operation`,
and the batches that are empty but still open.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime

from django.contrib.auth.models import User
from django.db.models import Max, OuterRef, Subquery

from cucumber.batches.models import Batch, BatchOrigin, BatchStatus
from cucumber.core.refusals import refuse
from cucumber.events.models import Action, Event
from cucumber.events.services import NewBatch, NewEvent, Saved, save_operation
from cucumber.references.fixed import SEED_STAGE, CountUnit
from cucumber.references.models import Location

START_QTY_MAX = 10_000_000  # 10 kg of seed in mg (design §4.1)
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


def check_start(start: Start) -> None:
    """The plain rules, before any write (§4.1); the database checks back them."""
    if not 1 <= start.qty <= START_QTY_MAX:
        raise refuse("start_qty_range")
    if start.count_unit not in CountUnit.values:
        raise refuse("batch_count_unit_valid")
    if start.plants_per_vessel is not None and (
        start.count_unit != CountUnit.VESSEL
        or not 1 <= start.plants_per_vessel <= PLANTS_PER_VESSEL_MAX
    ):
        raise refuse("batch_estimate_vessel_only")
    if start.stage_code == SEED_STAGE and start.count_unit not in (
        CountUnit.MG,
        CountUnit.SEED,
    ):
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
    batch = NewBatch(
        plant_id=plant_id,
        origin=BatchOrigin.INTAKE,
        location_code=start.location_code,
        count_unit=start.count_unit,
        container_type_code=start.container_type_code,
        plants_per_vessel=start.plants_per_vessel,
    )
    intake = NewEvent(
        Action.INTAKE,
        new_batch=batch,
        qty_in=start.qty,
        stage_to=start.stage_code,
        occurred_at=start.occurred_at,
        staff_id=staff_id,
    )
    return save_operation(operation_id, by, [intake])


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
