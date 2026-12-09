"""U1.1 AC14, design §6.3: who may change what, and `correct_plant`.

`fields_open_to` is tested as a table: every role (and no role) × every
state of a plant × every field, typed in from §6.3's table, not read from
the matrix. "Within the window" is read by the database clock: the plant's
`created_at` is set back by the test, since `now()` is fixed for a
transaction.

Contracts G2 fixed: `PlantChanges` holds `None` for a field the form didn't
show; a correction refused by role is `NotAllowed("role_not_allowed")`, the
window `Refused("plant_fix_too_late")`.
"""

from collections.abc import Callable
from datetime import timedelta

import pytest
from django.contrib.auth.models import User

from cucumber.core.tests.rows import fetch_one, give_sku, update
from cucumber.core.tests.stock import not_allowed, refused
from cucumber.core.tests.trail import (
    as_system,
    audit_mark,
    audit_rows_since,
    only_row,
)
from cucumber.plants.models import Plant
from cucumber.plants.services import (
    FIX_WINDOW,
    GenusWordRefused,
    NameTaken,
    PlantChanges,
    PlantField,
    correct_plant,
    fields_open_to,
)
from cucumber.plants.tests.conftest import linked_plant, plant_made_by

pytestmark = pytest.mark.django_db

NAME, SOURCE = PlantField.NAME, PlantField.SOURCE
SOURCE_NOTE, NOTES = PlantField.SOURCE_NOTE, PlantField.NOTES
ALL = frozenset(PlantField)
NOTES_AND_SOURCE = frozenset({SOURCE, SOURCE_NOTE, NOTES})
NOTES_ONLY = frozenset({SOURCE_NOTE, NOTES})
NOTHING: frozenset[PlantField] = frozenset()
LATE = FIX_WINDOW.total_seconds() / 60 + 1  # minutes ago: outside the window

PERSONS = ["admin", "supervisor", "tech", "read_only", "no_role"]


def own_now(who: User, other: User) -> int:
    return plant_made_by(who, 0, full_name="own now")


def own_late(who: User, other: User) -> int:
    return plant_made_by(who, LATE, full_name="own late")


def others_now(who: User, other: User) -> int:
    return plant_made_by(other, 0, full_name="theirs")


def others_linked(who: User, other: User) -> int:
    return linked_plant(other, full_name="theirs linked")


def own_now_linked(who: User, other: User) -> int:
    return linked_plant(who, full_name="own linked")


def own_now_voided(who: User, other: User) -> int:
    return plant_made_by(who, 0, full_name="own voided", status="voided")


def others_voided(who: User, other: User) -> int:
    return plant_made_by(other, LATE, full_name="theirs voided", status="voided")


STATES: dict[str, Callable[[User, User], int]] = {
    "own_now": own_now,
    "own_late": own_late,
    "others_now": others_now,
    "others_linked": others_linked,
    "own_now_linked": own_now_linked,
    "own_now_voided": own_now_voided,
    "others_voided": others_voided,
}

# Design §6.3's table, typed in again. The grace window opens every field,
# the link included (G2 note: the design doesn't say which wins).
OPEN: dict[str, dict[str, frozenset[PlantField]]] = {
    "admin": {
        "own_now": ALL,
        "own_late": ALL,
        "others_now": ALL,
        "others_linked": ALL,
        "own_now_linked": ALL,
        "own_now_voided": NOTHING,
        "others_voided": NOTHING,
    },
    **{
        worker: {
            "own_now": ALL,
            "own_late": NOTES_AND_SOURCE,
            "others_now": NOTES_AND_SOURCE,
            "others_linked": NOTES_ONLY,
            "own_now_linked": ALL,
            "own_now_voided": NOTHING,
            "others_voided": NOTHING,
        }
        for worker in ("supervisor", "tech")
    },
    **{nobody: dict.fromkeys(STATES, NOTHING) for nobody in ("read_only", "no_role")},
}

CELLS = [(person, state) for person in PERSONS for state in STATES]


@pytest.mark.parametrize(("person", "state"), CELLS, ids=[f"{p}-{s}" for p, s in CELLS])
def test_ac14_fields_open_to_is_the_designs_table(
    person: str, state: str, other_tech: User, request: pytest.FixtureRequest
) -> None:
    who: User = request.getfixturevalue(person)
    plant = Plant.objects.get(pk=STATES[state](who, other_tech))

    assert fields_open_to(who, plant) == OPEN[person][state]


