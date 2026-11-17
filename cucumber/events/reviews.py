"""Review rules and the review queue (U0.2 design §2.5, Q3, rule 10).

Who reviews what: Tech events → a Supervisor or the Admin; an event with a
Supervisor on it (did it or saved it) → the Admin only; every Void → the
Admin only. Nobody but the Admin reviews an event they did or saved.
Roles are the Django groups `admin`, `supervisor`, `tech` (design §2.7).

The Admin's own saves are reviewed as they are saved, and a reviewer's
Correction or Void marks the original reviewed; both happen inside the event
services, in the same transaction.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any

from django.contrib.auth.models import User
from django.db import transaction
from django.db.models import Count, Exists, Min, OuterRef, Q, QuerySet

from cucumber.accounts.permissions import (
    NotAllowed,
    Permission,
    Role,
    Standing,
    may,
    require,
    standing,
)
from cucumber.accounts.services import ADMIN, SUPERVISOR, has_role, members_of
from cucumber.core.dates import BANGKOK
from cucumber.core.refusals import Refused, database_refusals, refuse
from cucumber.events.models import Action, Event, EventReview
from cucumber.events.writing import checked_free_note

# Queue flags (design §3.1). Dated before a count: an effective count saved
# before this event (a lower id) is dated after it, so the event changed that
# count's difference instead of the total. A normal entry that a later count
# follows isn't flagged.
DATED_BEFORE_COUNT = "dated_before_count"
# Entered late: `occurred_at` more than 24 hours before `recorded_at` (Q5).
ENTERED_LATE = "entered_late"
LATE_AFTER = timedelta(hours=24)

ADMIN_OWN_ENTRY = "Admin, own entry"
# Fix rows are dated by what they restate, so the date flags skip them.
FIX_ACTIONS = (Action.VOID, Action.CORRECTION)


@dataclass(frozen=True)
class QueueItem:
    """One item in a reviewer's queue: the unreviewed events of one operation."""

    operation_id: uuid.UUID
    event_ids: tuple[int, ...]
    flags: frozenset[str] = frozenset()
    # U1.8 §4.1: with batch, plant, staff, recorded_by, reason, voids_event.
    events: tuple[Event, ...] = ()


# U1.8 F8: one save marks at most a page of items.
REVIEW_MAX_ITEMS = 25


@dataclass(frozen=True)
class QueueFilter:
    """The review page's filters (U1.8 §4.1); each None = not filtered."""

    week: date | None = None  # the Monday (F12)
    staff_id: int | None = None  # who did the work (F14)
    batch_id: int | None = None  # events on this batch (F15)


@dataclass(frozen=True)
class Reviewed:
    """What `review_items` did with each posted item (U1.8 §4.2)."""

    saved: tuple[uuid.UUID, ...]  # checked now
    already: tuple[uuid.UUID, ...]  # nothing waiting: checked by someone else
    voided: tuple[uuid.UUID, ...]  # nothing waiting: voided


@dataclass(frozen=True)
class Reviewer:
    """A would-be reviewer's roles, looked up once."""

    user_id: int
    is_admin: bool
    is_supervisor: bool
    supervisor_ids: frozenset[int]

    @property
    def reviews_anything(self) -> bool:
        return self.is_admin or self.is_supervisor


def reviewer_for(user: User) -> Reviewer:
    """The reviewer's role, read from the database now (U0.6 §4.2)."""
    return reviewer_from(user, standing(user))


def reviewer_from(user: User, current: Standing) -> Reviewer:
    """The reviewer, from the standing already read for `user`: someone
    switched off reviews nothing."""
    role = current.role if current.is_active else None
    return Reviewer(
        user_id=user.pk,
        is_admin=role == Role.ADMIN,
        is_supervisor=role == Role.SUPERVISOR,
        supervisor_ids=members_of(SUPERVISOR),
    )


def may_review(reviewer: Reviewer, event: Event) -> bool:
    """Rule 10: whether `reviewer` may mark `event` reviewed."""
    if reviewer.is_admin:
        return True
    if not reviewer.is_supervisor or event.action == Action.VOID:
        return False
    people = {event.staff_id, event.recorded_by_id}
    return reviewer.user_id not in people and not people & reviewer.supervisor_ids


def unchecked() -> QuerySet[Event]:
    """The one meaning of "waiting": no review row yet, and not voided."""
    reviews = EventReview.objects.filter(event=OuterRef("pk"))
    return Event.objects.filter(~Exists(reviews), voided_by__isnull=True)


def waiting_for_review(operation_id: uuid.UUID | None = None) -> list[Event]:
    """Unreviewed events, leaving out voided ones, oldest first.

    With `operation_id`, only that operation's.
    """
    found = unchecked()
    if operation_id is not None:
        found = found.filter(operation_id=operation_id)
    return list(found.order_by("id"))


