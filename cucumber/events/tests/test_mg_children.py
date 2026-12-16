"""U5.10 F4, design §7: every way to create a batch, with and without an `mg` parent.

Only a new *start* is refused `mg` (`check_start`). A child of an old `mg` lot
stays `mg` (Owner Q1 a): split, quarantine and a transfer into a new batch copy
the parent's unit. Nothing else can introduce `mg`: a transfer changes unit
only to plants or vessels, and a subculture's children are plants or vessels.

The old lot is `started_old_mg`: P1 in the Lab, so it can take every path. These
tests should already pass before G3; they pin what G3 must leave alone.
"""

import uuid
from collections.abc import Callable

import pytest
from django.contrib.auth.models import User

from cucumber.batches.models import Batch
from cucumber.batches.tests.conftest import started, started_old_mg
from cucumber.events.services import split
from cucumber.events.subculture import quarantine
from cucumber.events.tests.test_move_services import a_move, refused_move, run_transfer
from cucumber.events.tests.test_subculture_services import a_session, run_session

pytestmark = pytest.mark.django_db

Path = Callable[[User, int], None]


def by_split(tech: User, parent: int) -> None:
    split(uuid.uuid4(), tech, parent, 1, "a smaller lot")


def by_quarantine(tech: User, parent: int) -> None:
    quarantine(uuid.uuid4(), tech, parent, 1)


def by_transfer(tech: User, parent: int) -> None:
    run_transfer(tech, parent, a_move(qty=1))


def by_subculture(tech: User, parent: int) -> None:
    run_session(tech, parent, a_session(taken=1, children=1, per_child=1))


COPY_THE_UNIT = {
    "split": by_split,
    "quarantine": by_quarantine,
    "transfer-to-a-new-batch": by_transfer,
}


def children_units(parent: int) -> set[str]:
    return set(
        Batch.objects.filter(parent_batch_id=parent).values_list(
            "count_unit", flat=True
        )
    )


@pytest.fixture
def old_mg_lot(tech: User, plant: int) -> int:
    return started_old_mg(tech, plant, stage_code="P1", plants_per_vessel=None, qty=40)


@pytest.mark.parametrize("path", COPY_THE_UNIT.values(), ids=COPY_THE_UNIT)
def test_f4_a_child_of_an_old_mg_lot_stays_mg(
    tech: User, old_mg_lot: int, path: Path
) -> None:
    path(tech, old_mg_lot)

    assert children_units(old_mg_lot) == {"mg"}


def test_f4_a_subculture_of_an_old_mg_lot_makes_plants_not_mg(
    tech: User, old_mg_lot: int
) -> None:
    by_subculture(tech, old_mg_lot)

    assert children_units(old_mg_lot) == {"plant"}


@pytest.mark.parametrize("path", COPY_THE_UNIT.values(), ids=COPY_THE_UNIT)
def test_f4_no_other_parent_makes_an_mg_child(
    tech: User, plant: int, path: Path
) -> None:
    parent = started(tech, plant)  # vessels

    path(tech, parent)

    assert children_units(parent) == {"vessel"}


def test_f4_a_subculture_of_vessels_makes_no_mg(tech: User, plant: int) -> None:
    parent = started(tech, plant)

    by_subculture(tech, parent)

    assert children_units(parent) == {"plant"}


def test_f4_a_hand_made_transfer_cannot_change_unit_to_mg(
    tech: User, plant: int
) -> None:
    parent = started(tech, plant)

    refused_move(
        tech,
        parent,
        a_move(qty=1, count_unit="mg", qty_in=1),
        "transfer_other_unit",
    )
