"""What a Void or Correction would change, shown before it is saved (U1.4b §4).

The check step runs the real `write_void` / `write_correction` inside a
transaction that is always rolled back, so it can't disagree with the save.
A refusal (`Refused`) passes through unchanged; nothing is ever written.
"""

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import cast

from django.contrib.auth.models import User
from django.db import transaction
from django.db.models import QuerySet

from cucumber.batches.models import Batch, BatchOrigin, BatchStatus
from cucumber.core.audit import audited
from cucumber.core.refusals import database_refusals
from cucumber.events.models import Event
from cucumber.events.projection import running_totals
from cucumber.events.services import Restated, Saved, write_correction, write_void
from cucumber.events.subculture import Session, session_batches, write_session


@dataclass(frozen=True)
class BatchChange:
    """One batch a fix touches."""

    batch: Batch
    before: int  # live count now
    after: int  # live count once the fix is saved
    becomes: str | None  # "voided", "open" (a Close voided), or None


@dataclass(frozen=True)
class FixPreview:
    """What the check step shows."""

    originals: tuple[
        Event, ...
    ]  # every event the Void takes back / the Correction restates
    changes: tuple[BatchChange, ...]


class Preview(Exception):
    """Carries the result out of the transaction so it rolls back."""

    def __init__(self, result: object) -> None:
        super().__init__("preview")
        self.result = result


def rolled_back[T](recorded_by: User, build: Callable[[], T]) -> T:
    """Run `build` in a transaction that is always rolled back; its result.

    A refusal (`Refused`) passes through unchanged.
    """
    try:
        with database_refusals(), audited(recorded_by), transaction.atomic():
            raise Preview(build())
    except Preview as done:
        return cast(T, done.result)


def batches_with(batch_ids: set[int]) -> dict[int, Batch]:
    return {
        batch.pk: batch
        for batch in Batch.objects.filter(pk__in=batch_ids).select_related(
            "plant", "location"
        )
    }


def becomes(before: Batch, after: Batch) -> str | None:
    if after.status == BatchStatus.VOIDED:
        return "voided"
    if before.status == BatchStatus.CLOSED and after.status == BatchStatus.OPEN:
        return "open"
    return None


def fixed_by(fixes: QuerySet[Event]) -> list[Event]:
    """The events these Void or Correction rows took back or restated."""
    ids = {pk for fix in fixes if (pk := fix.voids_event_id or fix.corrects_event_id)}
    return list(Event.objects.filter(pk__in=ids).order_by("id"))


def preview_of(
    recorded_by: User,
    event_id: int,
    write: Callable[[], Saved],
) -> FixPreview:
    """Run `write`, read what it changed, and roll everything back."""
    target = Event.objects.filter(pk=event_id).first()

    def build() -> FixPreview:
        # A missing event reaches the write, which refuses it in words.
        ids = (
            set(
                Event.objects.filter(operation_id=target.operation_id).values_list(
                    "batch_id", flat=True
                )
            )
            if target
            else set()
        )
        before = batches_with(ids)
        saved = write()
        made = Event.objects.filter(pk__in=saved.event_ids)
        after = batches_with({event.batch_id for event in made} | ids)
        changes = tuple(
            BatchChange(
                batch,
                before[pk].live_count if pk in before else batch.live_count,
                batch.live_count,
                becomes(before[pk], batch) if pk in before else None,
            )
            for pk, batch in sorted(after.items())
        )
        return FixPreview(tuple(fixed_by(made)), changes)

    return rolled_back(recorded_by, build)


def preview_void(
    recorded_by: User,
    operation_id: uuid.UUID,
    event_id: int,
    reason_code: str | None,
    note: str = "",
) -> FixPreview:
    """What voiding this event (and its whole operation) would change."""
    return preview_of(
        recorded_by,
        event_id,
        lambda: write_void(operation_id, recorded_by, event_id, reason_code, note),
    )


