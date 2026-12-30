"""U5.7 AC3, F1, F4, F5a, F9: what is still open, worked out from the rows.

Rows count in the order they were saved (by id): a reservation adds, a release
and a sale take away, never below 0. The random walk is in
`test_ledger_model.py`; the saves that race are in `test_races.py`.
"""

from datetime import datetime

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.test.utils import CaptureQueriesContext

from cucumber.batches.tests.available_stock import plants_at, portfolio
from cucumber.batches.tests.conftest import started
from cucumber.core.tests.rows import fetch_one
from cucumber.core.tests.stock import days_ago, intake_into_new_batch
from cucumber.events.services import correct, void
from cucumber.reservations.ledger import open_orders
from cucumber.reservations.tests.support import (
    LINE,
    SHOPIFY,
    open_of,
    orders_of,
    released,
    reserved,
    sold,
    vessels_at_p4,
)

pytestmark = pytest.mark.django_db

ORDER = (SHOPIFY, "so-1")
WRONG_QTY = "correction_wrong_quantity"
VOID_REASON = "void_wrong_batch"


# ------------------------------------------------------------- one order (AC3)
def test_ac3_a_reservation_is_open_until_something_takes_from_it(
    supervisor: User, held: int
) -> None:
    reservation = reserved(supervisor, held, 5, "SO-1")

    [order] = orders_of(held)

    saved_at = fetch_one(
        "SELECT recorded_at FROM reservations WHERE id = %s", [reservation]
    )[0]
    assert isinstance(saved_at, datetime)
    assert (order.plant_id, order.channel, order.order_id) == (held, SHOPIFY, "SO-1")
    assert (order.quantity, order.is_estimate) == (5, False)
    assert (order.reservation_id, order.since_id) == (reservation, reservation)
    assert order.since == saved_at


def test_ac3_a_release_and_a_sale_take_away(
    supervisor: User, tech: User, held: int, stock: int
) -> None:
    reservation = reserved(supervisor, held, 8)

    released(supervisor, reservation, 2, "reduced")
    assert open_of(held) == {ORDER: 6}
    sold(tech, stock, 4)
    assert open_of(held) == {ORDER: 2}


def test_ac3_a_packed_order_is_gone_from_the_answer(
    supervisor: User, tech: User, held: int, stock: int
) -> None:
    reserved(supervisor, held, 5)

    sold(tech, stock, 5)

    assert orders_of(held) == ()


def test_f1_reserving_again_after_a_full_pack_stays_open(
    supervisor: User, tech: User, held: int, stock: int
) -> None:
    """The case AC3's first wording broke: the old 5 must not cancel the new 3."""
    reserved(supervisor, held, 5)
    sold(tech, stock, 5)

    reserved(supervisor, held, 3)

    assert open_of(held) == {ORDER: 3}


def test_f1_a_sale_above_what_was_reserved_leaves_no_debt(
    supervisor: User, tech: User, held: int, stock: int
) -> None:
    reserved(supervisor, held, 3)
    sold(tech, stock, 7)

    reserved(supervisor, held, 2)

    assert open_of(held) == {ORDER: 2}


def test_f1_a_sale_saved_before_the_reservation_does_not_count(
    supervisor: User, tech: User, held: int, stock: int
) -> None:
    sold(tech, stock, 4)

    reserved(supervisor, held, 5)

    assert open_of(held) == {ORDER: 5}


def test_f1_the_order_is_when_it_was_saved_not_the_sale_s_date(
    supervisor: User, tech: User, held: int
) -> None:
    """A sale typed in today for yesterday still packs today's reservation."""
    batch = intake_into_new_batch(
        tech, held, 12, stage="P4", occurred_at=days_ago(3, 9)
    )
    reserved(supervisor, held, 5)

    sold(tech, batch, 5, occurred_at=days_ago(1, 9))

    assert orders_of(held) == ()


# ---------------------------------------------------- a sale is fixed (AC3, F5a)
def test_ac3_voiding_the_sale_opens_the_order_again(
    supervisor: User, tech: User, admin: User, held: int, stock: int
) -> None:
    reserved(supervisor, held, 5)
    sale = sold(tech, stock, 5)

    void(admin, sale, VOID_REASON)

    assert open_of(held) == {ORDER: 5}


def test_ac3_correcting_the_sale_counts_its_quantity_now(
    supervisor: User, tech: User, admin: User, held: int, stock: int
) -> None:
    reserved(supervisor, held, 5)
    sale = sold(tech, stock, 5)

    correct(admin, sale, WRONG_QTY, qty_out=2)
    assert open_of(held) == {ORDER: 3}
    correct(admin, sale, WRONG_QTY, qty_out=4)
    assert open_of(held) == {ORDER: 1}


def test_f1_a_corrected_sale_keeps_its_place_in_the_order(
    supervisor: User, tech: User, admin: User, held: int, stock: int
) -> None:
    """The Correction's own id is after the second reservation; the sale's isn't."""
    reserved(supervisor, held, 5)
    sale = sold(tech, stock, 5)
    reserved(supervisor, held, 3)

    correct(admin, sale, WRONG_QTY, qty_out=8)

    assert open_of(held) == {ORDER: 3}


