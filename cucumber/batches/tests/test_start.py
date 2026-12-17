"""U1.3 AC1, AC2, AC4, AC6–AC10, AC20, G0 Q3, design §4.1, §4.2: `start_batch`.

A batch starts with its opening Intake in one transaction, on a plant that
is held: Collection or Portfolio, or a Candidate with a source, which becomes
Collection in the same transaction (Q3 a). A Retired or Voided plant takes
no batch. Every refusal leaves nothing written.

Red until G3: `start_batch` and `take_new_batches` are stubs.
"""

import uuid

import pytest
from django.contrib.auth.models import User

from cucumber.batches.services import PLANTS_PER_VESSEL_MAX, START_QTY_MAX, start_batch
from cucumber.batches.tests.conftest import (
    NOT_WORKERS,
    VOID_REASON,
    WORKERS,
    a_start,
    batch_of,
    counted_as,
    plant_status,
    refusal_of,
    started,
    written,
)
from cucumber.core.audit import Reason
from cucumber.core.refusals import MESSAGES
from cucumber.core.tests.rows import insert
from cucumber.core.tests.stock import not_allowed, refused
from cucumber.core.tests.trail import (
    NO_LONGER_USED,
    as_system,
    audit_mark,
    audit_rows_since,
)
from cucumber.events.models import Event
from cucumber.events.services import void
from cucumber.ids.formats import plant_id
from cucumber.plants.models import PlantStatusChange
from cucumber.plants.tests.conftest import plant_in

pytestmark = pytest.mark.django_db


@pytest.fixture
def held(user: int) -> int:
    """A Collection plant."""
    return plant_in("collection", user)


# ------------------------------------------------------ what is saved (AC6)
def test_ac6_a_start_saves_the_batch_and_its_intake_together(
    tech: User, held: int
) -> None:
    operation = uuid.uuid4()

    saved = start_batch(operation, tech, held, a_start())

    [made] = saved.batch_ids
    batch = batch_of(made)
    assert (batch.plant_id, batch.origin, batch.parent_batch_id) == (
        held,
        "intake",
        None,
    )
    assert (batch.location_id, batch.stage_id, batch.status) == ("lab", "P2", "open")
    assert counted_as(made) == (
        "vessel",
        "magenta_box",
        5,
    )
    assert batch.live_count == 12
    [intake] = Event.objects.filter(batch_id=made)
    assert (intake.action, intake.qty_in, intake.operation_id) == (
        "intake",
        12,
        operation,
    )
    assert intake.stage_to_id == "P2"
    assert batch.created_operation_id == operation


def test_ac6_a_double_tap_saves_once(tech: User, held: int) -> None:
    operation = uuid.uuid4()

    first = start_batch(operation, tech, held, a_start())
    again = start_batch(operation, tech, held, a_start())

    assert again.already_saved
    assert again.batch_ids == first.batch_ids
    assert written() == (1, 1)


# ------------------------------------------------------------ stage (AC1)
def test_ac1_a_lab_batch_without_a_stage_is_refused(tech: User, held: int) -> None:
    with refused("batch_lab_needs_stage"):
        started(tech, held, stage_code=None)

    assert written() == (0, 0)


def test_ac1_a_nursery_batch_may_leave_the_stage_blank(tech: User, held: int) -> None:
    batch = started(tech, held, location_code="nursery", stage_code=None)

    assert batch_of(batch).stage_id is None


# --------------------------------------------------------- the plant (AC2)
@pytest.mark.parametrize("status", ["collection", "portfolio"])
def test_ac2_a_held_plant_takes_any_number_of_batches(
    tech: User, user: int, status: str
) -> None:
    plant = plant_in(status, user)

    started(tech, plant)
    started(tech, plant)

    assert written() == (2, 2)
    assert plant_status(plant) == status


@pytest.mark.parametrize(
    ("status", "label"), [("retired", "Retired"), ("voided", "Voided")]
)
def test_ac2_a_retired_or_voided_plant_takes_no_batch(
    tech: User, user: int, status: str, label: str
) -> None:
    plant = plant_in(status, user)

    refusal = refusal_of(lambda: started(tech, plant))

    assert refusal.rule == "plant_takes_no_batch"
    assert refusal.message == (
        f"{plant_id(plant)} is {label}, so it can't have an open batch."
        " Bring it back first."
    )
    assert written() == (0, 0)


def test_f7_an_unknown_plant_is_refused(tech: User) -> None:
    with refused("plant_not_found"):
        started(tech, 999_999)

    assert written() == (0, 0)


