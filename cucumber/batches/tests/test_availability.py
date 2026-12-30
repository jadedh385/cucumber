"""U5.2 AC1–AC6, AC9, AC10, F11: the availability service (design §4).

`decide` is the rule alone, so AC1's truth table runs on it; everything else
goes through real batches and events. Set-ups are in `available_stock.py`.
"""

import dataclasses
import inspect
import re
import uuid
from itertools import product

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.test.utils import CaptureQueriesContext

from cucumber.batches import availability
from cucumber.batches.availability import (
    SINGLE,
    CountedBatch,
    Sellable,
    SellableDetail,
    SellingUnit,
    Why,
    decide,
    sellable,
    sellable_detail,
)
from cucumber.batches.tests.available_stock import (
    now_status,
    plants_at,
    portfolio,
    quarantined,
    spec_fixture,
    units_of,
)

# U5.8a: vessels count as plants in reports; with no number, one plant each.
from cucumber.batches.tests.conftest import started_old_mg
from cucumber.batches.tests.conftest import started_unnumbered as started
from cucumber.core.tests.rows import make_plant, update
from cucumber.core.tests.stock import (
    log,
    not_allowed,
    refused,
    save,
    subculture_entries,
)
from cucumber.core.tests.trail import as_system
from cucumber.events.models import Event
from cucumber.events.moves import Move, stage_change, transfer
from cucumber.events.services import close, correct, void
from cucumber.events.subculture import release
from cucumber.plants.lifecycle import Move as PlantMove
from cucumber.plants.lifecycle import change_status
from cucumber.plants.tests.conftest import a_change, plant_in
from cucumber.references.fixed import (
    DEFAULT_MIN_SALEABLE_QTY,
    SALEABLE_STAGE,
    CountUnit,
)

pytestmark = pytest.mark.django_db

FOUR_ROLES = ["admin", "supervisor", "tech", "read_only"]


def detail_of(who: User, plant: int, unit: SellingUnit = SINGLE) -> SellableDetail:
    return sellable_detail(who, [plant], unit)[plant]


def intake_of(batch: int) -> int:
    return Event.objects.filter(batch_id=batch, action="intake").get().pk


# ------------------------------------------------------------- AC1: the rule
def expected_why(is_portfolio: bool, meets: bool, counted: bool) -> Why | None:
    if not is_portfolio:
        return Why.NOT_PORTFOLIO
    if not counted:
        return Why.NO_STOCK
    return None if meets else Why.BELOW_MINIMUM


@pytest.mark.parametrize(
    ("is_portfolio", "meets", "counted"), list(product([True, False], repeat=3))
)
def test_ac1_the_truth_table_of_the_three_conditions(
    is_portfolio: bool, meets: bool, counted: bool
) -> None:
    """All 8 rows; three cannot arise from real stock (F8), and still run."""
    units = 10 if meets else 9

    why = decide(is_portfolio, units, minimum=10, counted=int(counted))

    assert why == expected_why(is_portfolio, meets, counted)


def test_ac1_no_counted_batch_is_no_stock_even_with_a_minimum_of_zero() -> None:
    """F8: the third condition still holds if a minimum ever allows 0."""
    assert decide(True, 0, minimum=0, counted=0) is Why.NO_STOCK


def test_ac1_a_portfolio_plant_with_enough_counted_stock_is_available(
    tech: User, user: int
) -> None:
    plant = portfolio(user, minimum=10)
    plants_at(tech, plant, 10)

    found = detail_of(tech, plant)

    assert (found.why, found.sellable.units_available) == (None, 10)
    assert found.is_portfolio is True


def test_ac1_a_collection_plant_with_stock_is_not_in_the_portfolio(
    tech: User, user: int
) -> None:
    plant = plant_in("collection", user)
    plants_at(tech, plant, 10)

    found = detail_of(tech, plant)

    assert (found.why, found.sellable.units_available) == (Why.NOT_PORTFOLIO, 0)
    assert (found.is_portfolio, found.units) == (False, 10)


def test_ac1_a_portfolio_plant_with_no_counted_batch_has_no_stock(
    tech: User, user: int
) -> None:
    plant = portfolio(user)
    plants_at(tech, plant, 10, stage="P2")

    found = detail_of(tech, plant)

    assert (found.why, found.units, found.batches) == (Why.NO_STOCK, 0, ())