def test_f5a_reserve_pack_reserve_void_is_eight_open_released_in_one_go(
    supervisor: User, tech: User, admin: User, held: int, stock: int
) -> None:
    first = reserved(supervisor, held, 5)
    sale = sold(tech, stock, 5)
    second = reserved(supervisor, held, 3)
    void(admin, sale, VOID_REASON)
    [order] = orders_of(held)
    assert (order.quantity, order.reservation_id) == (8, second)

    released(supervisor, first, 8)

    assert orders_of(held) == ()
    recorded = fetch_one("SELECT reservation_id, quantity FROM reservation_releases")
    assert recorded == (second, 8)


# --------------------------------------------------------------- the key (F9)
def test_f9_the_order_id_is_matched_ignoring_case_and_shown_as_typed(
    supervisor: User, tech: User, held: int, stock: int
) -> None:
    reserved(supervisor, held, 5, "SO-12")
    sold(tech, stock, 2, "so-12")

    [order] = orders_of(held)

    assert (order.order_id, order.quantity) == ("SO-12", 3)


def test_ac3_another_channel_or_order_takes_nothing(
    supervisor: User, tech: User, held: int, stock: int
) -> None:
    reserved(supervisor, held, 5, "SO-1", SHOPIFY)

    sold(tech, stock, 1, "SO-1", LINE)
    sold(tech, stock, 1, "SO-2", SHOPIFY)

    assert open_of(held) == {ORDER: 5}


def test_ac3_another_plant_s_sale_takes_nothing(
    supervisor: User, tech: User, user: int, held: int
) -> None:
    other = portfolio(user, sku="PHL005", full_name="Other")
    reserved(supervisor, held, 5)
    reserved(supervisor, other, 4)

    sold(tech, plants_at(tech, other, 12), 4)

    assert open_of(held) == {ORDER: 5}
    assert orders_of(other) == ()


# ---------------------------------------------------------- in plants (F4)
def test_f4_vessels_sold_count_as_the_plants_in_them(
    supervisor: User, tech: User, held: int
) -> None:
    vessels = vessels_at_p4(tech, held, 10, per=4)
    reserved(supervisor, held, 9)

    sold(tech, vessels, 2)

    [order] = orders_of(held)
    assert (order.quantity, order.is_estimate) == (1, True)


def test_f4_vessels_with_no_number_are_one_plant_each_and_no_estimate(
    supervisor: User, tech: User, held: int
) -> None:
    vessels = vessels_at_p4(tech, held, 10, per=None)
    reserved(supervisor, held, 9)

    sold(tech, vessels, 2)

    [order] = orders_of(held)
    assert (order.quantity, order.is_estimate) == (7, False)


def test_f4_a_seed_lot_is_never_a_plant(
    supervisor: User, tech: User, held: int
) -> None:
    seeds = started(
        tech, held, stage_code="S0", media_code=None, plants_per_vessel=None
    )
    reserved(supervisor, held, 5)

    sold(tech, seeds, 5)

    assert open_of(held) == {ORDER: 5}


# ------------------------------------------------------- oldest first (F6)
def test_f6_orders_come_oldest_first(supervisor: User, held: int) -> None:
    for order in ("SO-9", "SO-3", "SO-5"):
        reserved(supervisor, held, 1, order)

    assert [each.order_id for each in orders_of(held)] == ["SO-9", "SO-3", "SO-5"]


def test_f6_an_order_s_age_is_when_it_last_rose_from_nothing(
    supervisor: User, held: int
) -> None:
    first = reserved(supervisor, held, 5, "SO-1")
    reserved(supervisor, held, 5, "SO-2")
    released(supervisor, first, 5)
    again = reserved(supervisor, held, 5, "SO-1")

    found = orders_of(held)

    assert [each.order_id for each in found] == ["SO-2", "SO-1"]
    assert found[1].since_id == again


def test_f6_a_part_release_keeps_the_order_s_place(supervisor: User, held: int) -> None:
    first = reserved(supervisor, held, 5, "SO-1")
    reserved(supervisor, held, 5, "SO-2")

    released(supervisor, first, 4, "reduced")

    assert [each.order_id for each in orders_of(held)] == ["SO-1", "SO-2"]


# ------------------------------------------------------------- the read itself
def test_every_plant_asked_for_has_an_answer(
    supervisor: User, user: int, held: int
) -> None:
    other = portfolio(user, sku="PHL005", full_name="Other")
    reserved(supervisor, held, 5)

    found = open_orders([held, other])

    assert set(found) == {held, other}
    assert (len(found[held]), found[other]) == (1, ())
    assert open_orders([]) == {}


def test_open_orders_is_one_query_whatever_the_number_of_plants(
    supervisor: User, user: int
) -> None:
    plants = [portfolio(user, sku=f"PHL1{n:02d}", full_name=f"A{n}") for n in range(6)]
    for plant in plants:
        reserved(supervisor, plant, 1)

    with CaptureQueriesContext(connection) as queries:
        open_orders(plants)

    assert len(queries) == 1
