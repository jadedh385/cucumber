"""Rules for the events app. Views call these; they never hold rules themselves.

The event core every action service shares (U0.2 design §3.1, §3.3). Each
save is one transaction: the `operations` row first (a resent form stops
there, "Already saved"), then the affected batches locked in ascending `id`
order (`FOR NO KEY UPDATE`, design §3.4), then the events, then each
batch's projection recalculated from its effective events. Any refusal,
from the database or a service guard, raises `Refused` with the rule's
design §7.1 name, and nothing is written.
"""

import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from django.contrib.auth.models import User
from django.utils import timezone

from cucumber.accounts.permissions import Permission, require
from cucumber.accounts.services import active_workers
from cucumber.batches.models import Batch, BatchOrigin, BatchStatus
from cucumber.core.audit import audited
from cucumber.core.refusals import Refused, database_refusals, refuse, said
from cucumber.events.models import Action, Event
from cucumber.events.permissions import (
    check_actions,
    check_correction,
    check_resend,
    check_work_for,
)
from cucumber.events.permissions import (
    check_void as check_void_allowed,
)
from cucumber.events.projection import Effective, count_differences
from cucumber.events.reviews import review_admin_entry, review_fixed_originals
from cucumber.events.writing import (
    check_counts_follow_start,
    check_reason,
    checked_free_note,
    insert_event,
    lock_batches,
    refresh_all,
    start_operation,
)
from cucumber.ids.issuing import lock_plants, plant_seqs
from cucumber.plants.lifecycle import check_reopen, take_new_batches
from cucumber.references.fixed import count_words
from cucumber.references.lists import ListName
from cucumber.references.reading import check_active

# The rule a resent form meets: its `operation_id` is already saved (§3.3).
ALREADY_SAVED = "operations_pkey"
# Q8: units move between two batches, so a quantity fix is made on both sides.
PAIRED_ACTIONS = (Action.SPLIT, Action.TRANSFER, Action.QUARANTINE)


@dataclass(frozen=True)
class NewBatch:
    """A batch the operation creates; its first event is the entry naming it."""

    plant_id: int
    origin: str
    location_code: str
    count_unit: str
    container_type_code: str
    plants_per_vessel: int | None = None
    parent_batch_id: int | None = None


@dataclass(frozen=True)
class NewEvent:
    """One event of an operation, on an existing batch or on a `NewBatch`.

    Each entry with a `new_batch` makes its own batch. `occurred_at`
    defaults to now; `staff_id` (who did the work) defaults to the person
    saving it.
    """

    action: str
    batch_id: int | None = None
    new_batch: NewBatch | None = None
    qty_in: int = 0
    qty_out: int = 0
    counted_qty: int | None = None
    media_code: str | None = None
    stage_to: str | None = None
    reason_code: str | None = None
    occurred_at: datetime | None = None
    staff_id: int | None = None
    note: str = ""
    sale_channel: str | None = None  # a sale only (U1.4a)
    order_id: str | None = None


# Builds an operation's entries once its batches are locked (see `split`).
EntriesFor = Callable[[], Sequence[NewEvent]]


@dataclass(frozen=True)
class Saved:
    """What a save wrote: its operation, events and new batches, in entry order.

    `already_saved` is True when the same `operation_id` came again (a double
    tap or a resend): nothing new was written and this is the original result.
    """

    operation_id: uuid.UUID
    event_ids: tuple[int, ...]
    batch_ids: tuple[int, ...] = ()
    already_saved: bool = False


# The Correction reason for each value a Correction can restate.
CORRECTION_REASON_OF = {
    "qty_in": "correction_wrong_quantity",
    "qty_out": "correction_wrong_quantity",
    "counted_qty": "correction_wrong_quantity",
    "media_code": "correction_wrong_media_code",
    "stage_to": "correction_wrong_stage",
    "occurred_at": "correction_wrong_date",
}
OTHER_CORRECTION_REASON = "correction_other"