@pytest.mark.parametrize(
    ("minutes_ago", "open_"),
    [(9.9, ALL), (10, NOTES_AND_SOURCE), (10.1, NOTES_AND_SOURCE)],
)
def test_ac14_the_window_closes_at_ten_minutes_by_the_database_clock(
    tech: User, minutes_ago: float, open_: frozenset[PlantField]
) -> None:
    """`created_at > now() - FIX_WINDOW`: exactly 10 minutes is outside."""
    plant = Plant.objects.get(pk=plant_made_by(tech, minutes_ago))

    assert fields_open_to(tech, plant) == open_


def test_ac14_the_window_is_the_undo_window() -> None:
    from cucumber.events.permissions import UNDO_WINDOW

    assert FIX_WINDOW == UNDO_WINDOW == timedelta(minutes=10)


# --------------------------------------------------------- correct_plant: saved
def test_ac14_a_tech_changes_notes_and_the_trail_has_old_and_new(
    tech: User, other_tech: User
) -> None:
    plant = plant_made_by(other_tech, LATE, notes="old notes")
    mark = audit_mark()

    correct_plant(tech, plant, PlantChanges(notes="new notes"))

    row = only_row(mark, "plants")
    assert (row.action, row.actor_id) == ("update", tech.pk)
    assert row.before is not None and row.after is not None
    assert (row.before["notes"], row.after["notes"]) == ("old notes", "new notes")


def test_ac14_the_admin_changes_a_name(admin: User, tech: User) -> None:
    plant = plant_made_by(tech, LATE, full_name="glorisum")

    correct_plant(admin, plant, PlantChanges(full_name="gloriosum"))

    assert Plant.objects.get(pk=plant).full_name == "gloriosum"


def test_ac14_the_person_who_registered_it_fixes_the_name_in_the_window(
    tech: User,
) -> None:
    plant = plant_made_by(tech, 2, full_name="glorisum")

    correct_plant(tech, plant, PlantChanges(full_name="gloriosum"))

    assert Plant.objects.get(pk=plant).full_name == "gloriosum"


def test_an_unchanged_field_posted_is_ignored(tech: User, other_tech: User) -> None:
    """A form posts every field it shows; the name the Tech can't change is the
    same, so only the notes count (§6.3 step 2)."""
    plant = plant_made_by(other_tech, LATE, full_name="gloriosum")

    correct_plant(tech, plant, PlantChanges(full_name="gloriosum", notes="checked"))

    assert Plant.objects.get(pk=plant).notes == "checked"


def test_nothing_changed_writes_nothing(tech: User, other_tech: User) -> None:
    plant = plant_made_by(other_tech, LATE, notes="same")
    mark = audit_mark()

    returned = correct_plant(tech, plant, PlantChanges(notes="same"))

    assert returned.pk == plant
    assert audit_rows_since(mark, "plants") == []


# ------------------------------------------------------- correct_plant: refused
def unchanged(plant: int, mark: int) -> None:
    assert audit_rows_since(mark, "plants") == []
    assert fetch_one("SELECT count(*) FROM plants WHERE id = %s", [plant])[0] == 1


def test_ac14_a_tech_changing_another_s_name_is_refused_by_role(
    tech: User, other_tech: User
) -> None:
    plant = plant_made_by(other_tech, 0, full_name="gloriosum")
    mark = audit_mark()

    with not_allowed("role_not_allowed"):
        correct_plant(tech, plant, PlantChanges(full_name="gloriosum 'Dark'"))

    unchanged(plant, mark)


def test_ac14_the_own_name_after_ten_minutes_is_too_late(tech: User) -> None:
    plant = plant_made_by(tech, LATE, full_name="glorisum")
    mark = audit_mark()

    with refused("plant_fix_too_late"):
        correct_plant(tech, plant, PlantChanges(full_name="gloriosum"))

    unchanged(plant, mark)


def test_ac14_the_source_closes_once_a_vendor_is_linked(
    tech: User, admin: User
) -> None:
    """§12: refused as `role_not_allowed` (G2 note: §13 names
    `plant_source_linked`, which no other section has)."""
    plant = linked_plant(admin)
    mark = audit_mark()

    with not_allowed("role_not_allowed"):
        correct_plant(tech, plant, PlantChanges(source="gift"))

    unchanged(plant, mark)


def test_ac14_the_database_s_source_rule_holds_for_the_admin(admin: User) -> None:
    plant = linked_plant(admin)

    with refused("plant_vendor_only_if_purchased"):
        correct_plant(admin, plant, PlantChanges(source="gift"))


