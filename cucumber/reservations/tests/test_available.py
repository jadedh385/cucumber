"""U5.7 AC5–AC10, F6, F7: reserved plants in the one availability answer.

Reserved plants come off the counted ones after the minimum is checked. When
there are too few, the oldest order is served first and the others are short.
Set-ups are in `batches/tests/available_stock.py` and `support.py`.
"""

import dataclasses

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.test.utils import CaptureQueriesContext

from cucumber.batches.availability import (
    Sellable,
    SellableDetail,
    SellingUnit,
    Why,
    open_reservations,
    sellable,
    sellable_detail,
    short_after_sale,
)
from cucumber.batches.models import Batch
from cucumber.batches.tests.available_stock import (
    now_status,
    plants_at,
    portfolio,
    quarantined,
    units_of,
)
from cucumber.core.tests.stock import (
    days_ago,
    intake_into_new_batch,
    log,
    not_allowed,
)
from cucumber.events.entries import LogEntry, check_log
from cucumber.events.services import void
from cucumber.references.fixed import SALEABLE_STAGE, CountUnit
from cucumber.reservations.tests.support import (
    LINE,
    SHOPIFY,
    released,
    reserved,
    sold,
    vessels_at_p4,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("reservations_on")]


def detail_of(who: User, plant: int) -> SellableDetail:
    return sellable_detail(who, [plant])[plant]


def shorts(who: User, plant: int) -> dict[str, int]:
    """Order ID → how many of its plants are not there, oldest first."""
    return {each.order.order_id: each.short for each in detail_of(who, plant).orders}


# ----------------------------------------------------- what is left (AC5, AC6)
def test_ac5_reserved_plants_come_off_the_counted_ones(
    supervisor: User, held: int, stock: int
) -> None:
    reserved(supervisor, held, 3, "SO-1")
    reserved(supervisor, held, 2, "SO-2", LINE)

    found = detail_of(supervisor, held)

    assert units_of(held) == 7
    assert (found.why, found.units, found.reserved) == (None, 12, 5)
    assert found.sellable.units_available == 7


def test_ac5_the_minimum_is_checked_before_reservations(
    supervisor: User, tech: User, user: int
) -> None:
    plant = portfolio(user, minimum=10)
    plants_at(tech, plant, 12)

    reserved(supervisor, plant, 5)

    found = detail_of(supervisor, plant)
    assert (found.why, found.sellable.units_available) == (None, 7)


def test_ac5_below_the_minimum_stays_not_available(
    supervisor: User, tech: User, user: int
) -> None:
    plant = portfolio(user, minimum=10)
    plants_at(tech, plant, 6)
    reserved(supervisor, plant, 2)

    found = detail_of(supervisor, plant)

    assert (found.why, found.sellable.units_available) == (Why.BELOW_MINIMUM, 0)
    assert (found.units, found.reserved) == (6, 2)


def test_ac5_a_pack_is_divided_after_reservations_rounded_down(
    supervisor: User, held: int, stock: int
) -> None:
    pack = SellingUnit(CountUnit.PLANT, 5, SALEABLE_STAGE)
    assert units_of(held, pack) == 2

    reserved(supervisor, held, 3)

    assert units_of(held, pack) == 1


def test_ac5_reservations_are_in_plants_so_another_unit_is_untouched(
    supervisor: User, tech: User, held: int, stock: int
) -> None:
    """A selling unit counted in something else has no plants to give up."""
    by_vessel = SellingUnit(CountUnit.VESSEL, 1, SALEABLE_STAGE)
    reserved(supervisor, held, 3)

    found = sellable_detail(tech, [held], by_vessel)[held]

    assert (found.reserved, found.orders) == (0, ())


