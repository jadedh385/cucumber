"""U5.8b F1–F5, design §4.1, §4.2, §6, §10: transfers across count units.

The vessel source is PHL004's Lab batch from `started`: 24 vessels in
Magenta boxes at P2, 5 plants a vessel. The plant batches count plants in
4-inch pots in the Nursery at A1.

Contracts fixed here (where §4 left them open):

- `Move.qty_in` is the number in when the unit changes; `Move.count_unit`,
  `Move.container_type_code` and `Move.plants_per_vessel` are a new batch's
  and only when it changes unit. On a same-unit move all four are `None`:
  the page turns "Counts: the source's unit" into `None` before the service.
- `may_change_unit(source)`, `accepts_unit(source, unit)` and
  `per_vessel(source)` read only the batch row.

Red until G3: the three helpers raise `NotImplementedError("U5.8b G3")`, the
service ignores the new `Move` fields and the new words don't exist.
"""

import uuid
from typing import Any

import pytest
from django.contrib.auth.models import User

from cucumber.batches.models import Batch
from cucumber.batches.services import START_QTY_MAX
from cucumber.batches.tests.conftest import counted_as, started
from cucumber.batches.tests.growth_measured import started_on
from cucumber.core.refusals import MESSAGES, Refused
from cucumber.core.tests.stock import days_ago, live_count, log
from cucumber.events.models import Event
from cucumber.events.moves import (
    accepts_unit,
    check_destination,
    destinations,
    may_change_unit,
    per_vessel,
)
from cucumber.events.services import correct, void
from cucumber.events.tests.test_move_services import (
    CORRECTION_REASON,
    VOID_REASON,
    a_move,
    made_by,
    refused_move,
    run_transfer,
)
from cucumber.events.tests.test_subculture_services import everything
from cucumber.references.lists import ListName
from cucumber.references.tests.support import switched_off

pytestmark = pytest.mark.django_db

NEW_WORDS = {
    "transfer_other_unit": (
        "That batch counts {theirs}; this one counts {ours}."
        " Only plants and vessels can move into each other."
    ),
    "transfer_unit_fields_unused": (
        "Counts, Container type and the in-number are only for plants and"
        " vessels moving into each other."
    ),
    "transfer_fix_across_units": (
        "This transfer changed the count unit. Void it and enter it again."
    ),
}


# ------------------------------------------------------------------ helpers
def to_plants(**overrides: Any) -> Any:
    """10 vessels into a new Nursery batch of 48 plants in 4-inch pots at A1."""
    values: dict[str, Any] = {
        "count_unit": "plant",
        "container_type_code": "pot_4in",
        "qty_in": 48,
        **overrides,
    }
    return a_move(**values)


def to_vessels(**overrides: Any) -> Any:
    """30 plants into a new Lab batch of 6 Magenta boxes at P2, about 5 each."""
    values: dict[str, Any] = {
        "qty": 30,
        "stage_code": "P2",
        "media_code": "M001",
        "count_unit": "vessel",
        "container_type_code": "magenta_box",
        "qty_in": 6,
        "plants_per_vessel": 5,
        **overrides,
    }
    return a_move(**values)


def plants_batch(by: User, plant: int, qty: int = 25, **overrides: Any) -> int:
    """Plants in 4-inch pots in the Nursery at A1."""
    values: dict[str, Any] = {
        "location_code": "nursery",
        "stage_code": "A1",
        "count_unit": "plant",
        "container_type_code": "pot_4in",
        "plants_per_vessel": None,
        "qty": qty,
        **overrides,
    }
    return started(by, plant, **values)


def unsaved(count_unit: str, stage: str) -> Batch:
    return Batch(count_unit=count_unit, stage_id=stage)


def events_of(operation: uuid.UUID) -> list[Event]:
    return list(Event.objects.filter(operation_id=operation).order_by("id"))


@pytest.fixture
def source(tech: User, plant: int) -> int:
    """PHL004 · B001 in the Lab: 24 vessels at P2, about 5 plants each."""
    return started(tech, plant, qty=24)


@pytest.fixture
def plants(tech: User, plant: int, source: int) -> int:
    """An open Nursery batch of the same plant: 25 plants at A1."""
    return plants_batch(tech, plant)


@pytest.fixture
def plant_source(tech: User, plant: int) -> int:
    """A Nursery batch of 40 plants at A1, to move back into the Lab."""
    return plants_batch(tech, plant, qty=40)


