"""U1.5 design §4.1: a subculture session, a standalone Quarantine, a Release.

A session is up to three operations in one transaction under one resend
guard (F1): the subculture (units used out of the parent, an Intake on each
new child), a Contamination for the units thrown away, and a Quarantine for
the units kept. The two extra operation ids come from the form's one id.

"""

import uuid
from dataclasses import dataclass
from datetime import datetime
from functools import partial

from django.contrib.auth.models import User
from django.db.models import QuerySet

from cucumber.batches.models import Batch, BatchOrigin, BatchStatus
from cucumber.batches.services import START_QTY_MAX, check_estimate
from cucumber.core.audit import Reason, require_reason
from cucumber.core.refusals import refuse, said
from cucumber.events.entries import LogEntry, Outcome, new_event, outcome_of
from cucumber.events.services import (
    NewBatch,
    NewEvent,
    Saved,
    lock_parent,
    save_once,
    save_operation,
    write_operation,
)
from cucumber.events.writing import checked_free_note, checked_session_note
from cucumber.references.fixed import SEED_STAGE, Action, CountUnit, count_words
from cucumber.references.models import Location

MOST_CHILDREN = 20  # spec Q4 (a); a typo guard
CHILD_UNITS = (CountUnit.PLANT, CountUnit.VESSEL)  # F4, Q2


@dataclass(frozen=True)
class Session:
    """What the Subculture page collects."""

    taken: int  # T, in the parent's unit
    children: int  # n
    per_child: int  # c, in the children's unit
    count_unit: str  # the children's
    container_type_code: str
    media_code: str | None
    stage_code: str | None
    thrown: int = 0  # t, contaminated, thrown away
    thrown_reason: str | None = None
    kept: int = 0  # k, contaminated, kept
    plants_per_vessel: int | None = None  # the vessel children's (U5.8b F6)
    note: str = ""
    occurred_at: datetime | None = None
    staff_id: int | None = None

    @property
    def used(self) -> int:
        """u = T − t − k (spec Q3a b)."""
        return self.taken - self.thrown - self.kept


def check_session(parent: Batch, session: Session) -> str:
    """Every rule of design §4.1 under the parent's lock; the tidied note."""
    check_parent(parent)
    check_numbers(session)
    check_take(parent, session.taken, session.occurred_at)  # F2
    check_children(session)
    if session.thrown > 0:
        require_reason(
            Reason(session.thrown_reason) if session.thrown_reason else None,
            Action.CONTAMINATION,
        )
    return checked_session_note(session.note)


def check_parent(parent: Batch) -> None:
    if parent.status != BatchStatus.OPEN:
        raise refuse("batch_not_open")
    if parent.location_id != Location.LAB:
        raise refuse("subculture_lab_only")
    if parent.quarantined:
        raise refuse("batch_quarantined")


def check_numbers(session: Session) -> None:
    for qty, least in (
        (session.taken, 0),  # 0: cuttings (U5.11)
        (session.per_child, 1),
        (session.thrown, 0),
        (session.kept, 0),
    ):
        if not least <= qty <= START_QTY_MAX:
            raise said("log_qty_range", least=least)
    if not 1 <= session.children <= MOST_CHILDREN:
        raise refuse("subculture_children_range")
    if session.taken == 0:
        if session.thrown or session.kept:
            raise refuse("subculture_none_taken")
    elif session.used < 1:
        raise refuse("subculture_none_used")


def check_take(parent: Batch, qty: int, occurred_at: datetime | None) -> Outcome:
    """`qty` units out of `parent` fit now and at `occurred_at` (review S2).

    `outcome_of` uses the action only to tell a Count from a take-out, so a
    Contamination stands in for any take-out.
    """
    if qty > parent.live_count:
        raise said(
            "log_more_than_left",
            n=count_words(parent.count_unit, parent.live_count),
        )
    return outcome_of(
        parent, LogEntry(Action.CONTAMINATION, qty, occurred_at=occurred_at)
    )


def check_children(session: Session) -> None:
    if not session.media_code:
        raise refuse("subculture_needs_medium")
    if not session.stage_code:
        raise refuse("batch_lab_needs_stage")
    if session.stage_code == SEED_STAGE:
        raise refuse("subculture_child_not_seed")
    if session.count_unit not in CHILD_UNITS:
        raise refuse("subculture_child_unit")
    check_estimate(session.count_unit, session.plants_per_vessel)


def session_ids(operation_id: uuid.UUID) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    """The subculture's id, then the Contamination's and the Quarantine's (F1)."""
    return (
        operation_id,
        uuid.uuid5(operation_id, "contamination"),
        uuid.uuid5(operation_id, "quarantine"),
    )


def session_batches(operation_id: uuid.UUID) -> QuerySet[Batch]:
    """Every batch the session made, the same on a first save and a resend (F8)."""
    return Batch.objects.filter(
        created_operation_id__in=session_ids(operation_id)
    ).order_by("id")


def subculture_session(
    operation_id: uuid.UUID, recorded_by: User, batch_id: int, session: Session
) -> Saved:
    """Save the session: all three operations, or none (AC10)."""
    return save_once(
        operation_id,
        recorded_by,
        lambda: write_session(operation_id, recorded_by, batch_id, session),
    )