def test_ac6_every_change_shows_in_the_next_answer(
    supervisor: User, tech: User, admin: User, held: int, stock: int
) -> None:
    reservation = reserved(supervisor, held, 5)
    assert units_of(held) == 7
    released(supervisor, reservation, 2, "reduced")
    assert units_of(held) == 9
    sale = sold(tech, stock, 3)  # packed: the shelf and the promise both go down
    assert units_of(held) == 9
    void(admin, sale, "void_wrong_batch")
    assert units_of(held) == 9
    released(supervisor, reservation, 3)
    assert units_of(held) == 12


def test_ac6_a_walk_in_sale_takes_free_plants_only_from_the_shelf(
    supervisor: User, tech: User, held: int, stock: int
) -> None:
    reserved(supervisor, held, 5, "SO-1")

    sold(tech, stock, 4, "WALK-IN")

    assert units_of(held) == 3


# ---------------------------------------------------- who sees what (AC7)
def test_ac7_the_number_only_answer_is_lower_and_says_nothing_else(
    supervisor: User, held: int, stock: int
) -> None:
    reserved(supervisor, held, 3)

    found = sellable([held])[held]

    assert type(found) is Sellable
    assert found.units_available == 9
    assert {field.name for field in dataclasses.fields(found)} == {
        "plant_id",
        "selling_unit",
        "units_available",
        "is_estimate",
    }


@pytest.mark.parametrize("person", ["admin", "supervisor", "tech", "read_only"])
def test_ac7_every_role_sees_the_orders_in_the_detail(
    supervisor: User, held: int, person: str, request: pytest.FixtureRequest
) -> None:
    reserved(supervisor, held, 3)
    # `supervisor` is already made; the others are made now.
    who = supervisor if person == "supervisor" else request.getfixturevalue(person)

    [found] = detail_of(who, held).orders

    assert (found.order.order_id, found.order.quantity) == ("SO-1", 3)


# ------------------------------------------------------- short orders (AC9, F6)
def test_ac9_the_oldest_order_is_served_first(
    supervisor: User, held: int, stock: int
) -> None:
    reserved(supervisor, held, 8, "SO-9")
    reserved(supervisor, held, 8, "SO-1")
    reserved(supervisor, held, 2, "SO-5")

    assert shorts(supervisor, held) == {"SO-9": 0, "SO-1": 4, "SO-5": 2}
    assert detail_of(supervisor, held).reserved == 18
    assert units_of(held) == 0


def take_by_loss(tech: User, batch: int) -> None:
    log(tech, batch, "loss", qty_out=6, reason_code="loss_rot")


def take_by_count(tech: User, batch: int) -> None:
    log(tech, batch, "count", counted_qty=6)


def take_by_quarantine(tech: User, batch: int) -> None:
    quarantined(tech, batch, 6)


def take_by_walk_in(tech: User, batch: int) -> None:
    sold(tech, batch, 6, "WALK-IN")


@pytest.mark.parametrize(
    "take",
    [take_by_loss, take_by_count, take_by_quarantine, take_by_walk_in],
    ids=lambda take: take.__name__,
)
def test_ac9_whatever_takes_stock_makes_orders_short_and_never_negative(
    supervisor: User, tech: User, held: int, stock: int, take: object
) -> None:
    reserved(supervisor, held, 5, "SO-1")
    reserved(supervisor, held, 5, "SO-2")
    assert shorts(supervisor, held) == {"SO-1": 0, "SO-2": 0}

    take(tech, stock)  # type: ignore[operator]

    assert shorts(supervisor, held) == {"SO-1": 0, "SO-2": 4}
    assert units_of(held) == 0


def test_ac9_new_stock_fills_short_orders_first(
    supervisor: User, tech: User, held: int
) -> None:
    reserved(supervisor, held, 5)
    assert shorts(supervisor, held) == {"SO-1": 5}

    plants_at(tech, held, 7)

    assert shorts(supervisor, held) == {"SO-1": 0}
    assert units_of(held) == 2