@dataclass(frozen=True)
class Restated:
    """The values a Correction changes; `None` keeps the value as it is now."""

    qty_in: int | None = None
    qty_out: int | None = None
    counted_qty: int | None = None
    media_code: str | None = None
    stage_to: str | None = None
    occurred_at: datetime | None = None

    @property
    def moves_units(self) -> bool:
        return self.qty_in is not None or self.qty_out is not None

    @property
    def reason_code(self) -> str:
        """The reason for what changed: its own for one thing, else Other."""
        named = {
            reason
            for field, reason in CORRECTION_REASON_OF.items()
            if getattr(self, field) is not None
        }
        return named.pop() if len(named) == 1 else OTHER_CORRECTION_REASON


# ------------------------------------------------------- saving an operation


def save_operation(
    operation_id: uuid.UUID,
    recorded_by: User,
    entries: Sequence[NewEvent] | EntriesFor,
    *,
    picked: bool = True,
) -> Saved:
    """Save one user action: all its events, or none (design §3.3).

    `entries` may be a function that builds them after the operation row is
    written, when they depend on a batch read under its lock (see `split`).
    `picked=False` when every list code in them is carried, not picked (a
    split; U0.9 design §3.4), so a switched-off one isn't refused.
    """
    return save_once(
        operation_id,
        recorded_by,
        lambda: write_operation(operation_id, recorded_by, entries, picked=picked),
    )


def save_once(
    operation_id: uuid.UUID, recorded_by: User, write: Callable[[], Saved]
) -> Saved:
    """Run `write` in one transaction. A resent `operation_id` writes nothing
    and gets the original result instead (§3.3), but only if `recorded_by`
    saved it first (U0.6 design §4.3: `operation_saved_by_other`).

    The new batches it makes are audit rows by `recorded_by` (U0.7 §3.3).
    """
    try:
        with database_refusals(), audited(recorded_by):
            return write()
    except Refused as refusal:
        if refusal.rule != ALREADY_SAVED:
            raise
    check_resend(operation_id, recorded_by.pk)
    return original_result(operation_id)


def write_operation(
    operation_id: uuid.UUID,
    recorded_by: User,
    entries: Sequence[NewEvent] | EntriesFor,
    *,
    picked: bool = True,
) -> Saved:
    """The writes of `save_operation`, inside its transaction."""
    # Every action's row has the same roles, so this first check also keeps
    # a resend by someone switched off or without a role from "Already saved".
    standing = require(recorded_by, Permission.LOG_WORK)
    start_operation(operation_id, recorded_by)
    entries = entries() if callable(entries) else entries
    # After start_operation, so a resend still gets "Already saved" (U0.9 H1).
    if picked:
        check_picked(entries)
    check_actions(standing, [entry.action for entry in entries])
    check_work_for(standing, [entry.staff_id for entry in entries])
    plant_ids = {entry.new_batch.plant_id for entry in entries if entry.new_batch}
    next_seq = lock_plants(plant_ids)
    take_new_batches(recorded_by, plant_ids)
    locked = lock_batches(
        {entry.batch_id for entry in entries if entry.batch_id is not None}
    )
    for entry in entries:
        check_entry(entry, locked)
    check_staff(entries)
    made = make_batches(operation_id, recorded_by, entries, next_seq)
    now = timezone.now()
    event_ids = [
        insert_event(
            operation_id,
            recorded_by,
            batch_id,
            entry.action,
            entry.occurred_at or now,
            **event_values(entry, recorded_by),
        )
        for entry, batch_id in zip(entries, batch_ids(entries, made), strict=True)
    ]
    refresh_all([*locked.values(), *made.values()])
    review_admin_entry(recorded_by, event_ids)
    return Saved(operation_id, tuple(event_ids), tuple(b.pk for b in made.values()))