@pytest.fixture
def vessel_lot(tech: User, plant: int) -> int:
    """A seed lot counted in vessels: S0, 10 vessels, no number."""
    return started(
        tech,
        plant,
        stage_code="S0",
        count_unit="vessel",
        plants_per_vessel=None,
        qty=10,
    )


@pytest.fixture
def mg_lot(tech: User, plant: int) -> int:
    return started(
        tech,
        plant,
        stage_code="S0",
        count_unit="mg",
        plants_per_vessel=None,
        qty=400,
    )


# ------------------------------------------------------------ the words (§6)
@pytest.mark.parametrize(("rule", "words"), NEW_WORDS.items())
def test_s6_each_new_rule_has_its_words(rule: str, words: str) -> None:
    assert MESSAGES[rule] == words


# -------------------------------------------------------------- the rule (F1)
@pytest.mark.parametrize(
    ("unit", "stage", "may"),
    [
        ("plant", "A1", True),
        ("plant", "P4", True),
        ("vessel", "P2", True),
        ("vessel", "A1", True),
        ("vessel", "S0", False),
        ("mg", "S0", False),
        ("seed", "S0", False),
    ],
)
def test_f1_may_change_unit_is_plants_or_vessels_outside_s0(
    unit: str, stage: str, may: bool
) -> None:
    assert may_change_unit(unsaved(unit, stage)) is may


@pytest.mark.parametrize(
    ("unit", "stage", "accepted"),
    [
        ("plant", "A1", {"plant", "vessel"}),
        ("vessel", "P2", {"plant", "vessel"}),
        ("vessel", "S0", {"vessel"}),
        ("mg", "S0", {"mg"}),
        ("seed", "S0", {"seed"}),
    ],
)
def test_f1_accepts_unit_over_every_source_and_destination_unit(
    unit: str, stage: str, accepted: set[str]
) -> None:
    source = unsaved(unit, stage)

    found = {u for u in ("plant", "vessel", "mg", "seed") if accepts_unit(source, u)}

    assert found == accepted


def test_f1_a_seed_lot_s_new_batch_never_changes_unit_by_a_hand_made_post(
    tech: User, mg_lot: int
) -> None:
    """Review HIGH: `check_new_batch` returns early for a seed lot, so the unit
    is checked first, in `check_transfer`."""
    move = a_move(qty=10, count_unit="vessel", qty_in=2, stage_code=None)

    refused_move(tech, mg_lot, move, "transfer_other_unit")


def test_f1_a_seed_lot_never_joins_a_plant_batch(
    tech: User, plant: int, mg_lot: int
) -> None:
    move = a_move(qty=10, destination_id=plants_batch(tech, plant), qty_in=2)

    refused_move(tech, mg_lot, move, "transfer_other_unit")


def test_f1_an_s0_vessel_lot_never_becomes_plants(
    tech: User, plant: int, vessel_lot: int
) -> None:
    refused_move(
        tech, vessel_lot, to_plants(qty=2, stage_code=None), "transfer_other_unit"
    )
    refused_move(
        tech,
        vessel_lot,
        a_move(qty=2, destination_id=plants_batch(tech, plant), qty_in=10),
        "transfer_other_unit",
    )


@pytest.mark.parametrize("unit", ["mg", "seed"])
def test_f1_plants_never_go_into_mg_or_seeds(
    tech: User, plant_source: int, unit: str
) -> None:
    """A whole new Lab batch, so only the unit rule can refuse it."""
    move = a_move(count_unit=unit, qty_in=5, stage_code="P2", media_code="M001")

    refused_move(tech, plant_source, move, "transfer_other_unit")


def test_f1_the_other_unit_words_name_both_units(
    tech: User, plant: int, vessel_lot: int
) -> None:
    move = a_move(qty=2, destination_id=plants_batch(tech, plant), qty_in=10)

    with pytest.raises(Refused) as caught:
        run_transfer(tech, vessel_lot, move)

    assert caught.value.message == (
        "That batch counts plants; this one counts vessels."
        " Only plants and vessels can move into each other."
    )