def write_session(
    operation_id: uuid.UUID, recorded_by: User, batch_id: int, session: Session
) -> Saved:
    """The writes of `subculture_session`, inside its transaction.

    The subculture goes first, so a resend stops at its `start_operation`
    ("Already saved") before the other two (F1).
    """
    _, contamination_id, quarantine_id = session_ids(operation_id)

    def subculture_entries() -> list[NewEvent]:
        parent = lock_parent(batch_id)
        note = check_session(parent, session)
        return subculture_events(parent, session, note)

    saved = write_operation(operation_id, recorded_by, subculture_entries)
    if session.thrown:
        write_operation(
            contamination_id,
            recorded_by,
            lambda: [
                new_event(
                    batch_id,
                    LogEntry(
                        Action.CONTAMINATION,
                        session.thrown,
                        reason_code=session.thrown_reason,
                        note=checked_free_note(session.note),
                        occurred_at=session.occurred_at,
                        staff_id=session.staff_id,
                    ),
                )
            ],
        )
    if session.kept:
        write_operation(
            quarantine_id,
            recorded_by,
            lambda: quarantine_events(
                lock_parent(batch_id),
                session.kept,
                checked_free_note(session.note),
                session.occurred_at,
                session.staff_id,
            ),
            picked=False,
        )
    return saved


def subculture_events(parent: Batch, session: Session, note: str) -> list[NewEvent]:
    """The units used out of the parent, then an Intake on each new child."""
    child = NewBatch(
        plant_id=parent.plant_id,
        origin=BatchOrigin.SUBCULTURE,
        location_code=parent.location_id,
        count_unit=session.count_unit,
        container_type_code=session.container_type_code,
        plants_per_vessel=session.plants_per_vessel,
        parent_batch_id=parent.pk,
    )
    event = partial(
        NewEvent,
        media_code=session.media_code,
        note=note,
        occurred_at=session.occurred_at,
        staff_id=session.staff_id,
    )
    return [
        event(Action.SUBCULTURE, batch_id=parent.pk, qty_out=session.used),
        *[
            event(
                Action.INTAKE,
                new_batch=child,
                qty_in=session.per_child,
                stage_to=session.stage_code,
            )
            for _ in range(session.children)
        ],
    ]


def quarantine_events(
    parent: Batch,
    qty: int,
    note: str,
    occurred_at: datetime | None,
    staff_id: int | None,
) -> list[NewEvent]:
    """`qty` units out of `parent` and into a new quarantined child (Q6).

    The child's location, stage, unit and container are the parent's: carried.
    """
    child = NewBatch(
        plant_id=parent.plant_id,
        origin=BatchOrigin.QUARANTINE,
        location_code=parent.location_id,
        count_unit=parent.count_unit,
        container_type_code=parent.container_type_id,
        plants_per_vessel=parent.plants_per_vessel,
        parent_batch_id=parent.pk,
    )
    event = partial(NewEvent, note=note, occurred_at=occurred_at, staff_id=staff_id)
    return [
        event(Action.QUARANTINE, batch_id=parent.pk, qty_out=qty),
        event(Action.INTAKE, new_batch=child, qty_in=qty, stage_to=parent.stage_id),
    ]


def check_quarantine(
    parent: Batch, qty: int, note: str, occurred_at: datetime | None
) -> tuple[str, Outcome]:
    """Every rule of a standalone Quarantine; the tidied note and what it does."""
    if parent.status != BatchStatus.OPEN:
        raise refuse("batch_not_open")
    if parent.quarantined:
        raise refuse("quarantine_already")
    if not 1 <= qty <= START_QTY_MAX:
        raise said("log_qty_range", least=1)
    outcome = check_take(parent, qty, occurred_at)
    return checked_free_note(note), outcome


def check_release(batch: Batch, note: str) -> str:
    """Every rule of a Release; the tidied note."""
    if batch.status != BatchStatus.OPEN:
        raise refuse("batch_not_open")
    if not batch.quarantined:
        raise refuse("release_not_quarantined")
    return checked_free_note(note)


def quarantine(
    operation_id: uuid.UUID,
    recorded_by: User,
    batch_id: int,
    qty: int,
    note: str = "",
    occurred_at: datetime | None = None,
    *,
    staff_id: int | None = None,
) -> Saved:
    """Move `qty` units of any open batch into a new quarantined child (Q6)."""

    def entries() -> list[NewEvent]:
        parent = lock_parent(batch_id)
        tidy, _ = check_quarantine(parent, qty, note, occurred_at)
        return quarantine_events(parent, qty, tidy, occurred_at, staff_id)

    # The child's location and stage are the parent's: carried, not picked.
    return save_operation(operation_id, recorded_by, entries, picked=False)


def release(
    operation_id: uuid.UUID,
    recorded_by: User,
    batch_id: int,
    note: str = "",
    occurred_at: datetime | None = None,
    *,
    staff_id: int | None = None,
) -> Saved:
    """Clear a batch's quarantine; no count changes (AC18)."""

    def entries() -> list[NewEvent]:
        tidy = check_release(lock_parent(batch_id), note)
        return [
            NewEvent(
                Action.RELEASE,
                batch_id=batch_id,
                note=tidy,
                occurred_at=occurred_at,
                staff_id=staff_id,
            )
        ]

    return save_operation(operation_id, recorded_by, entries)