def make_batches(
    operation_id: uuid.UUID,
    recorded_by: User,
    entries: Sequence[NewEvent],
    next_seq: dict[int, int],
) -> dict[int, Batch]:
    """Insert each new batch, keyed by its entry's position, in entry order.

    The plants are locked already; `plant_seqs` numbers the batches.
    """
    new_at = [
        (position, entry.new_batch, entry.stage_to)
        for position, entry in enumerate(entries)
        if entry.new_batch is not None
    ]
    seqs = plant_seqs(next_seq, [new.plant_id for _, new, _ in new_at])
    return {
        position: make_batch(operation_id, recorded_by, new, seq, stage_to)
        for (position, new, stage_to), seq in zip(new_at, seqs, strict=True)
    }


def batch_ids(entries: Sequence[NewEvent], made: dict[int, Batch]) -> list[int]:
    """Each entry's batch: the one it made, or the existing one it names."""
    ids = []
    for position, entry in enumerate(entries):
        if position in made:
            ids.append(made[position].pk)
        elif entry.batch_id is not None:
            ids.append(entry.batch_id)
    return ids


def check_entry(entry: NewEvent, locked: dict[int, Batch]) -> None:
    """Service guards on one entry, under the batch locks (design §3, Q7).

    Each entry is checked against its batch as it was before this operation,
    so Close must be its own operation, not follow a loss to 0 in the same one.
    """
    if entry.batch_id is None and entry.new_batch is None:
        raise refuse("event_needs_batch")
    if entry.batch_id is not None and entry.new_batch is not None:
        raise refuse("event_one_batch")
    if entry.batch_id is not None:
        batch = locked[entry.batch_id]
        if batch.status != BatchStatus.OPEN:
            raise refuse("batch_not_open")
        if entry.action == Action.CLOSE and batch.live_count != 0:
            raise said(
                "batch_still_has",
                count=count_words(batch.count_unit, batch.live_count),
            )
    if entry.action == Action.SPLIT and not entry.note.strip():
        raise refuse("split_needs_note")
    check_reason(entry.action, entry.reason_code)


def check_picked(entries: Sequence[NewEvent]) -> None:
    """Every medium, stage and new-batch location a person picked is on its list
    and active (U0.9 design §3.4, AC13). Not called for a split's carried values."""
    picks: dict[ListName, set[str | None]] = {
        ListName.MEDIA_CODES: {entry.media_code for entry in entries},
        ListName.STAGES: {entry.stage_to for entry in entries},
        ListName.LOCATIONS: {
            entry.new_batch.location_code for entry in entries if entry.new_batch
        },
        ListName.CONTAINER_TYPES: {
            entry.new_batch.container_type_code for entry in entries if entry.new_batch
        },
        ListName.SALE_CHANNELS: {entry.sale_channel for entry in entries},
    }
    for name, codes in picks.items():
        check_codes(name, codes)


def check_changed(current: Effective, changes: Restated) -> None:
    """A Correction's medium or stage that differs from the event's current
    effective value is on its list and active; restated values aren't checked
    (U0.9 design §3.4, AC13)."""
    picks = {
        ListName.MEDIA_CODES: (changes.media_code, current.media_code),
        ListName.STAGES: (changes.stage_to, current.stage_to),
    }
    for name, (new, now) in picks.items():
        if new != now:
            check_codes(name, {new})


def check_codes(name: ListName, codes: set[str | None]) -> None:
    """`check_active` on the codes given; `None` (not set) isn't one."""
    given = [code for code in codes if code is not None]
    if given:
        check_active(name, *given)


def check_staff(entries: Sequence[NewEvent]) -> None:
    """Who did the work must be active and hold a role that may log work.

    (U0.2b G4 security H2; U0.6 §4.2.) Whether the person saving may enter
    work for them is N7, checked by `check_work_for`.
    """
    staff_ids = {entry.staff_id for entry in entries if entry.staff_id is not None}
    if staff_ids - active_workers(staff_ids):
        raise refuse("staff_not_active")