# ------------------------------------------------ a Candidate's first batch (Q3)
def test_q3_a_candidate_with_a_source_becomes_collection(tech: User, user: int) -> None:
    plant = plant_in("candidate", user)
    mark = audit_mark()

    started(tech, plant)

    assert plant_status(plant) == "collection"
    [change] = PlantStatusChange.objects.filter(plant_id=plant)
    assert (change.from_status, change.to_status) == ("candidate", "collection")
    assert (change.changed_by_id, change.reason) == (tech.pk, "first batch")
    assert change.sku_assigned is None
    [row] = audit_rows_since(mark, "plants")
    assert row.actor_id == tech.pk
    assert row.before is not None and row.after is not None
    assert (row.before["status"], row.after["status"]) == ("candidate", "collection")


def test_q3_a_candidate_without_a_source_is_refused(tech: User, user: int) -> None:
    plant = plant_in("candidate", user, source=None)

    refusal = refusal_of(lambda: started(tech, plant))

    assert refusal.rule == "batch_plant_needs_source"
    assert refusal.message == (
        f"Say where {plant_id(plant)} came from on its Correct page first."
        " A Candidate becomes Collection at its first batch."
    )
    assert plant_status(plant) == "candidate"
    assert written() == (0, 0)
    assert not PlantStatusChange.objects.filter(plant_id=plant).exists()


def test_f7_voiding_a_candidate_s_first_start_leaves_it_collection(
    tech: User, user: int
) -> None:
    plant = plant_in("candidate", user)
    batch = started(tech, plant)
    intake = Event.objects.get(batch_id=batch)

    void(tech, intake.pk, VOID_REASON)

    assert batch_of(batch).status == "voided"
    assert plant_status(plant) == "collection"


# --------------------------------------------------------- numbering (AC4)
def test_ac4_batches_are_numbered_per_plant_and_never_reused(
    tech: User, held: int, user: int
) -> None:
    other = plant_in("collection", user, full_name="gloriosum")
    first = started(tech, held)
    second = started(tech, held)
    elsewhere = started(tech, other)
    void(tech, Event.objects.get(batch_id=second).pk, VOID_REASON)

    third = started(tech, held)

    seqs = [batch_of(b).plant_seq for b in (first, second, third, elsewhere)]
    assert seqs == [1, 2, 3, 1]


# ------------------------------------------------- the checks before a write
@pytest.mark.parametrize("qty", [0, -1, START_QTY_MAX + 1])
def test_s4_1_a_quantity_out_of_range_is_refused(
    tech: User, held: int, qty: int
) -> None:
    with refused("start_qty_range"):
        started(tech, held, qty=qty, count_unit="seed", plants_per_vessel=None)

    assert written() == (0, 0)


def test_s4_1_ten_million_seeds_is_the_most(tech: User, held: int) -> None:
    batch = started(
        tech,
        held,
        location_code="nursery",
        stage_code="S0",
        count_unit="seed",
        plants_per_vessel=None,
        qty=START_QTY_MAX,
    )

    assert batch_of(batch).live_count == START_QTY_MAX


def test_ac7_an_unknown_count_unit_is_refused(tech: User, held: int) -> None:
    with refused("batch_count_unit_valid"):
        started(tech, held, count_unit="gram", plants_per_vessel=None)

    assert written() == (0, 0)


@pytest.mark.parametrize("unit", ["plant", "seed"])
def test_ac9_an_estimate_on_a_batch_not_counted_in_vessels_is_refused(
    tech: User, held: int, unit: str
) -> None:
    with refused("batch_estimate_vessel_only"):
        started(tech, held, count_unit=unit, plants_per_vessel=5)

    assert written() == (0, 0)


def test_ac9_an_estimate_below_one_is_refused(tech: User, held: int) -> None:
    with refused("batch_estimate_vessel_only"):
        started(tech, held, plants_per_vessel=0)


def test_g4_an_estimate_above_the_most_is_refused_not_a_database_error(
    tech: User, held: int
) -> None:
    with refused("batch_estimate_vessel_only"):
        started(tech, held, plants_per_vessel=PLANTS_PER_VESSEL_MAX + 1)

    assert written() == (0, 0)
    assert counted_as(started(tech, held, plants_per_vessel=PLANTS_PER_VESSEL_MAX))[2]


def test_ac9_a_vessel_batch_may_leave_the_estimate_blank(tech: User, held: int) -> None:
    batch = started(tech, held, plants_per_vessel=None)

    assert counted_as(batch)[2] is None


@pytest.mark.parametrize("unit", ["plant"])
def test_ac10_a_seed_lot_in_plants_is_refused(tech: User, held: int, unit: str) -> None:
    with refused("batch_seed_lot_unit"):
        started(
            tech,
            held,
            location_code="nursery",
            stage_code="S0",
            count_unit=unit,
            plants_per_vessel=None,
        )

    assert written() == (0, 0)