def test_f6_plants_below_the_minimum_still_serve_orders(
    supervisor: User, tech: User, user: int
) -> None:
    """Short is worked out on the counted plants, before the minimum."""
    plant = portfolio(user, minimum=10)
    plants_at(tech, plant, 6)
    reserved(supervisor, plant, 8)

    assert shorts(supervisor, plant) == {"SO-1": 2}


def test_f6_a_plant_off_sale_still_shows_its_orders(
    supervisor: User, held: int, stock: int
) -> None:
    reserved(supervisor, held, 5)
    now_status(held, "collection")

    found = detail_of(supervisor, held)

    assert (found.why, found.reserved) == (Why.NOT_PORTFOLIO, 5)
    assert shorts(supervisor, held) == {"SO-1": 0}


# --------------------------------------------------- every open order (AC13)
def test_ac13_the_list_has_short_orders_first_then_the_oldest(
    supervisor: User, tech: User, user: int, held: int, stock: int
) -> None:
    other = portfolio(user, sku="PHL005", full_name="Other")
    reserved(supervisor, held, 5, "OLD")
    reserved(supervisor, other, 2, "SHORT-1")
    reserved(supervisor, held, 9, "SHORT-2", LINE)
    released(supervisor, reserved(supervisor, held, 1, "GONE"), 1)

    found = open_reservations(tech)

    assert [(each.order.order_id, each.short) for each in found] == [
        ("SHORT-1", 2),
        ("SHORT-2", 2),
        ("OLD", 0),
    ]


def test_ac13_the_list_is_narrowed_by_plant_and_channel(
    supervisor: User, user: int, held: int, stock: int
) -> None:
    """A filter hides orders; it never changes how short they are."""
    other = portfolio(user, sku="PHL005", full_name="Other")
    reserved(supervisor, held, 10, "SO-1", SHOPIFY)
    reserved(supervisor, held, 5, "SO-2", LINE)
    reserved(supervisor, other, 1, "SO-3", LINE)

    def ids(**narrowed: object) -> set[str]:
        found = open_reservations(supervisor, **narrowed)  # type: ignore[arg-type]
        return {each.order.order_id for each in found}

    assert ids(plant_id=held) == {"SO-1", "SO-2"}
    assert ids(channel=LINE) == {"SO-2", "SO-3"}
    assert ids(plant_id=other, channel=SHOPIFY) == set()
    [on_line] = open_reservations(supervisor, plant_id=held, channel=LINE)
    assert on_line.short == 3


def test_ac13_no_role_is_refused_the_list(no_role: User) -> None:
    with not_allowed():
        open_reservations(no_role)


# --------------------------------------------------------- the warning (AC10, F7)
def warns(batch: int, qty: int, order: str = "WALK-IN", **values: object) -> bool:
    """The check step's question, with the outcome `check_log` works out."""
    found = Batch.objects.get(pk=batch)
    entry = LogEntry("sale", qty, sale_channel=SHOPIFY, order_id=order, **values)  # type: ignore[arg-type]
    live_after = check_log(found, entry).live_after
    return short_after_sale(found, SHOPIFY, order, qty, live_after)


def test_ac10_a_sale_from_the_free_plants_does_not_warn(
    supervisor: User, held: int, stock: int
) -> None:
    reserved(supervisor, held, 5)

    assert warns(stock, 7) is False
    assert warns(stock, 8) is True


def test_ac10_packing_the_order_itself_does_not_warn(
    supervisor: User, held: int, stock: int
) -> None:
    reserved(supervisor, held, 6, "SO-1")
    reserved(supervisor, held, 6, "SO-2")

    assert warns(stock, 6, "SO-1") is False
    assert warns(stock, 6, "so-2") is False


def test_f9_the_warning_matches_order_ids_as_the_database_does(
    supervisor: User, held: int, stock: int
) -> None:
    """SQL lower() makes "İ" a plain "i"; Python's does not."""
    reserved(supervisor, held, 6, "SO-İ")
    reserved(supervisor, held, 6, "SO-2")

    assert warns(stock, 6, "so-i") is False