def make_batch(
    operation_id: uuid.UUID,
    recorded_by: User,
    new: NewBatch,
    plant_seq: int,
    stage_code: str | None,
) -> Batch:
    """Insert a new batch at its starting stage (a Lab batch needs one at once)."""
    return Batch.objects.create(
        plant_id=new.plant_id,
        plant_seq=plant_seq,
        parent_batch_id=new.parent_batch_id,
        origin=new.origin,
        created_operation_id=operation_id,
        location_id=new.location_code,
        count_unit=new.count_unit,
        container_type_id=new.container_type_code,
        plants_per_vessel=new.plants_per_vessel,
        stage_id=stage_code,
        quarantined=new.origin == BatchOrigin.QUARANTINE,
        status=BatchStatus.OPEN,
        live_count=0,
        created_by=recorded_by,
    )


def event_values(entry: NewEvent, recorded_by: User) -> dict[str, Any]:
    """The entry's columns, besides the operation, batch, action and date."""
    return {
        "qty_in": entry.qty_in,
        "qty_out": entry.qty_out,
        "counted_qty": entry.counted_qty,
        "media_code_id": entry.media_code,
        "stage_to_id": entry.stage_to,
        "reason_id": entry.reason_code,
        "sale_channel_id": entry.sale_channel,
        "order_id": entry.order_id,
        "staff_id": recorded_by.pk if entry.staff_id is None else entry.staff_id,
        "note": entry.note,
    }


def original_result(operation_id: uuid.UUID) -> Saved:
    """What the first save of `operation_id` wrote (a resend; issue #4)."""
    events = Event.objects.filter(operation_id=operation_id).order_by("id")
    batches = Batch.objects.filter(created_operation_id=operation_id).order_by("id")
    return Saved(
        operation_id,
        tuple(events.values_list("id", flat=True)),
        tuple(batches.values_list("id", flat=True)),
        already_saved=True,
    )


# ------------------------------------------------------------- Split, Close


def split(
    operation_id: uuid.UUID,
    recorded_by: User,
    batch_id: int,
    qty: int,
    note: str,
    occurred_at: datetime | None = None,
    *,
    staff_id: int | None = None,
) -> Saved:
    """Move `qty` units into a new child batch, with a note saying why (Q7).

    The child has origin `split`, the parent's location and stage, read under
    the parent's lock so a change saving at the same moment isn't lost. Both
    events share the operation.
    """
    if qty < 1:
        raise refuse("split_qty_positive")

    def entries() -> list[NewEvent]:
        parent = lock_parent(batch_id)
        tidy = check_split(parent, qty, note)
        return split_entries(parent, qty, tidy, occurred_at, staff_id)

    # The child's location and stage are the parent's: carried, not picked.
    return save_operation(operation_id, recorded_by, entries, picked=False)


def check_split(parent: Batch, qty: int, note: str) -> str:
    """The split's guards under the parent's lock; the note, tidied (§4.3)."""
    tidy = checked_free_note(note)
    if parent.status != BatchStatus.OPEN:
        raise refuse("batch_not_open")
    if qty > parent.live_count:
        raise said("split_more_than_left", n=parent.live_count)
    return tidy


def lock_parent(batch_id: int) -> Batch:
    """Lock a batch and its plant, plant first (design §3.4); the batch as locked."""
    plant_id = (
        Batch.objects.filter(pk=batch_id).values_list("plant_id", flat=True).first()
    )
    if plant_id is None:
        raise refuse("batch_not_found")
    lock_plants({plant_id})
    return lock_batches({batch_id})[batch_id]


def split_entries(
    parent: Batch,
    qty: int,
    note: str,
    occurred_at: datetime | None,
    staff_id: int | None = None,
) -> list[NewEvent]:
    """The split's two events: units out of `parent`, and into a new child."""
    child = NewBatch(
        plant_id=parent.plant_id,
        origin=BatchOrigin.SPLIT,
        location_code=parent.location_id,
        count_unit=parent.count_unit,
        container_type_code=parent.container_type_id,
        plants_per_vessel=parent.plants_per_vessel,
        parent_batch_id=parent.pk,
    )
    return [
        NewEvent(
            Action.SPLIT,
            batch_id=parent.pk,
            qty_out=qty,
            note=note,
            occurred_at=occurred_at,
            staff_id=staff_id,
        ),
        NewEvent(
            Action.INTAKE,
            new_batch=child,
            qty_in=qty,
            stage_to=parent.stage_id,
            occurred_at=occurred_at,
            staff_id=staff_id,
        ),
    ]


