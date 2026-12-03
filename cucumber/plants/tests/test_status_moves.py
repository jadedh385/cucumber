"""U1.2 AC9, AC11, AC12, design §3, §4.2, §4.5: which moves, who, and when.

The AC9 table as 25 cells (5 statuses × 5 moves), each made or refused by
`change_status`; `moves_for` offers exactly the made ones. Every non-Admin
role is refused every move (the gate's "per role, per move"). A stale page
and a second tap are told apart by the latest history row.

Contracts G2 fixed: `moves_for` returns the moves in button order (Promote,
Demote, Bring back, Retire, Void); a refused move leaves no history row.
"""

import pytest
from django.contrib.auth.models import User

from cucumber.core.tests.stock import not_allowed, refused
from cucumber.plants.lifecycle import Move, change_status, moves_for
from cucumber.plants.models import Plant
from cucumber.plants.tests.conftest import (
    ALLOWED,
    FROM_FOR,
    NON_ADMINS,
    TARGET,
    a_change,
    history_of,
    moved_before,
    plant_in,
    refusal_of,
    status_of,
)

pytestmark = pytest.mark.django_db

STATUSES = list(ALLOWED)
BUTTON_ORDER = [Move.PROMOTE, Move.DEMOTE, Move.BRING_BACK, Move.RETIRE, Move.VOID]
CELLS = [(status, move) for status in STATUSES for move in Move]


def refusal_for(status: str, move: Move) -> str:
    """A Candidate's Promote has its own words (AC5)."""
    if status == "candidate" and move is Move.PROMOTE:
        return "plant_needs_intake"
    return "plant_move_not_open"


# ------------------------------------------------------- AC9: the 25 cells
@pytest.mark.parametrize(("status", "move"), CELLS, ids=lambda v: str(v))
def test_ac9_each_cell_is_made_or_refused_as_the_table_says(
    status: str, move: Move, admin: User, user: int
) -> None:
    plant = plant_in(status, user)
    before = status_of(plant)

    if move in ALLOWED[status]:
        outcome = change_status(admin, plant, a_change(move, status))
        assert outcome.plant.status == TARGET[move]
        assert status_of(plant)[0] == TARGET[move]
        assert len(history_of(plant)) == 1
    else:
        with refused(refusal_for(status, move)):
            change_status(admin, plant, a_change(move, status))
        assert status_of(plant) == before
        assert history_of(plant) == []


@pytest.mark.parametrize("status", STATUSES)
def test_ac9_moves_for_offers_exactly_the_allowed_cells_in_button_order(
    status: str, admin: User, user: int
) -> None:
    plant = Plant.objects.get(pk=plant_in(status, user))

    offered = moves_for(admin, plant)

    assert offered == tuple(m for m in BUTTON_ORDER if m in ALLOWED[status])


def test_ac9_a_moves_refusal_names_the_status_and_the_move(
    admin: User, user: int
) -> None:
    plant = plant_in("collection", user)

    got = refusal_of(
        lambda: change_status(admin, plant, a_change(Move.DEMOTE, "collection"))
    )

    assert (got.rule, got.message) == (
        "plant_move_not_open",
        "A Collection plant can't be demoted.",
    )


def test_ac5_a_candidate_is_told_it_needs_its_first_intake(
    admin: User, user: int
) -> None:
    plant = plant_in("candidate", user)

    got = refusal_of(
        lambda: change_status(admin, plant, a_change(Move.PROMOTE, "candidate"))
    )

    assert (got.rule, got.message) == (
        "plant_needs_intake",
        "A Candidate becomes Collection at its first Intake."
        " It can't be promoted before that.",
    )


# --------------------------------------------------- AC11: per role, per move
REFUSED_MOVES = [
    (person, move)
    for person in NON_ADMINS
    for move in Move
    if (person, move) != ("supervisor", Move.PROMOTE)  # D-42
]


@pytest.mark.parametrize(("person", "move"), REFUSED_MOVES, ids=lambda v: str(v))
def test_ac11_a_move_the_role_may_not_make_is_refused(
    person: str, move: Move, user: int, request: pytest.FixtureRequest
) -> None:
    who: User = request.getfixturevalue(person)
    status = FROM_FOR[move]
    plant = plant_in(status, user)
    before = status_of(plant)

    with not_allowed("role_not_allowed"):
        change_status(who, plant, a_change(move, status))

    assert status_of(plant) == before
    assert history_of(plant) == []


@pytest.mark.parametrize("person", ["tech", "read_only", "no_role"])
@pytest.mark.parametrize("status", STATUSES)
def test_ac11_moves_for_offers_nothing_to_anyone_else(
    person: str, status: str, user: int, request: pytest.FixtureRequest
) -> None:
    who: User = request.getfixturevalue(person)
    plant = Plant.objects.get(pk=plant_in(status, user))

    assert moves_for(who, plant) == ()


@pytest.mark.parametrize("status", STATUSES)
def test_d42_a_supervisor_is_offered_promote_and_nothing_else(
    status: str, supervisor: User, user: int
) -> None:
    plant = Plant.objects.get(pk=plant_in(status, user))

    expected = (Move.PROMOTE,) if Move.PROMOTE in ALLOWED[status] else ()
    assert moves_for(supervisor, plant) == expected


