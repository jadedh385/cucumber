"""What can be sold, worked out from batches: the one place the rule lives
(U5.2, D-34; design §4.2).

Reads only. Nothing is stored or cached, so the next answer already reflects
the last event (AC6). `sellable` takes no user and returns the number only
(spec Q3 a); `sellable_detail` checks `view_plants` and returns the three
conditions and the batches behind the number (AC9).
"""

from collections.abc import Iterable
from dataclasses import dataclass, replace
from enum import StrEnum

from django.contrib.auth.models import User

from cucumber.accounts.permissions import Permission, require
from cucumber.batches.in_plants import basis, batch_basis, reported_as
from cucumber.batches.models import Batch, BatchStatus
from cucumber.core.refusals import refuse
from cucumber.plants.models import Plant, PlantStatus
from cucumber.references.fixed import (
    DEFAULT_MIN_SALEABLE_QTY,
    SALEABLE_STAGE,
    CountUnit,
)
from cucumber.references.reading import stages_from
from cucumber.reservations.ledger import (
    OpenOrder,
    is_on,
    open_orders,
    order_key,
    reserved_plants,
)


@dataclass(frozen=True)
class SellingUnit:
    """What one sold item holds: `per_unit` units of `count_unit`, from
    `first_stage` on. `ValueError` for `per_unit < 1` or an unknown unit."""

    count_unit: CountUnit
    per_unit: int
    first_stage: str

    def __post_init__(self) -> None:
        if self.count_unit not in CountUnit.values:
            raise ValueError(f"count_unit {self.count_unit!r} is not a count unit")
        if self.per_unit < 1:
            raise ValueError(f"per_unit must be at least 1, not {self.per_unit}")


SINGLE = SellingUnit(CountUnit.PLANT, 1, SALEABLE_STAGE)


class Why(StrEnum):
    """Why a plant is not available, in the order they are checked (F7)."""

    NOT_PORTFOLIO = "not_portfolio"
    NO_STOCK = "no_stock"
    BELOW_MINIMUM = "below_minimum"


@dataclass(frozen=True)
class Sellable:
    """What any caller may see (spec Q3 a)."""

    plant_id: int
    selling_unit: SellingUnit
    units_available: int
    is_estimate: bool = False  # a plants-per-vessel number was used (U5.8a F9)


@dataclass(frozen=True)
class CountedBatch:
    """One batch behind the number."""

    batch_id: int
    plant_seq: int  # the Bnnn
    location_id: str
    stage_id: str
    live_count: int  # in the batch's stored unit
    plants: int = 0  # its figure in the selling unit's count unit (U5.8a F9)
    is_estimate: bool = False


@dataclass(frozen=True)
class ReservedOrder:
    """One open order and how many of its plants are not there (U5.7 F6)."""

    order: OpenOrder
    short: int = 0


@dataclass(frozen=True)
class SellableDetail:
    """Staff: the three conditions and the batches (AC9)."""

    sellable: Sellable
    why: Why | None  # None = available
    is_portfolio: bool
    units: int  # base units, before dividing by per_unit
    minimum: int
    batches: tuple[CountedBatch, ...]
    reserved: int = 0  # plants still promised to orders (U5.7)
    orders: tuple[ReservedOrder, ...] = ()  # oldest first

    @property
    def meets_minimum(self) -> bool:
        return _meets_minimum(self.units, self.minimum)

    @property
    def has_counted_batch(self) -> bool:
        return _has_counted_batch(len(self.batches))


def _meets_minimum(units: int, minimum: int) -> bool:
    return units >= minimum


def _has_counted_batch(counted: int) -> bool:
    return counted > 0


def decide(is_portfolio: bool, units: int, minimum: int, counted: int) -> Why | None:
    """The rule (AC1): `None` when all three hold, else the first reason."""
    if not is_portfolio:
        return Why.NOT_PORTFOLIO
    if not _has_counted_batch(counted):
        return Why.NO_STOCK
    return None if _meets_minimum(units, minimum) else Why.BELOW_MINIMUM