def close(
    operation_id: uuid.UUID,
    recorded_by: User,
    batch_id: int,
    occurred_at: datetime | None = None,
    *,
    staff_id: int | None = None,
) -> Saved:
    """Close a batch at 0 with a `close` event (Q7)."""
    entry = NewEvent(
        Action.CLOSE, batch_id=batch_id, occurred_at=occurred_at, staff_id=staff_id
    )
    return save_operation(operation_id, recorded_by, [entry])


# ---------------------------------------------------------------------- Void


def void(
    recorded_by: User,
    event_id: int,
    reason_code: str | None,
    note: str = "",
    *,
    operation_id: uuid.UUID | None = None,
) -> Saved:
    """Void an event and every other event of its operation (Q8, design §3.1).

    One Void row per event, all in a new operation. Batches the operation
    created become `voided`. Refused if any of those batches has a later
    event; the refusal lists them. Pass the form's `operation_id` so a resend
    is "Already saved".
    """
    operation_id = operation_id or uuid.uuid4()
    return save_once(
        operation_id,
        recorded_by,
        lambda: write_void(operation_id, recorded_by, event_id, reason_code, note),
    )


def write_void(
    operation_id: uuid.UUID,
    recorded_by: User,
    event_id: int,
    reason_code: str | None,
    note: str,
) -> Saved:
    """The writes of `void`, inside its transaction."""
    standing = require(recorded_by, Permission.UNDO_OWN)
    start_operation(operation_id, recorded_by)
    target = find_event(event_id)
    if target.action == Action.VOID:
        raise refuse("void_of_void")
    voided_operation = target.operation_id
    originals = list(Event.objects.filter(operation_id=voided_operation).order_by("id"))
    # The Void tree, before any batch lock: a refused Undo locks nothing.
    check_void_allowed(standing, originals)
    made_ids = set(
        Batch.objects.filter(created_operation_id=voided_operation).values_list(
            "id", flat=True
        )
    )
    batch_ids = {event.batch_id for event in originals} | made_ids
    # Plant, then batch, as everywhere (§4.5); a reopen needs a held plant.
    lock_plants(plants_of(batch_ids))
    reopened = {event.batch_id for event in originals if event.action == Action.CLOSE}
    check_reopen(plants_of(reopened))
    locked = lock_batches(batch_ids)
    check_void(originals, locked, made_ids)
    check_reason(Action.VOID, reason_code)
    note = checked_free_note(note)
    now = timezone.now()
    void_ids = [
        insert_event(
            operation_id,
            recorded_by,
            original.batch_id,
            Action.VOID,
            now,
            voids_event_id=original.pk,
            reason_id=reason_code,
            staff_id=recorded_by.pk,
            note=note,
        )
        for original in originals
    ]
    refresh_all(locked.values(), voided_ids=made_ids, voided_at=now)
    review_fixed_originals(recorded_by, originals)
    review_admin_entry(recorded_by, void_ids)
    return Saved(operation_id, tuple(void_ids))


def plants_of(batch_ids: set[int]) -> set[int]:
    """The plants these batches belong to."""
    return set(
        Batch.objects.filter(pk__in=batch_ids).values_list("plant_id", flat=True)
    )