def test_ac1_below_the_minimum_is_not_available(tech: User, user: int) -> None:
    plant = portfolio(user, minimum=10)
    plants_at(tech, plant, 9)

    found = detail_of(tech, plant)

    assert (found.why, found.units, found.minimum) == (Why.BELOW_MINIMUM, 9, 10)
    assert found.sellable.units_available == 0


# ------------------------------------------------------- AC2: what counts
def test_ac2_the_spec_s_hand_calculated_fixture(tech: User, user: int) -> None:
    """12 open at P4, 8 quarantined, 5 at P2, minimum 10 → 12, available."""
    plant = portfolio(user, minimum=10)
    twelve, _, _ = spec_fixture(tech, plant)

    found = detail_of(tech, plant)

    assert (found.units, found.minimum, found.why) == (12, 10, None)
    assert found.sellable.units_available == 12
    assert [batch.batch_id for batch in found.batches] == [twelve]


def test_ac2_a_closed_batch_adds_nothing(tech: User, user: int) -> None:
    plant = portfolio(user)
    plants_at(tech, plant, 4)
    emptied = plants_at(tech, plant, 3)
    log(tech, emptied, "out", qty_out=3)
    close(uuid.uuid4(), tech, emptied)

    assert units_of(plant) == 4


def test_ac2_a_voided_batch_adds_nothing(tech: User, admin: User, user: int) -> None:
    plant = portfolio(user)
    plants_at(tech, plant, 4)
    mistaken = plants_at(tech, plant, 7)
    void(admin, intake_of(mistaken), "void_wrong_batch")

    assert units_of(plant) == 4


def test_ac2_a_batch_with_no_stage_adds_nothing(tech: User, user: int) -> None:
    """Design §13: an unstaged Nursery batch never counts."""
    plant = portfolio(user)
    plants_at(tech, plant, 4)
    plants_at(tech, plant, 6, stage=None)

    assert units_of(plant) == 4


@pytest.mark.parametrize("stage", ["P0", "P1", "P2", "A1"])
def test_ac2_a_batch_before_p4_adds_nothing(tech: User, user: int, stage: str) -> None:
    plant = portfolio(user)
    plants_at(tech, plant, 4)
    plants_at(tech, plant, 6, stage=stage)

    assert units_of(plant) == 4


def test_ac2_a_lab_batch_at_p4_counts(tech: User, user: int) -> None:
    """Spec Q4 a: any location; purchased plants enter the Lab at P4 (D-15)."""
    plant = portfolio(user)
    plants_at(tech, plant, 4)
    plants_at(tech, plant, 3, location="lab")

    assert units_of(plant) == 7


def test_ac2_an_open_batch_at_zero_is_not_listed(tech: User, user: int) -> None:
    plant = portfolio(user)
    kept = plants_at(tech, plant, 4)
    emptied = plants_at(tech, plant, 2)
    log(tech, emptied, "out", qty_out=2)

    found = detail_of(tech, plant)

    assert [batch.batch_id for batch in found.batches] == [kept]


def test_ac2_the_batches_listed_add_up_to_the_units(tech: User, user: int) -> None:
    plant = portfolio(user)
    first = plants_at(tech, plant, 9)
    second = plants_at(tech, plant, 3, location="lab")
    spec_fixture(tech, plant)

    found = detail_of(tech, plant)

    assert sum(batch.live_count for batch in found.batches) == found.units == 24
    assert [b.batch_id for b in found.batches][:2] == [first, second]


def test_ac2_a_counted_batch_carries_its_seq_place_stage_and_count(
    tech: User, user: int
) -> None:
    plant = portfolio(user)
    batch = plants_at(tech, plant, 9)

    [found] = detail_of(tech, plant).batches

    assert found == CountedBatch(batch, 1, "nursery", "P4", 9, 9, False)


