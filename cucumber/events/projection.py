"""The projection: a batch's numbers worked out from its events (design §3.1).

One calculation, used by the event services and `check_projections`, so
they can't disagree. It works on plain values, not database rows: the
caller passes the batch's effective events (`Event.objects.effective_events`).

**The count wins** (architect review H2): the total is the latest count plus
the events after it; with no count, the sum of all events. Order is always
(`occurred_at`, `id`).
"""

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime

from cucumber.references.fixed import Action

QUARANTINE_ORIGIN = "quarantine"


@dataclass(frozen=True)
class Effective:
    """An event as it counts now: not voided, its newest correction applied.

    `id` and `action` are the original event's; the values (date included)
    are the newest non-voided correction's, if there is one.
    """

    id: int
    action: str
    occurred_at: datetime
    qty_in: int = 0
    qty_out: int = 0
    counted_qty: int | None = None
    media_code: str | None = None
    stage_to: str | None = None


@dataclass(frozen=True)
class Projection:
    """What `batches` holds for one batch: `live_count`, `stage_code`, open/closed."""

    live_count: int
    stage_code: str | None
    is_closed: bool
    closed_at: datetime | None


@dataclass(frozen=True)
class Step:
    """One event in date order, with the batch's total just before and after it."""

    event: Effective
    before: int
    after: int


def in_order(events: Sequence[Effective]) -> list[Effective]:
    """The events in (`occurred_at`, `id`) order."""
    return sorted(events, key=lambda event: (event.occurred_at, event.id))


def running_totals(events: Sequence[Effective]) -> Iterator[Step]:
    """Walk the events in order: a count sets the total, the rest add or take."""
    total = 0
    for event in in_order(events):
        before = total
        if event.action == Action.COUNT and event.counted_qty is not None:
            total = event.counted_qty
        else:
            total += event.qty_in - event.qty_out
        yield Step(event, before, total)


def project(events: Sequence[Effective]) -> Projection:
    """The batch's projection from its effective events, in any order."""
    live_count = 0
    stage_code = None
    closed_at = None
    for step in running_totals(events):
        live_count = step.after
        if step.event.stage_to is not None:
            stage_code = step.event.stage_to
        if step.event.action == Action.CLOSE:
            closed_at = step.event.occurred_at
    return Projection(
        live_count=live_count,
        stage_code=stage_code,
        is_closed=closed_at is not None,
        closed_at=closed_at,
    )


def count_differences(events: Sequence[Effective]) -> dict[int, int]:
    """Each count's difference: `counted_qty` minus the total just before it.

    Keyed by the count's event id. Never stored, so it stays right when an
    earlier event is added, voided or corrected later. `totals.TOTALS_SQL`
    nets them in SQL.
    """
    return {
        step.event.id: step.after - step.before
        for step in running_totals(events)
        if step.event.action == Action.COUNT
    }


def goes_below_zero(events: Sequence[Effective]) -> bool:
    """True if the total is below zero at any point (design §3.1, rule 7).

    That covers an event's own date and every later point before the next
    count, which sets the total afresh.
    """
    return first_below_zero(events) is not None


def first_below_zero(events: Sequence[Effective]) -> Effective | None:
    """The first event whose point the total is below zero at, else None (U1.4b F1).

    The same walk as `goes_below_zero`, but naming the entry, so the refusal
    can say which one it breaks (AC14).
    """
    return next((step.event for step in running_totals(events) if step.after < 0), None)


def first_empty_cut(events: Sequence[Effective]) -> Effective | None:
    """The first Subculture with 0 units out (cuttings) dated when the batch
    held nothing, else None (U5.11 F3)."""
    return next(
        (
            step.event
            for step in running_totals(events)
            if step.event.action == Action.SUBCULTURE
            and step.event.qty_out == 0
            and step.before < 1
        ),
        None,
    )


def last_count_at(events: Sequence[Effective]) -> datetime | None:
    """The latest effective Count's `occurred_at`, else None (U1.7 F1)."""
    return max(
        (event.occurred_at for event in events if event.action == Action.COUNT),
        default=None,
    )


def medium_entry(events: Sequence[Effective]) -> Effective | None:
    """The latest event that brought units in with a medium, else None.

    A Subculture's take-out names a medium too, but that is its children's.
    `totals.TOTALS_SQL` restates this rule.
    """
    return next(
        (
            event
            for event in reversed(in_order(events))
            if event.qty_in and event.media_code
        ),
        None,
    )


def current_medium(events: Sequence[Effective]) -> str | None:
    """The medium the batch is on: its `medium_entry`'s, else None."""
    entry = medium_entry(events)
    return None if entry is None else entry.media_code


def is_quarantined(origin: str, events: Sequence[Effective]) -> bool:
    """A quarantine batch stays quarantined until a `release` (D-02)."""
    return origin == QUARANTINE_ORIGIN and not any(
        event.action == Action.RELEASE for event in events
    )