def check_void(
    originals: list[Event], locked: dict[int, Batch], made_ids: set[int]
) -> None:
    """Service guards on an operation-wide void, under the batch locks (Q7, Q8)."""
    if Event.objects.filter(voids_event__in=originals).exists():
        raise refuse("event_void_once")
    operation_ids = {event.operation_id for event in originals}
    later = list(
        Event.objects.filter(batch_id__in=made_ids, voided_by__isnull=True)
        .exclude(operation_id__in=operation_ids)
        .exclude(action__in=[Action.VOID, Action.CORRECTION])
        .order_by("id")
        .values_list("id", flat=True)
    )
    if later:
        raise refuse("void_has_later_events", later)
    for event in originals:
        status = locked[event.batch_id].status
        reopens = status == BatchStatus.CLOSED and event.action == Action.CLOSE
        if status != BatchStatus.OPEN and not reopens:
            raise refuse("batch_not_open")


# ---------------------------------------------------------------- Correction


def correct(
    recorded_by: User,
    event_id: int,
    reason_code: str,
    *,
    qty_in: int | None = None,
    qty_out: int | None = None,
    counted_qty: int | None = None,
    media_code: str | None = None,
    stage_to: str | None = None,
    occurred_at: datetime | None = None,
    note: str = "",
    operation_id: uuid.UUID | None = None,
) -> Saved:
    """Restate an event's values; `None` keeps the value as it is now.

    A value can't be cleared back to empty: that is a Void plus a new event.
    A Correction that doesn't restate the date keeps the original's (M1).
    For a `split`, `transfer` or `quarantine`, a quantity correction is
    written on both sides in one operation (Q8). Pass the form's
    `operation_id` so a resend is "Already saved".
    """
    operation_id = operation_id or uuid.uuid4()
    changes = Restated(qty_in, qty_out, counted_qty, media_code, stage_to, occurred_at)
    return save_once(
        operation_id,
        recorded_by,
        lambda: write_correction(
            operation_id, recorded_by, event_id, reason_code, changes, note
        ),
    )


def write_correction(
    operation_id: uuid.UUID,
    recorded_by: User,
    event_id: int,
    reason_code: str,
    changes: Restated,
    note: str,
) -> Saved:
    """The writes of `correct`, inside its transaction."""
    standing = require(recorded_by, Permission.VOID_OR_CORRECT)
    start_operation(operation_id, recorded_by)
    target = find_event(event_id)
    if target.action in (Action.VOID, Action.CORRECTION):
        raise refuse("event_not_correctable")
    fixes = corrections_for(target, changes)
    originals = [original for original, _ in fixes]
    check_correction(standing, originals)
    locked = lock_with_plants({original.batch_id for original in originals})
    if any(batch.status != BatchStatus.OPEN for batch in locked.values()):
        raise refuse("batch_not_open")
    if Event.objects.filter(voids_event__in=originals).exists():
        raise refuse("event_not_correctable")
    check_reason(Action.CORRECTION, reason_code)
    note = checked_free_note(note)
    rows = [
        (original, checked_values(original, restated)) for original, restated in fixes
    ]
    if all(values == unchanged_values(original) for original, values in rows):
        raise refuse("correction_no_change")
    fix_ids = [
        insert_event(
            operation_id,
            recorded_by,
            original.batch_id,
            Action.CORRECTION,
            **values,
            corrects_event_id=original.pk,
            reason_id=reason_code,
            staff_id=recorded_by.pk,
            note=note,
        )
        for original, values in rows
    ]
    if changes.occurred_at is not None:
        check_counts_follow_start(locked)
    refresh_all(locked.values())
    review_fixed_originals(recorded_by, originals)
    review_admin_entry(recorded_by, fix_ids)
    return Saved(operation_id, tuple(fix_ids))


def lock_with_plants(batch_ids: set[int]) -> dict[int, Batch]:
    """Plant, then batch (§4.5): a release reads the ledger under the plant lock."""
    lock_plants(plants_of(batch_ids))
    return lock_batches(batch_ids)


