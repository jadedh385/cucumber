"""U1.1 review F1, design §6.1 steps 5–7: two saves of one name at once.

Each save runs in its own thread with its own connection, released
together. The per-name advisory lock makes the second wait for the first
to commit, then see its row: the same person lands on the plant
(`created=False`), anyone else gets `NameTaken`, and never the index's
generic refusal.

These tests commit, and the database is emptied after each, so they put
back the seed rows they need.
"""

import pytest

from cucumber.core.tests.rows import as_int, fetch_one, make_plant
from cucumber.core.tests.stock import make_staff, restore_reference_rows
from cucumber.core.tests.trail import audit_mark, audit_rows_since
from cucumber.events.tests.test_concurrency import at_the_same_moment
from cucumber.plants.services import (
    NameTaken,
    PlantChanges,
    correct_plant,
    register_plant,
)
from cucumber.plants.tests.conftest import a_plant, set_plants_add

pytestmark = pytest.mark.django_db(transaction=True)

NAME_KEY = "erubescens pink princess"


@pytest.fixture
def ready() -> None:
    restore_reference_rows()
    set_plants_add(True)


def plants_named(name_key: str) -> int:
    return as_int(
        fetch_one("SELECT count(*) FROM plants WHERE name_key = %s", [name_key])[0]
    )


@pytest.mark.usefixtures("ready")
def test_f1_two_taps_by_one_person_make_one_plant_and_land_on_it() -> None:
    tech = make_staff("tech_1", "tech")
    mark = audit_mark()

    results = at_the_same_moment([lambda: register_plant(tech, a_plant())] * 2)

    saved = [r for r in results if isinstance(r, tuple)]
    assert len(saved) == 2, results
    assert sorted(created for _, created in saved) == [False, True]
    assert saved[0][0].pk == saved[1][0].pk
    assert plants_named(NAME_KEY) == 1
    inserts = [
        row for row in audit_rows_since(mark, "plants") if row.action == "insert"
    ]
    assert len(inserts) == 1


@pytest.mark.usefixtures("ready")
def test_f1_two_people_saving_one_name_get_one_plant_and_one_name_taken() -> None:
    tech = make_staff("tech_1", "tech")
    supervisor = make_staff("supervisor_1", "supervisor")

    results = at_the_same_moment(
        [
            lambda: register_plant(tech, a_plant()),
            lambda: register_plant(supervisor, a_plant()),
        ]
    )

    taken = [r for r in results if isinstance(r, NameTaken)]
    saved = [r for r in results if isinstance(r, tuple)]
    assert (len(taken), len(saved)) == (1, 1), results
    assert taken[0].plant.pk == saved[0][0].pk
    assert plants_named(NAME_KEY) == 1


@pytest.mark.usefixtures("ready")
def test_f1_a_rename_racing_a_register_of_that_name_lets_exactly_one_win() -> None:
    admin = make_staff("admin", "admin")
    tech = make_staff("tech_1", "tech")
    existing = make_plant(admin.pk, full_name="glorisum")

    results = at_the_same_moment(
        [
            lambda: correct_plant(admin, existing, PlantChanges(full_name="gloriosum")),
            lambda: register_plant(tech, a_plant(full_name="gloriosum")),
        ]
    )

    refusals = [r for r in results if isinstance(r, NameTaken)]
    assert len(refusals) == 1, results
    assert plants_named("gloriosum") == 1
