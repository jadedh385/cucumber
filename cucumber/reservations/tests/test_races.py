"""U5.7 AC4, AC11, F1: saves that meet, each in its own thread and connection.

These tests commit; pytest-django empties the database after each.
"""

import threading
import time

import pytest
from django.contrib.auth.models import User
from django.db import connection, transaction

from cucumber.batches.tests.available_stock import plants_at, portfolio
from cucumber.core.refusals import Refused
from cucumber.core.tests.rows import fetch_one
from cucumber.core.tests.stock import make_staff, restore_reference_rows
from cucumber.events.models import Event
from cucumber.events.services import correct
from cucumber.events.tests.test_concurrency import (
    LOCK_HOLD_SECONDS,
    THREAD_TIMEOUT_SECONDS,
    at_the_same_moment,
)
from cucumber.ids.issuing import lock_plants
from cucumber.reservations.tests.support import (
    SHOPIFY,
    open_of,
    orders_of,
    released,
    reserved,
    sold,
)

pytestmark = pytest.mark.django_db(transaction=True)

ORDER = (SHOPIFY, "so-1")
WRONG_QTY = "correction_wrong_quantity"


def rules(results: list[object]) -> list[str]:
    """The refusals among `results`; any other error fails the test."""
    for result in results:
        if isinstance(result, Exception) and not isinstance(result, Refused):
            raise result
    return [result.rule for result in results if isinstance(result, Refused)]


@pytest.fixture
def people() -> tuple[User, User]:
    restore_reference_rows()
    return make_staff("supervisor_1", "supervisor"), make_staff("tech_1", "tech")


@pytest.fixture
def held(people: tuple[User, User]) -> int:
    return portfolio(people[1].pk)


def test_ac4_two_people_reserving_for_one_order_give_one_reservation(
    people: tuple[User, User], held: int
) -> None:
    supervisor, _ = people

    results = at_the_same_moment(
        [
            lambda: reserved(supervisor, held, 5, "SO-1"),
            lambda: reserved(supervisor, held, 5, "so-1"),
        ]
    )

    assert rules(results) == ["reservation_exists"], results
    assert open_of(held) == {ORDER: 5}


def test_ac2_two_releases_at_once_never_give_back_more_than_is_open(
    people: tuple[User, User], held: int
) -> None:
    supervisor, _ = people
    reservation = reserved(supervisor, held, 5)

    results = at_the_same_moment(
        [lambda: released(supervisor, reservation, 4)] * 2,
    )

    assert rules(results) == ["release_more_than_open"], results
    assert open_of(held) == {ORDER: 1}


def test_ac11_two_people_packing_one_order_from_one_batch_give_one_sale(
    people: tuple[User, User], held: int
) -> None:
    _, tech = people
    batch = plants_at(tech, held, 12)

    results = at_the_same_moment(
        [
            lambda: sold(tech, batch, 5, "SO-1"),
            lambda: sold(tech, batch, 5, "so-1"),
        ]
    )

    assert rules(results) == ["sale_already_recorded"], results
    assert Event.objects.filter(batch_id=batch, action="sale").count() == 1


def test_f1_a_sale_whose_save_began_before_the_reservation_still_counts(
    people: tuple[User, User], held: int
) -> None:
    """`recorded_at` is the transaction's start, so the sale's is the earlier
    one; its id is the later one, and the id decides."""
    supervisor, tech = people
    batch = plants_at(tech, held, 12)
    saved: list[object] = []

    def reserve_meanwhile() -> None:
        try:
            saved.append(reserved(supervisor, held, 5))
        except Exception as error:  # looked at below, in the test's own thread
            saved.append(error)
        finally:
            connection.close()

    with transaction.atomic():
        fetch_one("SELECT now()")  # this save has begun
        other = threading.Thread(target=reserve_meanwhile, daemon=True)
        other.start()
        other.join(THREAD_TIMEOUT_SECONDS)
        assert not other.is_alive()
        assert rules(saved) == []
        sale = sold(tech, batch, 5)

    is_earlier = fetch_one(
        "SELECT e.recorded_at < r.recorded_at, e.id > r.id"
        " FROM events e, reservations r WHERE e.id = %s",
        [sale],
    )
    assert is_earlier == (True, True)
    assert orders_of(held) == ()


def test_s4_a_reservation_waits_for_a_sale_of_the_same_plant(
    people: tuple[User, User], held: int
) -> None:
    """Both take the plant's lock, so ids are given in the order saves commit."""
    supervisor, tech = people
    batch = plants_at(tech, held, 12)
    done: list[object] = []

    def reserve_now() -> None:
        try:
            done.append(reserved(supervisor, held, 5))
        except Exception as error:
            done.append(error)
        finally:
            connection.close()

    other = threading.Thread(target=reserve_now, daemon=True)
    with transaction.atomic():
        sold(tech, batch, 5)
        other.start()
        time.sleep(LOCK_HOLD_SECONDS)
        waited = done == []
    other.join(THREAD_TIMEOUT_SECONDS)

    assert rules(done) == []
    assert waited, "the reservation did not wait for the sale"
    assert open_of(held) == {ORDER: 5}


def test_g4_a_correction_waits_for_the_plant_lock(
    people: tuple[User, User], held: int
) -> None:
    """A release reads the ledger under this lock; a correction changes it."""
    _, tech = people
    admin = make_staff("admin_1", "admin")
    sale = sold(tech, plants_at(tech, held, 12), 5)
    done: list[object] = []

    def correct_now() -> None:
        try:
            done.append(correct(admin, sale, WRONG_QTY, qty_out=2))
        except Exception as error:
            done.append(error)
        finally:
            connection.close()

    other = threading.Thread(target=correct_now, daemon=True)
    with transaction.atomic():
        lock_plants({held})
        other.start()
        time.sleep(LOCK_HOLD_SECONDS)
        waited = done == []
    other.join(THREAD_TIMEOUT_SECONDS)

    assert rules(done) == []
    assert waited, "the correction did not wait for the plant lock"
