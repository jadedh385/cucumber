"""U1.2 gate focus, AC2, AC12, AC13, design §4.2: moves at the same moment,
and a database rule the service didn't foresee.

Each call runs in its own thread and connection, released together. The
genus row lock makes two promotes in one genus take turns (distinct SKUs);
the plant row lock makes two moves of one plant take turns, so the second
sees the first's change: another Admin is told the plant changed, the same
Admin's second tap is already done. No SKU is spent twice.

The AC13 test adds a check to `plants` for one test, which can't be done
inside the test's own transaction. These tests commit, and the database is
emptied after each, so they put back the seed rows they need.
"""

import pytest

from cucumber.core.refusals import INTERNAL_MESSAGE, Refused
from cucumber.core.tests.rows import run
from cucumber.core.tests.stock import make_staff, restore_reference_rows
from cucumber.events.tests.test_concurrency import at_the_same_moment
from cucumber.plants.lifecycle import Move, Outcome, change_status
from cucumber.plants.models import Sku
from cucumber.plants.tests.conftest import (
    a_change,
    history_of,
    plant_in,
    refusal_of,
    status_of,
)

pytestmark = pytest.mark.django_db(transaction=True)

PROMOTE = a_change(Move.PROMOTE, "collection")


@pytest.fixture
def ready() -> None:
    restore_reference_rows()


def outcomes(results: list[object]) -> list[Outcome]:
    return [r for r in results if isinstance(r, Outcome)]


@pytest.mark.usefixtures("ready")
def test_two_admins_promoting_in_one_genus_get_distinct_skus() -> None:
    admin = make_staff("admin", "admin")
    other = make_staff("admin_2", "admin")
    first = plant_in("collection", admin.pk, full_name="gloriosum")
    second = plant_in("collection", admin.pk, full_name="Jose Bueno")

    results = at_the_same_moment(
        [
            lambda: change_status(admin, first, PROMOTE),
            lambda: change_status(other, second, PROMOTE),
        ]
    )

    assert len(outcomes(results)) == 2, results
    assert {status_of(first)[1], status_of(second)[1]} == {"PHL001", "PHL002"}
    assert Sku.objects.count() == 2


@pytest.mark.usefixtures("ready")
def test_two_admins_promoting_one_plant_spend_one_sku() -> None:
    admin = make_staff("admin", "admin")
    other = make_staff("admin_2", "admin")
    plant = plant_in("collection", admin.pk)

    results = at_the_same_moment(
        [
            lambda: change_status(admin, plant, PROMOTE),
            lambda: change_status(other, plant, PROMOTE),
        ]
    )

    refusals = [r for r in results if isinstance(r, Refused)]
    assert len(outcomes(results)) == 1, results
    assert [r.rule for r in refusals] == ["plant_changed_meanwhile"]
    assert Sku.objects.filter(plant_id=plant).count() == 1
    assert len(history_of(plant)) == 1


@pytest.mark.usefixtures("ready")
def test_ac12_one_admin_tapping_twice_at_once_promotes_once() -> None:
    admin = make_staff("admin", "admin")
    plant = plant_in("collection", admin.pk)

    results = at_the_same_moment([lambda: change_status(admin, plant, PROMOTE)] * 2)

    done = outcomes(results)
    assert len(done) == 2, results
    assert sorted(o.already_done for o in done) == [False, True]
    assert {o.sku_issued for o in done} == {"PHL001"}
    assert Sku.objects.filter(plant_id=plant).count() == 1
    assert len(history_of(plant)) == 1


@pytest.mark.usefixtures("ready")
def test_ac13_a_rule_the_service_did_not_foresee_saves_nothing() -> None:
    """A check added here stands for any rule the service doesn't know."""
    admin = make_staff("admin", "admin")
    plant = plant_in("collection", admin.pk, notes="blocked")
    run(
        "ALTER TABLE plants ADD CONSTRAINT u12_unforeseen"
        " CHECK (status <> 'portfolio' OR notes <> 'blocked')"
    )
    try:
        got = refusal_of(lambda: change_status(admin, plant, PROMOTE))
    finally:
        run("ALTER TABLE plants DROP CONSTRAINT u12_unforeseen")

    assert (got.rule, got.message) == ("u12_unforeseen", INTERNAL_MESSAGE)
    assert status_of(plant) == ("collection", None)
    assert Sku.objects.count() == 0
    assert history_of(plant) == []