# ------------------------------------------------------- AC3: count units
def test_ac3_mg_batches_are_never_added_to_plants_and_vessels_are(  # U5.8a
    tech: User, user: int
) -> None:
    plant = portfolio(user)
    plants_at(tech, plant, 4)
    started(tech, plant, stage_code="P4", media_code=None, plants_per_vessel=5)
    started_old_mg(
        tech,
        plant,
        stage_code="P4",
        media_code=None,
        plants_per_vessel=None,
    )

    found = detail_of(tech, plant)

    assert found.units == 4 + 12 * 5
    assert len(found.batches) == 2
    assert found.sellable.is_estimate is True


def test_u5_8a_a_vessel_selling_unit_finds_no_p_stage_vessels(
    tech: User, user: int
) -> None:
    """P4 vessels are in plants now; a flask unit is D-23's to design (§13)."""
    plant = portfolio(user)
    plants_at(tech, plant, 4)
    started(tech, plant, stage_code="P4", media_code=None, plants_per_vessel=5)

    by_vessel = SellingUnit(CountUnit.VESSEL, 1, SALEABLE_STAGE)

    assert units_of(plant, by_vessel) == 0
    assert units_of(plant) == 4 + 12 * 5


def test_u5_8a_plants_per_vessel_changes_the_plants_figure(
    tech: User, user: int
) -> None:
    plant = portfolio(user)
    vessels = started(tech, plant, stage_code="P4", media_code=None)
    before = units_of(plant)
    with as_system():
        update("batches", vessels, {"plants_per_vessel": 40})

    assert before == 12  # no number: one plant a vessel
    assert units_of(plant) == 12 * 40


# ------------------------------------------------------------ AC4: minimum
def test_ac4_the_plant_s_own_minimum_is_used(tech: User, user: int) -> None:
    plant = portfolio(user, minimum=13)
    plants_at(tech, plant, 12)

    assert detail_of(tech, plant).minimum == 13
    assert units_of(plant) == 0


def test_ac4_with_no_minimum_of_its_own_the_default_of_one_is_used(
    tech: User, user: int
) -> None:
    plant = portfolio(user)
    plants_at(tech, plant, 1)

    assert DEFAULT_MIN_SALEABLE_QTY == 1
    assert detail_of(tech, plant).minimum == 1
    assert units_of(plant) == 1


def test_ac4_the_minimum_is_compared_in_base_units_before_dividing(
    tech: User, user: int
) -> None:
    """12 plants ≥ 10, so 2 bags of 5; compared after dividing, 2 < 10 would fail."""
    plant = portfolio(user, minimum=10)
    plants_at(tech, plant, 12)

    bag_of_five = SellingUnit(CountUnit.PLANT, 5, SALEABLE_STAGE)

    assert units_of(plant, bag_of_five) == 2


# ---------------------------------------------------------- AC5: per unit
@pytest.mark.parametrize(("units", "expected"), [(12, 2), (10, 2), (9, 1), (4, 0)])
def test_ac5_available_is_units_divided_by_the_selling_unit_rounded_down(
    tech: User, user: int, units: int, expected: int
) -> None:
    plant = portfolio(user)
    plants_at(tech, plant, units)

    bag_of_five = SellingUnit(CountUnit.PLANT, 5, SALEABLE_STAGE)

    assert units_of(plant, bag_of_five) == expected


def test_ac5_the_single_selling_unit_is_one_plant_from_p4() -> None:
    assert SINGLE == SellingUnit(CountUnit.PLANT, 1, "P4")


@pytest.mark.parametrize("per_unit", [0, -1])
def test_a_selling_unit_of_fewer_than_one_is_a_value_error(per_unit: int) -> None:
    with pytest.raises(ValueError, match="per_unit"):
        SellingUnit(CountUnit.PLANT, per_unit, SALEABLE_STAGE)


def test_a_selling_unit_of_an_unknown_count_unit_is_a_value_error() -> None:
    with pytest.raises(ValueError, match="count_unit"):
        SellingUnit("box", 1, SALEABLE_STAGE)  # type: ignore[arg-type]


def test_a_selling_unit_from_an_unknown_stage_is_refused(tech: User, user: int) -> None:
    plant = portfolio(user)
    with refused("list_item_unknown"):
        units_of(plant, SellingUnit(CountUnit.PLANT, 1, "P5"))