# ------------------------------------------------------ vessels → plants (F2)
def test_f2_vessels_become_a_new_plant_batch_with_the_typed_number(
    tech: User, source: int, plant: int
) -> None:
    operation = run_transfer(tech, source, to_plants())

    new = made_by(operation)
    out, into = events_of(operation)
    assert (out.batch_id, out.qty_out, into.batch_id, into.qty_in) == (
        source,
        10,
        new.pk,
        48,
    )
    assert counted_as(new.pk) == ("plant", "pot_4in", None)
    assert (live_count(source), new.live_count) == (14, 48)
    assert (new.location_id, new.stage_id, new.parent_batch_id) == (
        "nursery",
        "A1",
        source,
    )
    assert counted_as(source) == ("vessel", "magenta_box", 5)


def test_f2_vessels_join_an_existing_plant_batch(
    tech: User, source: int, plants: int
) -> None:
    operation = run_transfer(tech, source, a_move(destination_id=plants, qty_in=48))

    assert (live_count(source), live_count(plants)) == (14, 73)
    assert Batch.objects.filter(created_operation_id=operation).count() == 0
    assert counted_as(plants) == ("plant", "pot_4in", None)


@pytest.mark.parametrize("qty_in", [None, 0, -1, START_QTY_MAX + 1])
def test_f2_a_missing_or_bad_in_number_is_refused(
    tech: User, source: int, plants: int, qty_in: int | None
) -> None:
    refused_move(tech, source, to_plants(qty_in=qty_in), "log_qty_range")
    refused_move(
        tech, source, a_move(destination_id=plants, qty_in=qty_in), "log_qty_range"
    )


def test_f2_the_take_is_still_checked_in_the_source_s_unit(
    tech: User, source: int
) -> None:
    with pytest.raises(Refused) as caught:
        run_transfer(tech, source, to_plants(qty=25, qty_in=100))

    assert caught.value.message == "Only 24 vessels left."
    refused_move(tech, source, to_plants(qty=25, qty_in=100), "log_more_than_left")


def test_f2_the_sum_of_live_counts_changes_by_the_difference(
    tech: User, source: int
) -> None:
    before = sum(Batch.objects.values_list("live_count", flat=True))

    run_transfer(tech, source, to_plants())

    assert sum(Batch.objects.values_list("live_count", flat=True)) == before - 10 + 48


# ------------------------------------------------------ plants → vessels (F2)
def test_f2_plants_become_a_new_vessel_batch_with_its_number(
    tech: User, plant_source: int
) -> None:
    operation = run_transfer(tech, plant_source, to_vessels())

    new = made_by(operation)
    out, into = events_of(operation)
    assert (out.qty_out, into.qty_in) == (30, 6)
    assert counted_as(new.pk) == ("vessel", "magenta_box", 5)
    assert (live_count(plant_source), new.live_count) == (10, 6)
    assert (new.location_id, new.stage_id) == ("lab", "P2")
    assert into.media_code_id == "M001"


def test_f2_plants_into_new_vessels_need_no_number(
    tech: User, plant_source: int
) -> None:
    operation = run_transfer(tech, plant_source, to_vessels(plants_per_vessel=None))

    assert counted_as(made_by(operation).pk) == ("vessel", "magenta_box", None)


def test_f2_plants_join_an_existing_vessel_batch(
    tech: User, plant_source: int, source: int
) -> None:
    run_transfer(
        tech,
        plant_source,
        a_move(qty=30, destination_id=source, qty_in=6),
    )

    assert (live_count(plant_source), live_count(source)) == (10, 30)
    assert counted_as(source) == ("vessel", "magenta_box", 5)


def test_f2_plants_never_join_an_s0_vessel_lot(
    tech: User, plant_source: int, vessel_lot: int
) -> None:
    refused_move(
        tech,
        plant_source,
        a_move(qty=30, destination_id=vessel_lot, qty_in=6),
        "transfer_seed_lot",
    )


def test_f2_plants_into_vessels_need_the_vessels_in(
    tech: User, plant_source: int
) -> None:
    refused_move(tech, plant_source, to_vessels(qty_in=None), "log_qty_range")


@pytest.mark.parametrize("number", [0, 10_001])
def test_f2_a_new_vessel_batch_s_number_is_checked(
    tech: User, plant_source: int, number: int
) -> None:
    refused_move(
        tech,
        plant_source,
        to_vessels(plants_per_vessel=number),
        "batch_estimate_vessel_only",
    )


def test_f2_a_new_plant_batch_takes_no_number(tech: User, source: int) -> None:
    refused_move(
        tech, source, to_plants(plants_per_vessel=5), "batch_estimate_vessel_only"
    )