def test_d42_a_supervisor_promotes_and_the_plant_gets_its_sku(
    supervisor: User, user: int
) -> None:
    plant = plant_in("collection", user)

    outcome = change_status(supervisor, plant, a_change(Move.PROMOTE, "collection"))

    assert (outcome.plant.status, outcome.sku_issued) == ("portfolio", "PHL001")
    assert history_of(plant)[0].changed_by == supervisor


def test_d42_a_supervisor_may_not_name_the_sku(supervisor: User, user: int) -> None:
    """Naming a SKU is the V.2 import's path; it stays with the Admin."""
    plant = plant_in("collection", user)
    change = a_change(Move.PROMOTE, "collection", sku="PHL900")

    with not_allowed("role_not_allowed"):
        change_status(supervisor, plant, change)

    assert status_of(plant) == ("collection", None)


def test_an_unknown_plant_is_refused(admin: User) -> None:
    with refused("plant_not_found"):
        change_status(admin, 999_999, a_change(Move.RETIRE, "collection"))


# --------------------------------------------------- AC12: the stale page
def test_ac12_a_stale_page_is_told_the_status_now(admin: User, user: int) -> None:
    plant = plant_in("retired", user)

    got = refusal_of(
        lambda: change_status(admin, plant, a_change(Move.PROMOTE, "collection"))
    )

    assert (got.rule, got.message) == (
        "plant_changed_meanwhile",
        "This plant is now Retired. Reload to see it.",
    )
    assert status_of(plant) == ("retired", None)
    assert history_of(plant) == []


# ------------------------------------------------- AC12: the double tap (§4.5)
def test_ac12_the_same_promote_twice_is_done_once(admin: User, user: int) -> None:
    plant = plant_in("collection", user)
    change = a_change(Move.PROMOTE, "collection", previewed_sku="PHL001")

    first = change_status(admin, plant, change)
    second = change_status(admin, plant, change)

    assert (first.already_done, first.sku_issued) == (False, "PHL001")
    assert (second.already_done, second.sku_issued) == (True, "PHL001")
    assert len(history_of(plant)) == 1
    assert Plant.objects.get(pk=plant).skus.count() == 1


A_FEW_SECONDS = 0.05  # minutes: well inside the double-tap window


def test_ac12_a_second_retire_by_the_same_admin_is_already_done(
    admin: User, user: int
) -> None:
    plant = plant_in("collection", user)
    change = a_change(Move.RETIRE, "collection")

    change_status(admin, plant, change)
    again = change_status(admin, plant, change)

    assert again.already_done
    assert again.plant.status == "retired"
    assert len(history_of(plant)) == 1


def test_f7_already_done_keeps_the_plants_sku_for_its_message(
    admin: User, user: int
) -> None:
    """A history row with no SKU assigned (it kept one): the plant's SKU."""
    plant = plant_in("portfolio", user, sku="PHL004")
    moved_before(plant, "collection", "portfolio", admin, minutes_ago=A_FEW_SECONDS)

    outcome = change_status(admin, plant, a_change(Move.PROMOTE, "collection"))

    assert (outcome.already_done, outcome.sku_issued) == (True, "PHL004")


def test_ac12_the_same_move_after_the_double_tap_window_is_stale(
    admin: User, user: int
) -> None:
    """G4: a stale tab a minute later must not read as a double tap."""
    plant = plant_in("retired", user)
    moved_before(plant, "collection", "retired", admin, minutes_ago=1)

    with refused("plant_changed_meanwhile"):
        change_status(admin, plant, a_change(Move.RETIRE, "collection"))

    assert len(history_of(plant)) == 1


def test_ac12_the_same_move_by_another_admin_is_stale(
    admin: User, other_admin: User, user: int
) -> None:
    plant = plant_in("retired", user)
    moved_before(plant, "collection", "retired", admin, minutes_ago=1)

    with refused("plant_changed_meanwhile"):
        change_status(other_admin, plant, a_change(Move.RETIRE, "collection"))


def test_f2_two_tabs_retire_then_void_from_one_page_is_stale(
    admin: User, user: int
) -> None:
    """The second tab posts Void from Collection; Retire's row doesn't match."""
    plant = plant_in("collection", user)
    change_status(admin, plant, a_change(Move.RETIRE, "collection"))

    with refused("plant_changed_meanwhile"):
        change_status(admin, plant, a_change(Move.VOID, "collection"))

    assert status_of(plant)[0] == "retired"
    assert len(history_of(plant)) == 1


def test_ac12_a_second_bring_back_matches_by_the_history_lookup(
    admin: User, user: int
) -> None:
    plant = plant_in("portfolio", user, sku="PHL004")
    change_status(admin, plant, a_change(Move.RETIRE, "portfolio"))
    back = a_change(Move.BRING_BACK, "retired")

    change_status(admin, plant, back)
    again = change_status(admin, plant, back)

    assert again.already_done
    assert status_of(plant) == ("portfolio", "PHL004")
    assert len(history_of(plant)) == 2