def test_f7_packing_more_than_the_order_reserved_warns_for_the_others(
    supervisor: User, held: int, stock: int
) -> None:
    reserved(supervisor, held, 2, "SO-1")
    reserved(supervisor, held, 10, "SO-2")

    assert warns(stock, 2, "SO-1") is False
    assert warns(stock, 5, "SO-1") is True


def test_f7_an_order_taking_another_s_plants_warns_though_the_total_is_the_same(
    supervisor: User, tech: User, held: int
) -> None:
    """5 plants, two orders of 5: the younger is short by 5. Packing the younger
    leaves the older short by 5: the same total, but another customer."""
    batch = plants_at(tech, held, 5)
    reserved(supervisor, held, 5, "OLDER")
    reserved(supervisor, held, 5, "YOUNGER")

    assert warns(batch, 5, "YOUNGER") is True
    assert warns(batch, 5, "OLDER") is False


def test_f7_a_batch_that_is_not_counted_takes_nothing_from_orders(
    supervisor: User, tech: User, held: int, stock: int
) -> None:
    young = plants_at(tech, held, 9, stage="P2")
    aside = quarantined(tech, plants_at(tech, held, 4), 4)
    reserved(supervisor, held, 12)

    assert warns(young, 9) is False
    assert Batch.objects.get(pk=aside).quarantined
    assert short_after_sale(Batch.objects.get(pk=aside), SHOPIFY, "X", 4, 0) is False


def test_f7_an_order_already_short_does_not_warn_again(
    supervisor: User, tech: User, held: int, stock: int
) -> None:
    young = plants_at(tech, held, 9, stage="P2")
    reserved(supervisor, held, 20)

    assert warns(young, 1) is False


def test_f7_a_sale_dated_before_a_count_is_not_counted_twice(
    supervisor: User, tech: User, held: int
) -> None:
    """The Count after it still sets the batch, so no plant leaves the shelf."""
    batch = intake_into_new_batch(
        tech, held, 20, stage="P4", occurred_at=days_ago(4, 9)
    )
    log(tech, batch, "count", counted_qty=12, occurred_at=days_ago(1, 9))
    reserved(supervisor, held, 12)

    assert warns(batch, 5, occurred_at=days_ago(2, 9)) is False
    assert warns(batch, 5) is True


def test_f7_a_vessel_batch_is_compared_in_plants(
    supervisor: User, tech: User, held: int
) -> None:
    vessels = vessels_at_p4(tech, held, 4, per=5)  # about 20 plants
    reserved(supervisor, held, 10, "SO-1")
    reserved(supervisor, held, 10, "SO-2")

    assert warns(vessels, 2, "SO-2") is False
    assert warns(vessels, 3, "SO-2") is True


def test_ac10_a_plant_with_no_reservation_never_warns(stock: int) -> None:
    assert warns(stock, 12) is False


# ------------------------------------------------------------------- queries
@pytest.mark.parametrize("how_many", [2, 30])
def test_s4_the_answer_is_at_most_five_queries_whatever_the_number_of_plants(
    supervisor: User, tech: User, user: int, how_many: int
) -> None:
    """`sellable_detail` also reads the person's role, as before."""
    plants = [
        portfolio(user, sku=f"PHL{n:03d}", full_name=f"A{n}")
        for n in range(1, how_many + 1)
    ]
    for plant in plants:
        plants_at(tech, plant, 2)
        reserved(supervisor, plant, 1)

    with CaptureQueriesContext(connection) as number_only:
        found = sellable(plants)
    with CaptureQueriesContext(connection) as detail:
        sellable_detail(tech, plants)

    assert {each.units_available for each in found.values()} == {1}
    assert len(number_only) <= 5
    assert len(detail) <= 6
