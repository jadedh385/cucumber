"""Reserve plants for an order, and release them (U5.7 design §4, §6).

Every rule is here, under the plant's lock; the `check_*` functions run the
same rules for a form's check step and write nothing.
"""

import uuid
from dataclasses import dataclass

from django.contrib.auth.models import User

from cucumber.accounts.permissions import Permission, require
from cucumber.batches.availability import counted_plants
from cucumber.batches.services import START_QTY_MAX
from cucumber.core.refusals import refuse, said
from cucumber.events.entries import checked_order
from cucumber.events.services import Saved, save_once
from cucumber.events.writing import start_operation
from cucumber.ids.issuing import lock_plants
from cucumber.plants.models import Plant, PlantStatus
from cucumber.reservations.ledger import OpenOrder, open_orders, order_key
from cucumber.reservations.models import (
    ReleaseReason as ReleaseReason,
)
from cucumber.reservations.models import Reservation, ReservationRelease

CLOSED = (PlantStatus.RETIRED, PlantStatus.VOIDED)


@dataclass(frozen=True)
class ReserveCheck:
    """What the check step says (F8): over-reserving is allowed, and said."""

    order_id: str  # tidied
    free: int  # plants not promised to another order
    short: int  # how many of the plants asked for are not there yet


@dataclass(frozen=True)
class ReleaseCheck:
    open: int  # reserved now, for the whole order (F5a)
    left: int  # still reserved after the release


def check_open_plant(plant_id: int) -> None:
    status = Plant.objects.filter(pk=plant_id).values_list("status", flat=True).first()
    if status is None:
        raise refuse("plant_not_found")
    if status in CLOSED:
        raise refuse("reservation_plant_closed")


def check_qty(qty: int) -> None:
    if not 1 <= qty <= START_QTY_MAX:
        raise refuse("reservation_qty_range")


def check_reserve(
    plant_id: int, qty: int, channel: str | None, order_id: str | None
) -> ReserveCheck:
    check_open_plant(plant_id)
    check_qty(qty)
    tidy = checked_order(channel, order_id)
    mine = open_orders([plant_id])[plant_id]
    key = order_key(tidy)
    if any((order.channel, order.key) == (channel, key) for order in mine):
        raise refuse("reservation_exists")
    free = max(0, counted_plants(plant_id) - sum(order.quantity for order in mine))
    return ReserveCheck(tidy, free, max(0, qty - free))


def reserve(
    operation_id: uuid.UUID,
    by: User,
    plant_id: int,
    qty: int,
    channel: str | None,
    order_id: str | None,
) -> Saved:
    """One reservation, one operation. A resend gets the first result."""

    def write() -> Saved:
        require(by, Permission.RESERVE)
        start_operation(operation_id, by)
        lock_plants({plant_id})
        checked = check_reserve(plant_id, qty, channel, order_id)
        Reservation.objects.create(
            operation_id=operation_id,
            plant_id=plant_id,
            quantity=qty,
            sale_channel_id=channel or "",  # checked: never blank here
            order_id=checked.order_id,
            recorded_by=by,
        )
        return Saved(operation_id, ())

    return save_once(operation_id, by, write)


def order_of(reservation_id: int) -> tuple[int, OpenOrder | None]:
    """The reservation's plant, and its order if any of it is still open."""
    found = Reservation.objects.filter(pk=reservation_id).first()
    if found is None:
        raise refuse("id_not_found")
    own = (found.sale_channel_id, order_key(found.order_id))
    for order in open_orders([found.plant_id])[found.plant_id]:
        if (order.channel, order.key) == own:
            return found.plant_id, order
    return found.plant_id, None


def check_release(reservation_id: int, qty: int, reason: str | None) -> ReleaseCheck:
    _, order = order_of(reservation_id)
    check_qty(qty)
    if reason not in ReleaseReason.values:
        raise refuse("release_reason_required")
    now = order.quantity if order else 0
    if qty > now:
        raise said("release_more_than_open", n=now)
    return ReleaseCheck(now, now - qty)


def release(
    operation_id: uuid.UUID,
    by: User,
    reservation_id: int,
    qty: int,
    reason: str | None,
) -> Saved:
    """Give back up to the order's open quantity (F5a)."""

    def write() -> Saved:
        require(by, Permission.RESERVE)
        start_operation(operation_id, by)
        lock_plants({order_of(reservation_id)[0]})
        check_release(reservation_id, qty, reason)
        order = order_of(reservation_id)[1]
        assert order is not None  # noqa: S101 (check_release found it, under the lock)
        ReservationRelease.objects.create(
            operation_id=operation_id,
            reservation_id=order.reservation_id,
            quantity=qty,
            reason=reason or "",  # checked: never blank here
            recorded_by=by,
        )
        return Saved(operation_id, ())

    return save_once(operation_id, by, write)