# ------------------------------------------- fields that don't apply (F2, F3)
@pytest.mark.parametrize(
    "extra",
    [
        {"qty_in": 10},
        {"count_unit": "vessel"},
        {"container_type_code": "tray"},
        {"plants_per_vessel": 4},
    ],
)
def test_f3_a_same_unit_move_takes_none_of_the_unit_fields(
    tech: User, source: int, extra: dict[str, Any]
) -> None:
    """Review MEDIUM: a hand-made POST can't change a container on a same-unit
    move. The page sends `count_unit=None` when Counts is the source's unit."""
    refused_move(tech, source, a_move(**extra), "transfer_unit_fields_unused")


@pytest.mark.parametrize(
    "extra",
    [
        {"count_unit": "plant"},
        {"container_type_code": "tray"},
        {"plants_per_vessel": 4},
    ],
)
def test_f3_an_existing_destination_takes_no_new_batch_fields(
    tech: User, source: int, plants: int, extra: dict[str, Any]
) -> None:
    move = a_move(destination_id=plants, qty_in=48, **extra)

    refused_move(tech, source, move, "transfer_unit_fields_unused")


def test_f3_a_same_unit_existing_move_takes_no_in_number(
    tech: User, plant: int, source: int
) -> None:
    nursery = started(tech, plant, location_code="nursery", stage_code="A1", qty=40)

    refused_move(
        tech,
        source,
        a_move(destination_id=nursery, qty_in=10),
        "transfer_unit_fields_unused",
    )


# ------------------------------------------------- a new batch's container (F3)
def test_f3_a_switched_off_container_is_refused(tech: User, source: int) -> None:
    switched_off(ListName.CONTAINER_TYPES, "pot_4in")

    refused_move(tech, source, to_plants(), "list_item_inactive")


def test_f3_an_unknown_container_is_refused(tech: User, source: int) -> None:
    refused_move(
        tech, source, to_plants(container_type_code="bucket"), "list_item_unknown"
    )


def test_f3_no_container_keeps_the_source_s(tech: User, source: int) -> None:
    operation = run_transfer(tech, source, to_plants(container_type_code=None))

    assert counted_as(made_by(operation).pk) == ("plant", "magenta_box", None)


def test_f3_a_vessel_batch_kept_in_vessels_copies_container_and_number(
    tech: User, source: int
) -> None:
    operation = run_transfer(tech, source, a_move())

    assert counted_as(made_by(operation).pk) == ("vessel", "magenta_box", 5)
    assert made_by(operation).live_count == 10


# --------------------------------------------------- the prefill's factor (F2)
@pytest.mark.parametrize(("number", "factor"), [(5, 5), (None, 1)])
def test_f2_per_vessel_is_the_plants_figure_of_one_vessel(
    tech: User, plant: int, number: int | None, factor: int
) -> None:
    batch = Batch.objects.get(pk=started(tech, plant, plants_per_vessel=number))

    assert per_vessel(batch) == factor


# ---------------------------------------------------------- correcting (F4)
@pytest.fixture
def deflasked(tech: User, plant: int) -> tuple[int, uuid.UUID]:
    """A source dated 3 days ago: 10 of its 24 vessels became 48 plants
    yesterday, so the transfer's date can still move a day back."""
    source = started_on(tech, plant, 3, qty=24)
    operation = run_transfer(tech, source, to_plants(occurred_at=days_ago(1, 9)))
    return source, operation


@pytest.mark.parametrize(("side", "change"), [(0, {"qty_out": 8}), (1, {"qty_in": 40})])
def test_f4_a_quantity_fix_of_a_cross_unit_transfer_is_refused(
    supervisor: User,
    deflasked: tuple[int, uuid.UUID],
    side: int,
    change: dict[str, Any],
) -> None:
    _, operation = deflasked
    target = events_of(operation)[side]
    before = everything()

    with pytest.raises(Refused) as caught:
        correct(supervisor, target.pk, CORRECTION_REASON, **change)

    assert caught.value.rule == "transfer_fix_across_units"
    assert everything() == before


def test_f4_a_date_fix_of_a_cross_unit_transfer_moves_both_sides(
    supervisor: User, deflasked: tuple[int, uuid.UUID]
) -> None:
    source, operation = deflasked
    out, into = events_of(operation)
    moved = days_ago(2, 9)

    correct(supervisor, into.pk, CORRECTION_REASON, occurred_at=moved)

    for side in (out, into):
        effective = Event.objects.effective_events(side.batch_id)
        [now] = [each for each in effective if each.id == side.pk]
        assert now.occurred_at == moved
    assert (live_count(source), live_count(into.batch_id)) == (14, 48)