# ------------------------------------------- AC6: the next answer reflects it
def test_ac6_an_intake_adds(tech: User, user: int) -> None:
    plant = portfolio(user)
    assert units_of(plant) == 0

    plants_at(tech, plant, 5)

    assert units_of(plant) == 5


def test_ac6_a_subculture_takes_from_the_parent(tech: User, user: int) -> None:
    plant = portfolio(user)
    parent = plants_at(tech, plant, 20, location="lab")
    assert units_of(plant) == 20

    save(tech, *subculture_entries(parent, plant))  # 3 used; children at P2

    assert units_of(plant) == 17


def test_ac6_a_count_restates(tech: User, user: int) -> None:
    plant = portfolio(user)
    batch = plants_at(tech, plant, 10)

    log(tech, batch, "count", counted_qty=8)

    assert units_of(plant) == 8


def test_ac6_a_move_to_a_nursery_batch_at_p2_takes_away(tech: User, user: int) -> None:
    plant = portfolio(user)
    batch = plants_at(tech, plant, 10, location="lab")

    transfer(uuid.uuid4(), tech, batch, Move(4, None, "P2", None))

    assert units_of(plant) == 6


def test_ac6_a_stage_change_to_p4_adds(tech: User, user: int) -> None:
    plant = portfolio(user)
    batch = plants_at(tech, plant, 10, stage="P2")
    assert units_of(plant) == 0

    stage_change(uuid.uuid4(), tech, batch, "P4")

    assert units_of(plant) == 10


def test_ac6_a_sale_takes_away(tech: User, user: int) -> None:
    plant = portfolio(user)
    batch = plants_at(tech, plant, 10)

    log(tech, batch, "sale", qty_out=2, sale_channel="shopify", order_id="A-1")

    assert units_of(plant) == 8


def test_ac6_a_quarantine_takes_away_and_a_release_gives_back(
    tech: User, supervisor: User, user: int
) -> None:
    plant = portfolio(user)
    batch = plants_at(tech, plant, 10)

    held = quarantined(tech, batch, 3)
    assert units_of(plant) == 7

    release(uuid.uuid4(), supervisor, held)
    assert units_of(plant) == 10


def test_ac6_a_void_takes_away(tech: User, admin: User, user: int) -> None:
    plant = portfolio(user)
    batch = plants_at(tech, plant, 10)

    void(admin, intake_of(batch), "void_wrong_batch")

    assert units_of(plant) == 0


def test_ac6_a_correction_restates(tech: User, admin: User, user: int) -> None:
    plant = portfolio(user)
    batch = plants_at(tech, plant, 10)

    correct(admin, intake_of(batch), "correction_wrong_quantity", qty_in=15)

    assert units_of(plant) == 15


def test_ac6_promoting_to_the_portfolio_makes_it_available(
    tech: User, admin: User, user: int
) -> None:
    plant = plant_in("collection", user)
    plants_at(tech, plant, 10)
    assert units_of(plant) == 0

    change_status(admin, plant, a_change(PlantMove.PROMOTE, "collection"))

    assert units_of(plant) == 10


def test_ac6_demoting_from_the_portfolio_takes_it_off_sale(
    tech: User, admin: User, user: int
) -> None:
    """Retiring needs every batch closed first, so the answer is already 0;
    Demote is the move that takes stock off sale (design §15)."""
    plant = portfolio(user)
    plants_at(tech, plant, 10)
    assert units_of(plant) == 10

    change_status(admin, plant, a_change(PlantMove.DEMOTE, "portfolio"))

    assert units_of(plant) == 0


def test_ac6_nothing_is_cached_in_the_module() -> None:
    """F10: no `lru_cache`, `@cache`, `cached_property` or Django cache."""
    source = inspect.getsource(availability)

    assert not re.search(r"lru_cache|@cache|cached_property|core\.cache", source)


# ------------------------------------------------------------ AC9: who sees
def test_ac9_the_number_only_answer_has_no_other_field() -> None:
    fields = {field.name for field in dataclasses.fields(Sellable)}

    assert fields == {"plant_id", "selling_unit", "units_available", "is_estimate"}


