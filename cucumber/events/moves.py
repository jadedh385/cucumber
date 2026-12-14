"""U1.6 design §4.1: a stage change and a transfer between places.

A transfer is one operation of two `transfer` events (F1): `qty_out` on the
source, `qty_in` on the destination, a new batch at the other place or an
existing open one. One `qty` is written on both sides, so out = in (AC6).
"""

import uuid
from dataclasses import dataclass
from datetime import datetime
from functools import partial

from django.contrib.auth.models import User
from django.db.models import Q, QuerySet
from django.utils import timezone

from cucumber.batches.in_plants import batch_basis
from cucumber.batches.models import Batch, BatchOrigin, BatchStatus
from cucumber.batches.services import START_QTY_MAX, check_estimate
from cucumber.core.refusals import refuse, said
from cucumber.events.models import Event
from cucumber.events.projection import last_count_at
from cucumber.events.services import (
    NewBatch,
    NewEvent,
    Saved,
    lock_parent,
    plants_of,
    save_once,
    write_operation,
)
from cucumber.events.subculture import check_take
from cucumber.events.writing import checked_free_note, lock_batches
from cucumber.ids.issuing import lock_plants
from cucumber.references.fixed import SEED_STAGE, Action, CountUnit, count_words
from cucumber.references.models import Location
from cucumber.references.reading import needs_medium


@dataclass(frozen=True)
class Move:
    """What the Transfer page collects."""

    qty: int  # in the source's unit
    destination_id: int | None  # None = a new batch at the other location
    stage_code: str | None  # the new batch's; never written for an existing one
    media_code: str | None  # the new batch's, Lab only (F3)
    qty_in: int | None = None  # in, when the unit changes (U5.8b F2)
    count_unit: str | None = None  # a new batch's; None = the source's (U5.8b F3)
    container_type_code: str | None = None  # a new batch's; None = the source's
    plants_per_vessel: int | None = None  # a new vessel batch's, from plants
    note: str = ""
    occurred_at: datetime | None = None
    staff_id: int | None = None


# ------------------------------------------------------------- stage change
def stage_change(
    operation_id: uuid.UUID,
    recorded_by: User,
    batch_id: int,
    stage_code: str | None,
    note: str = "",
    occurred_at: datetime | None = None,
    *,
    staff_id: int | None = None,
) -> Saved:
    """Move the whole batch to another stage; no count changes (AC1)."""
    return save_once(
        operation_id,
        recorded_by,
        lambda: write_stage_change(
            operation_id,
            recorded_by,
            batch_id,
            stage_code,
            note,
            occurred_at,
            staff_id=staff_id,
        ),
    )


def write_stage_change(
    operation_id: uuid.UUID,
    recorded_by: User,
    batch_id: int,
    stage_code: str | None,
    note: str = "",
    occurred_at: datetime | None = None,
    *,
    staff_id: int | None = None,
) -> Saved:
    """The writes of `stage_change`, inside its transaction (review A-S2)."""

    def entries() -> list[NewEvent]:
        tidy = check_stage_change(lock_parent(batch_id), stage_code, note)
        return [
            NewEvent(
                Action.STAGE_CHANGE,
                batch_id=batch_id,
                stage_to=stage_code,
                note=tidy,
                occurred_at=occurred_at,
                staff_id=staff_id,
            )
        ]

    # `check_picked` then refuses a stage that is unknown or switched off (AC2).
    return write_operation(operation_id, recorded_by, entries)


def check_stage_change(batch: Batch, stage_code: str | None, note: str) -> str:
    """Every rule of §4.1 in order; the tidied note."""
    check_source(batch)
    if batch.stage_id == SEED_STAGE:
        raise refuse("batch_seed_stage_fixed")  # the trigger's words, said first
    if not stage_code:
        raise refuse("stage_change_needs_stage")
    if stage_code == SEED_STAGE:
        raise refuse("stage_change_not_seed")
    if stage_code == batch.stage_id:
        raise said("stage_change_same", stage=stage_code)
    return checked_free_note(note)


def check_source(batch: Batch) -> None:
    if batch.status != BatchStatus.OPEN:
        raise refuse("batch_not_open")
    if batch.quarantined:
        raise refuse("batch_quarantined")