def test_f4_voiding_a_cross_unit_transfer_removes_both_sides_and_the_batch(
    supervisor: User, deflasked: tuple[int, uuid.UUID]
) -> None:
    source, operation = deflasked
    new = made_by(operation)

    void(supervisor, events_of(operation)[0].pk, VOID_REASON)

    assert live_count(source) == 24
    assert Batch.objects.get(pk=new.pk).status == "voided"


def test_f4_a_quantity_fix_of_a_same_unit_transfer_still_pairs(
    tech: User, supervisor: User, source: int, plant: int
) -> None:
    nursery = started(tech, plant, location_code="nursery", stage_code="A1", qty=40)
    operation = run_transfer(tech, source, a_move(destination_id=nursery))

    correct(supervisor, events_of(operation)[0].pk, CORRECTION_REASON, qty_out=6)

    assert (live_count(source), live_count(nursery)) == (18, 46)


# ------------------------------------------------------ destinations (F5)
@pytest.fixture
def batches_at_both_places(tech: User, plant: int) -> dict[str, int]:
    """One of each kind at each place, all of one plant."""
    return {
        "lab-vessels": started(tech, plant, qty=24),
        "lab-plants": plants_batch(tech, plant, location_code="lab", stage_code="P4"),
        "lab-vessel-lot": started(
            tech, plant, stage_code="S0", plants_per_vessel=None, qty=5
        ),
        "lab-mg-lot": started(
            tech, plant, stage_code="S0", count_unit="mg", plants_per_vessel=None
        ),
        "nursery-vessels": started(
            tech, plant, location_code="nursery", stage_code="A1", qty=40
        ),
        "nursery-plants": plants_batch(tech, plant),
        "nursery-vessel-lot": started(
            tech,
            plant,
            location_code="nursery",
            stage_code="S0",
            plants_per_vessel=None,
            qty=5,
        ),
        "nursery-mg-lot": started(
            tech,
            plant,
            location_code="nursery",
            stage_code="S0",
            count_unit="mg",
            plants_per_vessel=None,
        ),
    }


@pytest.mark.parametrize(
    ("source", "listed"),
    [
        ("lab-vessels", {"nursery-vessels", "nursery-plants"}),
        ("nursery-plants", {"lab-vessels", "lab-plants"}),
        ("lab-plants", {"nursery-vessels", "nursery-plants"}),
        ("lab-vessel-lot", {"nursery-vessel-lot"}),
        ("lab-mg-lot", {"nursery-mg-lot"}),
    ],
)
def test_f5_destinations_list_the_other_unit_only_for_plants_and_vessels(
    batches_at_both_places: dict[str, int], source: str, listed: set[str]
) -> None:
    named = {pk: name for name, pk in batches_at_both_places.items()}
    batch = Batch.objects.get(pk=batches_at_both_places[source])

    found = {named[pk] for pk in destinations(batch).values_list("pk", flat=True)}

    assert found == listed


@pytest.mark.parametrize(
    "source", ["lab-vessels", "nursery-plants", "lab-vessel-lot", "lab-mg-lot"]
)
def test_f5_destinations_are_exactly_what_the_service_accepts(
    batches_at_both_places: dict[str, int], source: str
) -> None:
    batch = Batch.objects.get(pk=batches_at_both_places[source])
    accepted = set()
    for pk in batches_at_both_places.values():
        other = Batch.objects.get(pk=pk)
        try:
            check_destination(batch, other, None)
        except Refused:
            continue
        if accepts_unit(batch, other.count_unit):
            accepted.add(pk)

    assert set(destinations(batch).values_list("pk", flat=True)) == accepted


def test_f5_a_listed_plant_batch_saves(tech: User, source: int, plants: int) -> None:
    [listed] = destinations(Batch.objects.get(pk=source)).filter(count_unit="plant")

    run_transfer(tech, source, a_move(destination_id=listed.pk, qty_in=50))

    assert live_count(plants) == 75


# ------------------------------------------------------------- after (F7)
def test_f7_later_entries_on_the_new_plant_batch_count_in_plants(
    tech: User, source: int
) -> None:
    operation = run_transfer(tech, source, to_plants())
    new = made_by(operation).pk

    log(tech, new, "out", qty_out=3)

    assert live_count(new) == 45