@pytest.mark.parametrize("who", ["admin", "tech"])
def test_u1_12_ac4_a_portfolio_plant_s_source_can_become_purchase_without_a_link(
    request: pytest.FixtureRequest, admin: User, who: str
) -> None:
    """The Tech did not register it, so the plant is outside their window."""
    person: User = request.getfixturevalue(who)
    plant = plant_made_by(admin, LATE, source="gift")
    give_sku(plant, "PHL001", admin.pk)
    with as_system():
        update("plants", plant, {"status": "portfolio"})

    correct_plant(person, plant, PlantChanges(source="purchase"))

    assert Plant.objects.get(pk=plant).source == "purchase"


def test_ac14_a_collection_plant_can_t_lose_its_source(admin: User) -> None:
    plant = plant_made_by(admin, LATE)

    with refused("plant_source_required"):
        correct_plant(admin, plant, PlantChanges(source=""))


@pytest.mark.parametrize("person", ["read_only", "no_role"])
def test_ac14_read_only_and_no_role_change_nothing(
    person: str, tech: User, request: pytest.FixtureRequest
) -> None:
    who: User = request.getfixturevalue(person)
    plant = plant_made_by(tech, LATE)
    mark = audit_mark()

    with not_allowed("role_not_allowed"):
        correct_plant(who, plant, PlantChanges(notes="mine"))

    unchanged(plant, mark)


def test_a_voided_plant_can_t_be_corrected(admin: User, tech: User) -> None:
    plant = plant_made_by(tech, LATE, status="voided")

    with not_allowed("role_not_allowed"):
        correct_plant(admin, plant, PlantChanges(notes="x"))


def test_an_unknown_plant_is_refused(admin: User) -> None:
    with refused("plant_not_found"):
        correct_plant(admin, 999_999, PlantChanges(notes="x"))


def test_ac14_nothing_in_changes_reaches_the_closed_columns() -> None:
    """Genus, status, SKU, vendor, `zoho_ref`, who and when: no field for them."""
    assert set(PlantChanges.__dataclass_fields__) == {
        "full_name",
        "source",
        "source_note",
        "notes",
        "keep_genus_word",
    }


# ------------------------------------------- the name rules hold (AC7, AC8)
def test_ac14_a_name_change_obeys_the_genus_word_rule(admin: User, tech: User) -> None:
    plant = plant_made_by(tech, LATE, full_name="gloriosum")

    with pytest.raises(GenusWordRefused) as caught:
        correct_plant(admin, plant, PlantChanges(full_name="Philodendron gloriosum"))

    assert caught.value.fixed == "gloriosum"


def test_ac14_the_admin_may_keep_the_genus_word_in_a_correction(
    admin: User, tech: User
) -> None:
    plant = plant_made_by(tech, LATE, full_name="Queen")
    typed = "Philodendron 'Queen'"

    correct_plant(admin, plant, PlantChanges(full_name=typed, keep_genus_word=True))

    assert Plant.objects.get(pk=plant).full_name == typed


def test_ac14_a_tech_keeping_the_genus_word_in_the_window_is_a_403(tech: User) -> None:
    plant = plant_made_by(tech, 1, full_name="Queen")

    with not_allowed("role_not_allowed"):
        correct_plant(
            tech,
            plant,
            PlantChanges(full_name="Philodendron 'Queen'", keep_genus_word=True),
        )


def test_ac14_a_name_another_plant_has_is_refused(admin: User, tech: User) -> None:
    taken = plant_made_by(tech, LATE, full_name="gloriosum")
    plant = plant_made_by(tech, LATE, full_name="glorisum")

    with pytest.raises(NameTaken) as caught:
        correct_plant(admin, plant, PlantChanges(full_name="Gloriosum"))

    assert caught.value.plant.pk == taken


def test_ac14_a_plant_may_take_its_own_name_in_another_case(
    admin: User, tech: User
) -> None:
    plant = plant_made_by(tech, LATE, full_name="gloriosum")

    correct_plant(admin, plant, PlantChanges(full_name="Gloriosum"))

    assert Plant.objects.get(pk=plant).full_name == "Gloriosum"


@pytest.mark.parametrize(
    ("changes", "rule"),
    [
        (PlantChanges(full_name="a" * 201), "plant_name_too_long"),
        (PlantChanges(full_name="sp. ?"), "plant_name_valid"),
        (PlantChanges(notes="n" * 1001), "plant_note_too_long"),
        (PlantChanges(source_note="seller​"), "plant_note_chars"),
    ],
)
def test_ac14_the_registers_rules_hold_for_corrections(
    admin: User, tech: User, changes: PlantChanges, rule: str
) -> None:
    plant = plant_made_by(tech, LATE)

    with refused(rule):
        correct_plant(admin, plant, changes)