# ------------------------------------------------------------------ transfer
def transfer(
    operation_id: uuid.UUID, recorded_by: User, batch_id: int, move: Move
) -> Saved:
    """Move `move.qty` units to the other place: both sides, or none (AC15)."""
    return save_once(
        operation_id,
        recorded_by,
        lambda: write_transfer(operation_id, recorded_by, batch_id, move),
    )


def write_transfer(
    operation_id: uuid.UUID, recorded_by: User, batch_id: int, move: Move
) -> Saved:
    """The writes of `transfer`, inside its transaction; the preview calls it."""

    def entries() -> list[NewEvent]:
        ids = moved_batches(batch_id, move)
        # Unlocked read: an unknown id is skipped here, refused by lock_batches.
        plants = plants_of(ids)
        if len(plants) > 1:
            raise refuse("transfer_other_plant")  # before any lock (F2, D-H2)
        lock_plants(plants)
        # Every batch in one ascending call, after the plant (F2, A-H1).
        locked = lock_batches(ids)
        source = locked[batch_id]
        destination = locked.get(move.destination_id) if move.destination_id else None
        note = check_transfer(source, destination, move)
        return transfer_events(source, destination, move, note)

    return write_operation(operation_id, recorded_by, entries)


def moved_batches(batch_id: int, move: Move) -> set[int]:
    """The source, and an existing destination when there is one."""
    if move.destination_id is None:
        return {batch_id}
    return {batch_id, move.destination_id}


def check_transfer(source: Batch, destination: Batch | None, move: Move) -> str:
    """Every rule of §4.1 under the locks; the tidied note.

    The destination's rules come before the count's, so a date before an
    existing batch's entries is named as such, not as "Only 0 left" (F11).
    """
    check_source(source)
    if not 1 <= move.qty <= START_QTY_MAX:
        raise said("log_qty_range", least=1)
    # The unit first: a seed lot's new batch returns early in check_new_batch.
    unit = incoming_unit(source, destination, move)
    check_unit(source, unit)
    check_unit_fields(source, destination, move, unit)
    if destination is not None:
        check_destination(source, destination, move.occurred_at)
    else:
        check_new_batch(source, move)
    check_take(source, move.qty, move.occurred_at)  # now and at its date (AC7)
    return checked_free_note(move.note)


def check_destination(
    source: Batch, destination: Batch, occurred_at: datetime | None
) -> None:
    """An existing batch may take the units (AC8, AC9, F8, F11)."""
    if destination.pk == source.pk:
        raise refuse("transfer_same_batch")
    if destination.status != BatchStatus.OPEN:
        raise refuse("batch_not_open")
    if destination.quarantined:
        raise refuse("transfer_destination_quarantined")
    if destination.plant_id != source.plant_id:
        raise refuse("transfer_other_plant")
    if destination.location_id != other_location(source):
        raise refuse("transfer_same_place")
    if (destination.stage_id == SEED_STAGE) != (source.stage_id == SEED_STAGE):
        raise refuse("transfer_seed_lot")
    if occurred_at is not None and occurred_at < settled_since(destination):
        raise refuse("transfer_before_destination")


def settled_since(batch: Batch) -> datetime:
    """The date of the batch's latest effective Count, else its first entry."""
    events = Event.objects.effective_events(batch.pk)
    counted = last_count_at(events)
    if counted is not None:
        return counted
    return events[0].occurred_at if events else timezone.now()


def unit_words(unit: str) -> str:
    """`vessels`, `plants`, `seeds`, `mg`: the unit's plural, without a number."""
    return count_words(unit, 2).removeprefix("2 ")


def may_change_unit(source: Batch) -> bool:
    """A plant batch, or a vessel batch outside S0: its units may cross (U5.8b F1)."""
    return source.count_unit == CountUnit.PLANT or (
        source.count_unit == CountUnit.VESSEL and source.stage_id != SEED_STAGE
    )


def accepts_unit(source: Batch, unit: str) -> bool:
    """Units of `source` may go into a batch counting `unit` (U5.8b F1)."""
    return unit == source.count_unit or (
        unit in (CountUnit.PLANT, CountUnit.VESSEL) and may_change_unit(source)
    )


def per_vessel(source: Batch) -> int:
    """The plants a vessel of `source` counts as: the prefill's factor (U5.8b F2)."""
    return batch_basis(source).per


def incoming_unit(source: Batch, destination: Batch | None, move: Move) -> str:
    """The unit the batch taking the units counts."""
    if destination is not None:
        return destination.count_unit
    return move.count_unit or source.count_unit