# ------------------------------------------------------------------ the queue
# U1.8 design §4.1, §4.2, §14.


def reviewable(who: Reviewer) -> Q:
    """`may_review` as a filter on `Event` (F1): the same rule, in the database."""
    if who.is_admin:
        return Q()
    if not who.is_supervisor:
        return Q(pk__in=[])
    others = {who.user_id, *who.supervisor_ids}
    return (
        ~Q(action=Action.VOID) & ~Q(staff_id__in=others) & ~Q(recorded_by_id__in=others)
    )


def filter_q(filters: QueueFilter) -> Q:
    """The page's filters as one condition, each added to the reviewer's scope."""
    found = Q()
    if filters.week is not None:
        start = datetime.combine(filters.week, time(0), tzinfo=BANGKOK)
        found &= Q(occurred_at__gte=start, occurred_at__lt=start + timedelta(days=7))
    if filters.staff_id is not None:
        found &= Q(staff_id=filters.staff_id)
    if filters.batch_id is not None:
        found &= Q(batch_id=filters.batch_id)
    return found


def waiting_operations(
    who: Reviewer, filters: QueueFilter
) -> QuerySet[Event, dict[str, Any]]:
    """`who`'s waiting items as rows with `operation_id`, oldest first (F2).

    An item is a whole operation, even when the batch filter matches one of
    its events (a Split shows on both batches).
    """
    return (
        unchecked()  # type: ignore[return-value]
        .filter(reviewable(who) & filter_q(filters))
        .values("operation_id")
        .annotate(first_at=Min("occurred_at"), first_id=Min("id"))
        .order_by("first_at", "first_id")
    )


def waiting_totals(who: Reviewer, filters: QueueFilter) -> tuple[int, int]:
    """(items matching the filters, all items waiting for `who`): one pass (D-1)."""
    found = (
        unchecked()
        .filter(reviewable(who))
        .aggregate(
            matching=Count("operation_id", distinct=True, filter=filter_q(filters)),
            waiting=Count("operation_id", distinct=True),
        )
    )
    return found["matching"], found["waiting"]


def queue_items(who: Reviewer, operation_ids: Sequence[uuid.UUID]) -> list[QueueItem]:
    """The items of one page, in the order given, with their events and flags (F3)."""
    events = list(
        Event.objects.filter(operation_id__in=operation_ids)
        .select_related(
            "batch__plant",
            "staff",
            "recorded_by",
            "reason",
            "voids_event__batch__plant",
        )
        .order_by("id")
    )
    flags = event_flags(events)
    by_operation = group_by_operation(events)
    return [
        QueueItem(
            operation_id=operation_id,
            event_ids=tuple(event.pk for event in grouped),
            flags=frozenset().union(*(flags.get(event.pk, ()) for event in grouped)),
            events=tuple(grouped),
        )
        for operation_id in operation_ids
        if (grouped := by_operation.get(operation_id))
    ]


def waiting_count(user: User) -> int:
    """How many items wait in `user`'s own queue (F22)."""
    who = reviewer_for(user)
    return waiting_totals(who, QueueFilter())[1] if who.reviews_anything else 0


def group_by_operation(events: Sequence[Event]) -> dict[uuid.UUID, list[Event]]:
    """`events` (in their order) grouped by operation."""
    grouped: dict[uuid.UUID, list[Event]] = {}
    for event in events:
        grouped.setdefault(event.operation_id, []).append(event)
    return grouped


def check_scope(
    current: Standing,
    who: Reviewer,
    ids: Sequence[uuid.UUID],
    by_operation: dict[uuid.UUID, list[Event]],
) -> None:
    """Refuse the whole save for an unknown item or one `who` may not check."""
    if any(operation_id not in by_operation for operation_id in ids):
        raise refuse("review_item_unknown")
    events = [event for grouped in by_operation.values() for event in grouped]
    if any(event.action == Action.VOID for event in events) and not may(
        current.role, Permission.REVIEW_VOIDS
    ):
        raise NotAllowed("role_not_allowed")
    if not all(may_review(who, event) for event in events):
        raise refuse("review_not_allowed")