@dataclass(frozen=True)
class SessionPreview:
    """What a subculture session's check step shows (U1.5 §4.3)."""

    parent: BatchChange  # live count before and after
    children: tuple[Batch, ...]  # the subculture's new batches
    quarantined: Batch | None  # the quarantine child, if units are kept


def preview_subculture(
    recorded_by: User,
    operation_id: uuid.UUID,
    batch_id: int,
    session: Session,
) -> SessionPreview:
    """What saving this session would change; nothing is written (U1.5 §4.3).

    Reads the new batches with `session_batches`: `write_session` returns only
    the subculture's `Saved`, which would miss the quarantine child (review S1).
    """

    def build() -> SessionPreview:
        before = (
            Batch.objects.filter(pk=batch_id)
            .values_list("live_count", flat=True)
            .first()
        )
        write_session(operation_id, recorded_by, batch_id, session)
        made = list(session_batches(operation_id).select_related("plant"))
        parent = batches_with({batch_id})[batch_id]
        return SessionPreview(
            # A missing parent is refused by the write above, so `before` exists.
            parent=BatchChange(parent, before or 0, parent.live_count, None),
            children=tuple(b for b in made if b.origin == BatchOrigin.SUBCULTURE),
            quarantined=next(
                (b for b in made if b.origin == BatchOrigin.QUARANTINE), None
            ),
        )

    return rolled_back(recorded_by, build)


@dataclass(frozen=True)
class MovePreview:
    """What a stage change's or transfer's check step shows (U1.6 §4.3)."""

    before: dict[int, Batch]  # the source (and an existing destination) now
    after: tuple[Batch, ...]  # the source and the destination, once saved


def preview_move(
    recorded_by: User, batch_ids: set[int], write: Callable[[], Saved]
) -> MovePreview:
    """What `write` (the real stage change or transfer) would change (U1.6 §4.3).

    `batch_ids` are the batches read before: the source and an existing
    destination. A new batch is read after only, from `Saved.batch_ids`.
    """

    def build() -> MovePreview:
        before = batches_with(batch_ids)
        saved = write()
        after = batches_with(batch_ids | set(saved.batch_ids))
        return MovePreview(before, tuple(after[pk] for pk in sorted(after)))

    return rolled_back(recorded_by, build)


def preview_correction(
    recorded_by: User,
    operation_id: uuid.UUID,
    event_id: int,
    reason_code: str,
    restated: Restated,
    note: str = "",
) -> FixPreview:
    """What restating this event would change."""
    return preview_of(
        recorded_by,
        event_id,
        lambda: write_correction(
            operation_id, recorded_by, event_id, reason_code, restated, note
        ),
    )


@dataclass(frozen=True)
class CountLine:
    """One typed row of the count sheet's check step (U1.7 §4.3)."""

    batch: Batch  # as now, locked and fresh (AC9)
    counted: int
    before: int  # the total at the sheet's date, before this Count
    difference: int  # counted − before
    live_after: int  # the batch's number once saved


def preview_counts(recorded_by: User, write: Callable[[], Saved]) -> list[CountLine]:
    """What `write` (the real `write_count_sheet`) would save, rolled back.

    Each line is the new Count's step in the batch's dated order, the walk
    `count_differences` uses: the difference at the sheet's date, as the
    batch page will show it once saved (U1.7 §4.3).
    """

    def build() -> list[CountLine]:
        saved = write()
        made = sorted(
            Event.objects.filter(pk__in=saved.event_ids).values_list("batch_id", "id")
        )
        ids = {batch_id for batch_id, _ in made}
        events = Event.objects.effective_events_of(ids)
        batches = batches_with(ids)
        lines = []
        for batch_id, event_id in made:
            # The same walk as `count_differences`: the total just before and after.
            step = next(
                s for s in running_totals(events[batch_id]) if s.event.id == event_id
            )
            batch = batches[batch_id]
            lines.append(
                CountLine(
                    batch,
                    counted=step.after,
                    before=step.before,
                    difference=step.after - step.before,
                    live_after=batch.live_count,
                )
            )
        return lines

    return rolled_back(recorded_by, build)