def _work_out(plant_ids: Iterable[int], unit: SellingUnit) -> dict[int, SellableDetail]:
    """The one calculation (AC8): three queries, whatever the number of plants."""
    asked = set(plant_ids)
    if not asked:
        return {}
    plants = {
        pk: (status, own_minimum)
        for pk, status, own_minimum in Plant.objects.filter(pk__in=asked).values_list(
            "pk", "status", "min_saleable_qty"
        )
    }
    if plants.keys() != asked:
        raise refuse("id_not_found")
    counted = Batch.objects.filter(
        reported_as(unit.count_unit),
        plant_id__in=asked,
        status=BatchStatus.OPEN,
        quarantined=False,
        stage_id__in=stages_from(unit.first_stage),
        live_count__gt=0,
    ).order_by("plant_seq")
    by_plant: dict[int, list[CountedBatch]] = {pk: [] for pk in asked}
    for pk, plant, seq, location, stage, live, count_unit, per in counted.values_list(
        "pk", "plant_id", "plant_seq", "location_id", "stage_id", "live_count",
        "count_unit", "plants_per_vessel",
    ):  # fmt: skip
        figure = basis(count_unit, stage, per)
        by_plant[plant].append(
            CountedBatch(
                pk, seq, location, stage, live, figure.of(live), figure.is_estimate
            )
        )
    is_plants = unit.count_unit == CountUnit.PLANT
    orders = open_orders(asked) if is_plants and is_on() else {}
    return {
        pk: _detail(
            pk, status, own_minimum, tuple(by_plant[pk]), unit, orders.get(pk, ())
        )
        for pk, (status, own_minimum) in plants.items()
    }


def _detail(
    plant_id: int,
    status: str,
    own_minimum: int | None,
    batches: tuple[CountedBatch, ...],
    unit: SellingUnit,
    orders: tuple[OpenOrder, ...],
) -> SellableDetail:
    is_portfolio = status == PlantStatus.PORTFOLIO
    units = sum(batch.plants for batch in batches)
    minimum = own_minimum if own_minimum is not None else DEFAULT_MIN_SALEABLE_QTY
    why = decide(is_portfolio, units, minimum, len(batches))
    reserved = sum(order.quantity for order in orders)
    available = max(0, units - reserved) // unit.per_unit if why is None else 0
    is_estimate = any(batch.is_estimate for batch in batches)
    return SellableDetail(
        Sellable(plant_id, unit, available, is_estimate),
        why,
        is_portfolio,
        units,
        minimum,
        batches,
        reserved,
        serve(units, orders),
    )


def serve(units: int, orders: Iterable[OpenOrder]) -> tuple[ReservedOrder, ...]:
    """`units` given to the orders, oldest first; the rest is short (F6)."""
    served = []
    for order in orders:
        got = min(units, order.quantity)
        units -= got
        served.append(ReservedOrder(order, order.quantity - got))
    return tuple(served)


def counted_plants(plant_id: int) -> int:
    """Plants on the shelf that count, before the minimum and reservations."""
    return _work_out([plant_id], SINGLE)[plant_id].units


def sellable(
    plant_ids: Iterable[int], unit: SellingUnit = SINGLE
) -> dict[int, Sellable]:
    """Units available per plant, for any caller. Three queries."""
    return {pk: found.sellable for pk, found in _work_out(plant_ids, unit).items()}


def sellable_detail(
    by_user: User, plant_ids: Iterable[int], unit: SellingUnit = SINGLE
) -> dict[int, SellableDetail]:
    """The same answer with its conditions and batches, for staff. Four queries."""
    require(by_user, Permission.VIEW_PLANTS)
    return _work_out(plant_ids, unit)


def open_reservations(
    by_user: User, plant_id: int | None = None, channel: str | None = None
) -> tuple[ReservedOrder, ...]:
    """Every open order, short ones first, then oldest first (U5.7 AC13)."""
    require(by_user, Permission.VIEW_PLANTS)
    found = [
        each
        for detail in _work_out(reserved_plants(), SINGLE).values()
        for each in detail.orders
        if plant_id in (None, each.order.plant_id)
        and channel in (None, each.order.channel)
    ]
    return tuple(sorted(found, key=lambda each: (not each.short, each.order.since_id)))


def short_after_sale(
    batch: Batch, channel: str, order_id: str, qty: int, live_after: int
) -> bool:
    """Would this sale make another order shorter (U5.7 F7)? `qty` is in the
    batch's unit; `live_after` is the batch's count once the sale is saved."""
    now = _work_out([batch.plant_id], SINGLE)[batch.plant_id]
    if not any(each.batch_id == batch.pk for each in now.batches):
        return False
    figure = batch_basis(batch)
    units = now.units - figure.of(batch.live_count) + figure.of(live_after)
    own = (channel, order_key(order_id.strip()))
    after = serve(
        units,
        [
            replace(each.order, quantity=max(0, each.order.quantity - figure.of(qty)))
            if (each.order.channel, each.order.key) == own
            else each.order
            for each in now.orders
        ],
    )
    return any(
        then.short > each.short
        for each, then in zip(now.orders, after, strict=True)
        if (each.order.channel, each.order.key) != own
    )