def check_unit(source: Batch, unit: str) -> None:
    if not accepts_unit(source, unit):
        raise said(
            "transfer_other_unit",
            theirs=unit_words(unit),
            ours=unit_words(source.count_unit),
        )


def check_unit_fields(
    source: Batch, destination: Batch | None, move: Move, unit: str
) -> None:
    """The in-number and a new batch's own unit, container and number (U5.8b F2, F3).

    They belong only to a move that changes unit; a new batch's last three
    never go to an existing destination.
    """
    new_batch_fields = (
        move.count_unit,
        move.container_type_code,
        move.plants_per_vessel,
    )
    if unit == source.count_unit:
        if move.qty_in is not None or any(f is not None for f in new_batch_fields):
            raise refuse("transfer_unit_fields_unused")
        return
    if destination is not None and any(f is not None for f in new_batch_fields):
        raise refuse("transfer_unit_fields_unused")
    if move.qty_in is None or not 1 <= move.qty_in <= START_QTY_MAX:
        raise said("log_qty_range", least=1)
    if destination is None:
        check_estimate(unit, move.plants_per_vessel)


def check_new_batch(source: Batch, move: Move) -> None:
    """A new batch's stage and medium (AC10, Q1 a, F3, F4)."""
    if source.stage_id == SEED_STAGE:
        return  # carries S0; nothing to pick (review A-N3)
    if not move.stage_code:
        raise refuse("transfer_needs_stage")
    if move.stage_code == SEED_STAGE:
        raise refuse("transfer_seed_lot")
    if needs_medium(other_location(source), move.stage_code) and not move.media_code:
        raise refuse("batch_needs_medium")


def transfer_events(
    source: Batch, destination: Batch | None, move: Move, note: str
) -> list[NewEvent]:
    """Out of the source, then into the destination: every batch fact from the
    locked rows, never the POST (review Sec-M2)."""
    event = partial(
        NewEvent,
        Action.TRANSFER,
        note=note,
        occurred_at=move.occurred_at,
        staff_id=move.staff_id,
    )
    qty_in = move.qty_in if move.qty_in is not None else move.qty
    out = event(batch_id=source.pk, qty_out=move.qty)
    if destination is not None:
        # The units take the destination's stage (spec Q4): no stage, no medium.
        return [out, event(batch_id=destination.pk, qty_in=qty_in)]
    location = other_location(source)
    unit = move.count_unit or source.count_unit
    changes_unit = unit != source.count_unit
    new = NewBatch(
        plant_id=source.plant_id,
        origin=BatchOrigin.TRANSFER,
        location_code=location,
        count_unit=unit,
        container_type_code=move.container_type_code or source.container_type_id,
        plants_per_vessel=(
            move.plants_per_vessel if changes_unit else source.plants_per_vessel
        ),
        parent_batch_id=source.pk,
    )
    is_seed_lot = source.stage_id == SEED_STAGE
    return [
        out,
        event(
            new_batch=new,
            qty_in=qty_in,
            stage_to=SEED_STAGE if is_seed_lot else move.stage_code,
            media_code=(
                move.media_code
                if location == Location.LAB and not is_seed_lot
                else None
            ),
        ),
    ]


# ------------------------------------------------------------- the choices
def other_location(source: Batch) -> str:
    """Lab ↔ Nursery."""
    return Location.NURSERY if source.location_id == Location.LAB else Location.LAB


def destinations(source: Batch) -> QuerySet[Batch]:
    """The existing batches `check_destination` accepts, for the page (F8).

    The date rule (F11) needs the entry's date, so the service alone checks it.
    """
    same_lot = {"stage_id": SEED_STAGE} if source.stage_id == SEED_STAGE else {}
    units = Q(count_unit=source.count_unit)
    if may_change_unit(source):  # the other of plants / vessels; S0 is cut below
        units = Q(count_unit__in=[CountUnit.PLANT, CountUnit.VESSEL])
    batches = Batch.objects.filter(
        units,
        plant_id=source.plant_id,
        status=BatchStatus.OPEN,
        quarantined=False,
        location_id=other_location(source),
        **same_lot,
    ).exclude(pk=source.pk)
    if not same_lot:
        batches = batches.exclude(stage_id=SEED_STAGE)
    return batches.select_related("plant", "stage").order_by("plant_seq")
