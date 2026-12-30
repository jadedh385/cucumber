"""U1.4a design §4: one logged event on an open batch (Count, Contamination,
Out, Sale, Loss).

`check_log` holds every rule and writes nothing; `log_entry` saves one event
through `save_operation`, checking it again under the batch's lock.
"""

import sys
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from django.contrib.auth.models import User
from django.db.models import Value
from django.db.models.functions import Lower
from django.utils import timezone

from cucumber.batches.models import Batch, BatchStatus
from cucumber.batches.services import START_QTY_MAX
from cucumber.core.audit import Reason, require_reason
from cucumber.core.dates import BANGKOK, ENTRY_WINDOW_DAYS, bangkok_today
from cucumber.core.refusals import refuse, said
from cucumber.events.models import Event
from cucumber.events.projection import Effective, in_order, running_totals
from cucumber.events.services import (
    NewEvent,
    Saved,
    check_codes,
    lock_parent,
    save_operation,
)
from cucumber.events.writing import checked_free_note
from cucumber.plants.services import tidy_text
from cucumber.references.fixed import Action, count_words
from cucumber.references.labels import far_too_long, has_hidden_character
from cucumber.references.lists import ListName, storable

LOGGED = (Action.COUNT, Action.CONTAMINATION, Action.OUT, Action.SALE, Action.LOSS)
# The actions that take a reason from the list of their own name.
REASONED = (Action.CONTAMINATION, Action.OUT, Action.LOSS)
ORDER_ID_MAX = 60  # events.ORDER_ID_MAX_LENGTH, the database's own limit
# Sorts after every real event dated the same moment (they have smaller ids).
NEXT_ID = sys.maxsize


@dataclass(frozen=True)
class LogEntry:
    """What one log page collects."""

    action: str
    qty: int  # a count's number, or the units taken out
    reason_code: str | None = None  # contamination, out, loss
    sale_channel: str | None = None  # sale
    order_id: str | None = None  # sale
    note: str = ""
    occurred_at: datetime | None = None
    staff_id: int | None = None  # Done by (U1.4b)


@dataclass(frozen=True)
class Outcome:
    """What the entry does at its own date (design §4, review 6)."""

    before: int  # the total just before it, in dated order
    after: int  # the total just after it
    live_after: int  # the batch's live count once it is saved


def check_log(batch: Batch, entry: LogEntry) -> Outcome:
    """Every rule of design §6 for `entry` on `batch`; writes nothing."""
    return checked(batch, entry)[1]


def checked(batch: Batch, entry: LogEntry) -> tuple[LogEntry, Outcome]:
    """`entry` with its note and order ID tidied, and what it does."""
    if entry.action not in LOGGED:
        raise ValueError(f"{entry.action!r} is not one of the logged actions")
    check_open_qty(batch, entry.qty, least=0 if entry.action == Action.COUNT else 1)
    if entry.action in REASONED:
        require_reason(
            Reason(entry.reason_code) if entry.reason_code else None, entry.action
        )
    tidy = replace(
        entry,
        note=checked_free_note(entry.note),
        order_id=checked_sale(entry) if entry.action == Action.SALE else None,
    )
    if tidy.action == Action.SALE:
        check_sale_once(batch, tidy)
    return tidy, outcome_of(batch, tidy)


def check_sale_once(batch: Batch, sale: LogEntry) -> None:
    """One sale per order from a batch, unless it was voided (U5.7 F2). The
    database's `events_sale_once` refuses what gets past this."""
    same = Event.objects.annotate(key=Lower("order_id")).filter(
        batch_id=batch.pk,
        action=Action.SALE,
        sale_channel_id=sale.sale_channel,
        key=Lower(Value(sale.order_id)),
        voided_by__isnull=True,
    )
    if same.exists():
        raise refuse("sale_already_recorded")


def check_open_qty(batch: Batch, qty: int, least: int) -> None:
    """An open batch and a number from `least` to the most a batch may hold."""
    if batch.status != BatchStatus.OPEN:
        raise refuse("batch_not_open")
    if not least <= qty <= START_QTY_MAX:
        raise said("log_qty_range", least=least)