def corrections_for(target: Event, changes: Restated) -> list[tuple[Event, Restated]]:
    """Each event to correct, with what changes on it.

    A quantity or date fix of a split, transfer or quarantine is paired: the
    other side gets the same quantity and date, so out still equals in and
    both sides happened together (Q8, U1.4b F4).
    """
    if not changes.moves_units and changes.occurred_at is None:
        return [(target, changes)]
    sides = list(Event.objects.filter(operation_id=target.operation_id).order_by("id"))
    is_paired = len(sides) == 2 and any(s.action in PAIRED_ACTIONS for s in sides)
    if not is_paired:
        return [(target, changes)]
    if changes.moves_units and changes_unit_across(sides):
        raise refuse("transfer_fix_across_units")  # one number can't fit both units
    qty = changes.qty_out if changes.qty_out is not None else changes.qty_in
    return [
        (side, changes if side.pk == target.pk else same_values(side, qty, changes))
        for side in sides
    ]


def changes_unit_across(sides: list[Event]) -> bool:
    """The batches of a paired operation count different units (U5.8b F4)."""
    units = Batch.objects.filter(pk__in=[s.batch_id for s in sides])
    return units.values("count_unit").distinct().count() > 1


def same_values(side: Event, qty: int | None, changes: Restated) -> Restated:
    """The other side of a paired fix: `qty` in its own direction, and the date."""
    if side.qty_out > 0:
        return Restated(qty_out=qty, occurred_at=changes.occurred_at)
    return Restated(qty_in=qty, occurred_at=changes.occurred_at)


def find_event(event_id: int) -> Event:
    event = Event.objects.filter(pk=event_id).first()
    if event is None:
        raise refuse("event_not_found")
    return event


def units_direction(qty_in: int, qty_out: int) -> str:
    """Which way an event moves units: "in", "out" or "none"."""
    if qty_in > 0:
        return "in"
    if qty_out > 0:
        return "out"
    return "none"


def check_keeps_shape(current: Effective, values: dict[str, Any]) -> None:
    """A correction can't change what the event is (design §3.1; G4 security H3).

    Its units go the same way as the original's, and it can't add a stage or
    a count the original didn't have.
    """
    before = units_direction(current.qty_in, current.qty_out)
    after = units_direction(values["qty_in"], values["qty_out"])
    adds_stage = current.stage_to is None and values["stage_to_id"] is not None
    adds_count = current.counted_qty is None and values["counted_qty"] is not None
    if before != after or adds_stage or adds_count:
        raise refuse("event_correction_keeps_shape")


def checked_values(original: Event, changes: Restated) -> dict[str, Any]:
    """The Correction row's values, refused if they change what the event is
    or pick a switched-off medium or stage."""
    current = current_values(original)
    check_changed(current, changes)
    values = restated_values(current, changes)
    check_keeps_shape(current, values)
    return values


def current_values(original: Event) -> Effective:
    """The original as it counts now: its newest correction applied."""
    effective = Event.objects.effective_events(original.batch_id)
    return next(event for event in effective if event.id == original.pk)


def unchanged_values(original: Event) -> dict[str, Any]:
    """What a Correction row would hold if it restated nothing (U1.4b F10)."""
    return restated_values(current_values(original), Restated())


def restated_values(current: Effective, changes: Restated) -> dict[str, Any]:
    """Every correctable value for the Correction row: changed, or as it is now."""

    def keep(new: Any, now: Any) -> Any:
        return now if new is None else new

    return {
        "occurred_at": keep(changes.occurred_at, current.occurred_at),
        "qty_in": keep(changes.qty_in, current.qty_in),
        "qty_out": keep(changes.qty_out, current.qty_out),
        "counted_qty": keep(changes.counted_qty, current.counted_qty),
        "media_code_id": keep(changes.media_code, current.media_code),
        "stage_to_id": keep(changes.stage_to, current.stage_to),
    }


# -------------------------------------------------------------------- counts


def count_difference(count_event_id: int) -> int:
    """A count's unexplained gain or loss, worked out now (design §3.1)."""
    count = find_event(count_event_id)
    differences = count_differences(Event.objects.effective_events(count.batch_id))
    if count_event_id not in differences:
        raise ValueError(f"Event {count_event_id} is not a count that still counts")
    return differences[count_event_id]