def review_items(
    user: User, operation_ids: Sequence[uuid.UUID], note: str = ""
) -> Reviewed:
    """Mark the posted items checked in one transaction (§4.2).

    One entry the reviewer may not check, or that doesn't exist, refuses the
    whole save; one already checked or voided meanwhile is skipped and named.
    The scope test runs on every posted item, so nothing is said about an
    entry the reviewer could not have seen (S-1, S-2).
    """
    ids = tuple(dict.fromkeys(operation_ids))
    with database_refusals(), transaction.atomic():
        current = require(user, Permission.REVIEW_EVENTS)
        who = reviewer_from(user, current)
        if len(ids) > REVIEW_MAX_ITEMS:
            raise refuse("review_too_many")
        tidy = checked_free_note(note)
        events = list(
            Event.objects.filter(operation_id__in=ids).annotate(
                is_checked=Exists(EventReview.objects.filter(event=OuterRef("pk"))),
                is_voided=Exists(Event.objects.filter(voids_event=OuterRef("pk"))),
            )
        )
        check_scope(current, who, ids, group_by_operation(events))
        open_events = [e for e in events if not e.is_checked and not e.is_voided]
        waiting = {event.operation_id for event in open_events}
        voided = {event.operation_id for event in events if event.is_voided} - waiting
        event_ids = sorted(event.pk for event in open_events)
        write_reviews(user, event_ids, tidy, skip_reviewed=True)
        # Another reviewer may have won the same items a moment ago: say
        # "checked" only for items this save wrote (AC6).
        mine = set(
            EventReview.objects.filter(
                event_id__in=event_ids, reviewer=user
            ).values_list("event__operation_id", flat=True)
        )
    return Reviewed(
        saved=tuple(i for i in ids if i in mine),
        already=tuple(i for i in ids if i not in mine and i not in voided),
        voided=tuple(i for i in ids if i in voided),
    )


def review_queue(reviewer: User) -> list[QueueItem]:
    """The items `reviewer` may review: unreviewed, non-voided events by operation."""
    who = reviewer_for(reviewer)
    rows = waiting_operations(who, QueueFilter())
    return queue_items(who, [row["operation_id"] for row in rows])


def event_flags(events: Sequence[Event]) -> dict[int, frozenset[str]]:
    """Each original event's queue flags, by event id."""
    originals = [event for event in events if event.action not in FIX_ACTIONS]
    before_count = dated_before_count(originals)
    return {
        event.pk: frozenset(
            flag
            for flag, applies in (
                (ENTERED_LATE, event.recorded_at - event.occurred_at > LATE_AFTER),
                (DATED_BEFORE_COUNT, event.pk in before_count),
            )
            if applies
        )
        for event in originals
    }


def dated_before_count(events: Sequence[Event]) -> set[int]:
    """The events an earlier-saved effective count is dated after (design §3.1).

    Every batch's history is read in one query, however many batches wait.
    """
    by_batch = Event.objects.effective_events_of({event.batch_id for event in events})
    flagged = set()
    for event in events:
        effective = by_batch.get(event.batch_id, [])
        own = next((e for e in effective if e.id == event.pk), None)
        if own is None:
            continue
        counts = [e for e in effective if e.action == Action.COUNT]
        if any(c.id < own.id and c.occurred_at > own.occurred_at for c in counts):
            flagged.add(event.pk)
    return flagged


# -------------------------------------------------------------- reviewing


def review(reviewer: User, operation_id: uuid.UUID, note: str = "") -> None:
    """Mark every unreviewed event of the operation reviewed by `reviewer`.

    `review_items` for one item. Refused (`review_not_allowed`) if `reviewer`
    may not review it (rule 10; a Void is also a matrix row, REVIEW_VOIDS:
    `NotAllowed`), and (`event_review_once`) if nothing of it waits: already
    reviewed, voided, or no such operation.
    """
    try:
        done = review_items(reviewer, [operation_id], note)
    except Refused as refusal:
        if refusal.rule == "review_item_unknown":
            raise refuse("event_review_once") from None
        raise
    if not done.saved:
        raise refuse("event_review_once")


def write_reviews(
    reviewer: User, event_ids: Sequence[int], note: str, *, skip_reviewed: bool = False
) -> None:
    """One review row per event. With `skip_reviewed`, an event someone else
    reviewed meanwhile keeps that review instead of refusing the save."""
    EventReview.objects.bulk_create(
        (
            EventReview(event_id=event_id, reviewer=reviewer, note=note)
            for event_id in event_ids
        ),
        ignore_conflicts=skip_reviewed,
    )


def review_admin_entry(recorded_by: User, event_ids: Sequence[int]) -> None:
    """Admin auto-review: the Admin's own save is reviewed as it is saved (Q3)."""
    if has_role(recorded_by, ADMIN):
        write_reviews(recorded_by, event_ids, ADMIN_OWN_ENTRY)


def review_fixed_originals(fixed_by: User, originals: Sequence[Event]) -> None:
    """A reviewer's Correction or Void marks the originals reviewed (Q3).

    Only originals `fixed_by` may review. One already reviewed, even by a
    review saving at this moment, keeps its review; the fix still saves.
    """
    who = reviewer_for(fixed_by)
    event_ids = [event.pk for event in originals if may_review(who, event)]
    write_reviews(fixed_by, event_ids, "", skip_reviewed=True)