def check_count_start(events: Sequence[Effective], count: Effective) -> None:
    """A Count can't be dated before the batch's first entry (U1.7 F15): it
    would set the total, and the intake after it would add to it again.

    A date outside the entry window is left to `event_within_7_days`, whose
    words say what to do instead.
    """
    oldest = bangkok_today() - timedelta(days=ENTRY_WINDOW_DAYS)
    if count.occurred_at.astimezone(BANGKOK).date() < oldest:
        return
    first = in_order(events)[:1]
    if first and count.occurred_at < first[0].occurred_at:
        raise refuse("count_before_start")


def as_proposed(entry: LogEntry) -> Effective:
    """The entry as it would count, sorted after every real event at its time."""
    is_count = entry.action == Action.COUNT
    return Effective(
        id=NEXT_ID,
        action=entry.action,
        occurred_at=entry.occurred_at or timezone.now(),
        qty_out=0 if is_count else entry.qty,
        counted_qty=entry.qty if is_count else None,
    )


def checked_sale(entry: LogEntry) -> str:
    """A sale's order ID, tidied; it needs an active channel too (AC8)."""
    return checked_order(entry.sale_channel, entry.order_id)


def checked_order(channel: str | None, typed: str | None) -> str:
    """The order ID tidied, on an active channel: a sale's rule, and a
    reservation's (U5.7 §6)."""
    if not channel:
        raise refuse("sale_channel_required")
    check_codes(ListName.SALE_CHANNELS, {channel})
    if far_too_long(typed or "", ORDER_ID_MAX):  # NFC is slow on huge text
        raise refuse("sale_order_id_valid")
    order_id = tidy_text(typed or "")
    if (
        not 1 <= len(order_id) <= ORDER_ID_MAX
        or not storable(order_id)
        or has_hidden_character(order_id)
    ):
        raise refuse("sale_order_id_valid")
    return order_id


def outcome_of(batch: Batch, entry: LogEntry) -> Outcome:
    """Walk the batch's dated order with `entry` in it (AC2, review 1).

    A taking-out must fit the total just before it *at its own date*: for an
    entry dated now that is `live_count`, for a backdated one the count then.
    `refresh`'s `batch_count_not_negative` stays the backstop for a later point.
    """
    is_count = entry.action == Action.COUNT
    proposed = as_proposed(entry)
    events = Event.objects.effective_events(batch.pk)
    if is_count:
        check_count_start(events, proposed)
    steps = list(running_totals([*events, proposed]))
    own = next(step for step in steps if step.event.id == NEXT_ID)
    if not is_count and own.before < entry.qty:
        raise said("log_more_than_left", n=count_words(batch.count_unit, own.before))
    return Outcome(own.before, own.after, steps[-1].after)


def new_event(batch_id: int, entry: LogEntry) -> NewEvent:
    """The one event: a Count sets `counted_qty`, the others take `qty_out`."""
    is_count = entry.action == Action.COUNT
    is_sale = entry.action == Action.SALE
    return NewEvent(
        entry.action,
        batch_id=batch_id,
        qty_out=0 if is_count else entry.qty,
        counted_qty=entry.qty if is_count else None,
        reason_code=entry.reason_code if entry.action in REASONED else None,
        sale_channel=entry.sale_channel if is_sale else None,
        order_id=entry.order_id if is_sale else None,
        note=entry.note,
        occurred_at=entry.occurred_at,
        staff_id=entry.staff_id,
    )


def log_entry(
    operation_id: uuid.UUID, recorded_by: User, batch_id: int, entry: LogEntry
) -> Saved:
    """Save `entry` as one operation of one event (design §4).

    The entry is built after the operation row is written, so a resend gets
    "Already saved" before any rule can refuse it, and under the plant's and
    batch's locks, so the rules see the batch as it is.
    """

    def entries() -> list[NewEvent]:
        tidy, _ = checked(lock_parent(batch_id), entry)
        return [new_event(batch_id, tidy)]

    return save_operation(operation_id, recorded_by, entries)