def test_ac9_sellable_returns_only_the_number_only_type(tech: User, user: int) -> None:
    plant = portfolio(user)
    plants_at(tech, plant, 5)

    found = sellable([plant])

    assert found == {plant: Sellable(plant, SINGLE, 5)}
    assert type(found[plant]) is Sellable


def test_ac9_sellable_takes_no_user() -> None:
    assert "user" not in " ".join(inspect.signature(sellable).parameters)


@pytest.mark.parametrize("person", FOUR_ROLES)
def test_ac9_every_role_sees_the_detail(
    person: str, user: int, request: pytest.FixtureRequest
) -> None:
    who: User = request.getfixturevalue(person)
    plant = portfolio(user)

    found = detail_of(who, plant)

    assert found.sellable == Sellable(plant, SINGLE, 0)


def test_ac9_no_role_is_refused_the_detail_before_any_availability_query(
    no_role: User, user: int
) -> None:
    plant = portfolio(user)

    with CaptureQueriesContext(connection) as queries, not_allowed():
        sellable_detail(no_role, [plant])

    assert len(queries) == 1  # `require` reads the person's standing


def test_ac9_a_switched_off_account_is_refused_the_detail(
    deactivated_tech: User, user: int
) -> None:
    plant = portfolio(user)

    with not_allowed("account_not_active"):
        sellable_detail(deactivated_tech, [plant])


# ----------------------------------------------- AC10: reasons, not errors
@pytest.mark.parametrize("status", ["retired", "voided", "candidate", "collection"])
def test_ac10_a_plant_not_in_the_portfolio_is_not_available_with_its_reason(
    tech: User, user: int, status: str
) -> None:
    plant = portfolio(user)
    plants_at(tech, plant, 10)
    now_status(plant, status)

    found = detail_of(tech, plant)

    assert (found.sellable.units_available, found.why) == (0, Why.NOT_PORTFOLIO)
    assert units_of(plant) == 0


def test_ac10_a_plant_with_no_batch_at_all_has_no_stock(tech: User, user: int) -> None:
    plant = portfolio(user)

    found = detail_of(tech, plant)

    assert (found.sellable.units_available, found.why) == (0, Why.NO_STOCK)


def test_ac10_an_unknown_plant_id_is_refused(tech: User, user: int) -> None:
    plant = portfolio(user)

    with refused("id_not_found"):
        sellable([plant, plant + 1000])
    with refused("id_not_found"):
        sellable_detail(tech, [plant + 1000])


def test_an_empty_list_is_an_empty_answer(tech: User) -> None:
    assert sellable([]) == {}
    assert sellable_detail(tech, []) == {}


def test_each_plant_asked_for_gets_its_own_answer(tech: User, user: int) -> None:
    first = portfolio(user)
    second = portfolio(user, sku="PHL005", full_name="Second")
    plants_at(tech, first, 3)
    plants_at(tech, second, 7)

    found = sellable([first, second, first])

    assert {k: v.units_available for k, v in found.items()} == {first: 3, second: 7}


# ---------------------------------------------- F11: queries per call, not plant
def many_plants(tech: User, user: int, how_many: int) -> list[int]:
    """`how_many` Portfolio plants; the first three hold stock."""
    plants = [
        portfolio(user, sku=f"PHL{100 + n:03d}", full_name=f"Sold {n}")
        for n in range(3)
    ]
    plants += [make_plant(user, full_name=f"Kept {n}") for n in range(how_many - 3)]
    for plant in plants[:3]:
        plants_at(tech, plant, 4)
    return plants


@pytest.mark.parametrize("how_many", [5, 300])
def test_f11_sellable_is_four_queries_whatever_the_number_of_plants(
    tech: User, user: int, how_many: int
) -> None:
    plants = many_plants(tech, user, how_many)

    with CaptureQueriesContext(connection) as queries:
        sellable(plants)

    assert len(queries) <= 4  # the fourth asks if reservations are on (U5.7)


@pytest.mark.parametrize("how_many", [5, 300])
def test_f11_sellable_detail_is_five_queries_whatever_the_number_of_plants(
    tech: User, user: int, how_many: int
) -> None:
    plants = many_plants(tech, user, how_many)

    with CaptureQueriesContext(connection) as queries:
        sellable_detail(tech, plants)

    assert len(queries) <= 5
