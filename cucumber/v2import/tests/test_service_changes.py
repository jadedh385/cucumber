"""U1.10a design §4.5: the four small changes to existing services.

Each keeps what it had (the existing register, promote and SKU tests stay
green) and adds the one thing the importer needs. No page sets any of them.
"""

import uuid

import pytest

from cucumber.batches.services import Start, start_batch
from cucumber.batches.tests.conftest import a_start
from cucumber.core.refusals import Refused
from cucumber.core.tests.rows import as_int, fetch_one
from cucumber.core.tests.stock import not_allowed, refused
from cucumber.ids.issuing import issue_next_sku, issue_sku, next_sku
from cucumber.plants.lifecycle import Move, StatusChange, change_status
from cucumber.plants.models import Plant, PlantStatus, Sku
from cucumber.plants.services import insert_plant, register_plant
from cucumber.plants.tests.conftest import a_change, a_plant, plant_in, set_plants_add
from cucumber.references.lists import ListName
from cucumber.references.tests.support import switched_off

pytestmark = pytest.mark.django_db


# -------------------------------------------------------------- issue_sku


def test_issue_sku_adds_the_given_sku_for_the_plant(admin: object, user: int) -> None:
    plant = plant_in("collection", user)

    issued = issue_sku(plant, "PHL", "PHL007", admin)  # type: ignore[arg-type]

    assert issued == "PHL007"
    assert Sku.objects.get(sku="PHL007").plant_id == plant


def test_issue_sku_moves_the_counter_past_the_given_number(
    admin: object, user: int
) -> None:
    issue_sku(plant_in("collection", user), "PHL", "PHL007", admin)  # type: ignore[arg-type]

    assert next_sku("PHL") == "PHL008"


def test_issue_sku_needs_the_plant_lifecycle_row(read_only: object, user: int) -> None:
    plant = plant_in("collection", user)

    with not_allowed():
        issue_sku(plant, "PHL", "PHL007", read_only)  # type: ignore[arg-type]


def test_issue_sku_refuses_a_sku_of_another_genus(admin: object, user: int) -> None:
    plant = plant_in("collection", user)  # a Philodendron

    with pytest.raises(Refused):
        issue_sku(plant, "PHL", "ALC001", admin)  # type: ignore[arg-type]


def test_issue_next_sku_still_issues_the_next_number(admin: object, user: int) -> None:
    issue_sku(plant_in("collection", user, full_name="First"), "PHL", "PHL004", admin)  # type: ignore[arg-type]

    assert issue_next_sku(plant_in("collection", user), "PHL", admin) == "PHL005"  # type: ignore[arg-type]


# ----------------------------------------------------------- StatusChange.sku


def test_a_promotion_can_keep_a_given_sku_and_the_history_records_it(
    admin: object, user: int
) -> None:
    plant = Plant.objects.get(pk=plant_in("collection", user))
    change = StatusChange(
        Move.PROMOTE, from_status=PlantStatus(plant.status), sku="PHL007"
    )

    outcome = change_status(admin, plant.pk, change)  # type: ignore[arg-type]

    assert outcome.sku_issued == "PHL007"
    assert Plant.objects.get(pk=plant.pk).sku_id == "PHL007"
    assert fetch_one(
        "SELECT sku_assigned FROM plant_status_changes WHERE plant_id = %s", [plant.pk]
    ) == ("PHL007",)
    assert next_sku("PHL") == "PHL008"


def test_a_promotion_without_a_given_sku_still_takes_the_next_one(
    admin: object, user: int
) -> None:
    issue_sku(plant_in("collection", user, full_name="Other"), "PHL", "PHL005", admin)  # type: ignore[arg-type]
    plant = Plant.objects.get(pk=plant_in("collection", user))

    outcome = change_status(admin, plant.pk, a_change(Move.PROMOTE, "collection"))  # type: ignore[arg-type]

    assert outcome.sku_issued == "PHL006"


# ----------------------------------------------------------------- Start.note


def test_start_note_goes_to_the_opening_intake(admin: object, user: int) -> None:
    plant = plant_in("collection", user)
    note = "V2 PHL001/001/P2 Gene 12 on 2026-09-01"

    saved = start_batch(uuid.uuid4(), admin, plant, a_start(note=note))  # type: ignore[arg-type]

    [event] = saved.event_ids
    assert fetch_one("SELECT note FROM events WHERE id = %s", [event]) == (note,)


def test_start_note_is_empty_by_default_and_a_page_sets_nothing() -> None:
    assert Start(
        location_code="lab", stage_code="P1", count_unit="vessel",
        container_type_code="magenta_box", qty=1,
    ).note == ""  # fmt: skip


def test_start_note_follows_the_500_character_rule(admin: object, user: int) -> None:
    plant = plant_in("collection", user)

    with refused("reason_note_too_long"):
        start_batch(uuid.uuid4(), admin, plant, a_start(note="x" * 501))  # type: ignore[arg-type]


# ---------------------------------------------------------------- insert_plant


def test_insert_plant_creates_a_plant_with_plants_add_off(admin: object) -> None:
    set_plants_add(False)

    plant, created = insert_plant(admin, a_plant())  # type: ignore[arg-type]

    assert created is True
    assert Plant.objects.get(pk=plant.pk).full_name


def test_register_plant_still_refuses_while_plants_add_is_off(admin: object) -> None:
    set_plants_add(False)

    with refused("plants_add_off"):
        register_plant(admin, a_plant())  # type: ignore[arg-type]


def test_insert_plant_still_needs_log_work(read_only: object) -> None:
    with not_allowed():
        insert_plant(read_only, a_plant())  # type: ignore[arg-type]


def test_insert_plant_still_refuses_an_inactive_genus(admin: object) -> None:
    switched_off(ListName.GENERA, "PHL")

    with refused("list_item_inactive"):
        insert_plant(admin, a_plant())  # type: ignore[arg-type]


def test_insert_plant_lands_on_the_same_plant_for_a_second_tap(admin: object) -> None:
    first, _ = insert_plant(admin, a_plant())  # type: ignore[arg-type]

    again, created = insert_plant(admin, a_plant())  # type: ignore[arg-type]

    assert (again.pk, created) == (first.pk, False)
    assert as_int(fetch_one("SELECT count(*) FROM plants")[0]) == 1