@pytest.mark.parametrize("unit", ["seed", "vessel"])
def test_ac10_a_seed_lot_starts_in_seeds_or_vessels(
    tech: User, held: int, unit: str
) -> None:
    batch = started(
        tech,
        held,
        location_code="nursery",
        stage_code="S0",
        count_unit=unit,
        plants_per_vessel=None,
        qty=400,
    )

    assert (counted_as(batch)[0], batch_of(batch).live_count) == (unit, 400)


# ------------------------------------------------ mg retired for new starts
RETIRED_STARTS = {
    "seed-lot-in-the-lab": {"stage_code": "S0", "media_code": None},
    "seed-lot-in-the-nursery": {"location_code": "nursery", "stage_code": "S0"},
    "outside-s0": {"stage_code": "P1"},
}


@pytest.mark.parametrize("where", RETIRED_STARTS.values(), ids=RETIRED_STARTS)
def test_u5_10_f1_a_new_batch_cannot_count_in_mg(
    tech: User, held: int, where: dict[str, object]
) -> None:
    with refused("batch_count_unit_retired"):
        start_batch(
            uuid.uuid4(),
            tech,
            held,
            a_start(count_unit="mg", plants_per_vessel=None, **where),
        )

    assert written() == (0, 0)


def test_u5_10_f1_the_quantity_is_judged_before_the_unit(tech: User, held: int) -> None:
    """The plain rules keep their order: an out-of-range mg start says why."""
    with refused("start_qty_range"):
        started(tech, held, qty=0, count_unit="mg", plants_per_vessel=None)


def test_u5_10_f3_the_words_for_the_retired_unit() -> None:
    assert MESSAGES["batch_seed_lot_unit"] == (
        "A seed lot at S0 counts in seeds or vessels."
    )
    assert MESSAGES["batch_count_unit_retired"] == (
        "New batches no longer count in mg."
        " Count the seeds one by one, or use vessels if they are too small to count."
    )


# ----------------------------------------------------- container type (AC8)
def test_ac8_a_switched_off_container_type_is_refused(tech: User, held: int) -> None:
    with as_system(Reason(NO_LONGER_USED)):
        insert(
            "container_types",
            {"code": "old_tub", "label": "Old tub", "active": False},
            "code",
        )

    with refused("list_item_inactive"):
        started(tech, held, container_type_code="old_tub")

    assert written() == (0, 0)


@pytest.mark.parametrize("field", ["location_code", "stage_code"])
def test_s4_1_an_unknown_place_or_stage_is_still_refused(
    tech: User, held: int, field: str
) -> None:
    """The existing pick check (U0.9) runs for Start as for any save."""
    with refused("list_item_unknown"):
        started(tech, held, **{field: "gone"})


def test_ac8_an_unknown_container_type_is_refused(tech: User, held: int) -> None:
    with refused("list_item_unknown"):
        started(tech, held, container_type_code="bucket")

    assert written() == (0, 0)


# ------------------------------------------------------- who may (AC20)
@pytest.mark.parametrize("person", WORKERS)
def test_ac20_tech_supervisor_and_admin_may_start(
    person: str, held: int, request: pytest.FixtureRequest
) -> None:
    started(request.getfixturevalue(person), held)

    assert written() == (1, 1)


@pytest.mark.parametrize("person", NOT_WORKERS)
def test_ac20_read_only_and_no_role_may_not_start(
    person: str, held: int, request: pytest.FixtureRequest
) -> None:
    with not_allowed():
        started(request.getfixturevalue(person), held)

    assert written() == (0, 0)


def test_ac20_a_switched_off_account_may_not_start(
    deactivated_tech: User, held: int
) -> None:
    with not_allowed("account_not_active"):
        started(deactivated_tech, held)

    assert written() == (0, 0)


# ----------------------------------------------------------- audit (§9)
def test_s9_the_batch_audit_row_holds_unit_container_and_estimate(
    tech: User, held: int
) -> None:
    mark = audit_mark()

    batch = started(tech, held)

    [row] = audit_rows_since(mark, "batches")
    assert row.row_pk == str(batch)
    assert row.after is not None
    assert (
        row.after["count_unit"],
        row.after["container_type_code"],
        row.after["plants_per_vessel"],
    ) == ("vessel", "magenta_box", 5)


def test_held_plants_need_no_status_change(tech: User, held: int) -> None:
    started(tech, held)

    assert not PlantStatusChange.objects.filter(plant_id=held).exists()
