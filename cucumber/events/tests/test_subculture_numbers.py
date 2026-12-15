"""U5.8b F6, design §4.3, §10: a subculture gives its vessel children a
plants-per-vessel number.

The parent is PHL004's Lab batch from `started`: 12 vessels in Magenta boxes
at P2, 5 a vessel. `Session.plants_per_vessel` is the children's number.

Red until G3: the session's number is not written on its children.
"""

from decimal import Decimal

import pytest
from django.contrib.auth.models import User

from cucumber.batches.growth import factor_cells, factors
from cucumber.batches.tests.conftest import counted_as
from cucumber.batches.tests.growth_measured import jars, subcultured
from cucumber.batches.tests.measured import ALL_TIME
from cucumber.events.subculture import Session
from cucumber.events.tests.test_subculture_services import (
    a_session,
    children_of,
    parent,
    refused_session,
    run_session,
)

pytestmark = pytest.mark.django_db

__all__ = ["parent"]  # a fixture, used by name


def in_vessels(**overrides: object) -> Session:
    """6 taken, 5 new batches of 3 vessels in Magenta boxes."""
    values = {"count_unit": "vessel", "container_type_code": "magenta_box"}
    return a_session(**(values | overrides))


def test_f6_vessel_children_get_the_session_s_number(tech: User, parent: int) -> None:
    run_session(tech, parent, in_vessels(plants_per_vessel=4))

    children = children_of(parent)
    assert len(children) == 5
    assert {counted_as(c.pk) for c in children} == {("vessel", "magenta_box", 4)}


def test_f6_vessel_children_without_a_number_have_none(tech: User, parent: int) -> None:
    run_session(tech, parent, in_vessels())

    assert {counted_as(c.pk) for c in children_of(parent)} == {
        ("vessel", "magenta_box", None)
    }


def test_f6_plant_children_with_a_number_are_refused(tech: User, parent: int) -> None:
    refused_session(
        tech, parent, a_session(plants_per_vessel=4), "batch_estimate_vessel_only"
    )


@pytest.mark.parametrize("number", [0, 10_001])
def test_f6_a_number_outside_1_to_10_000_is_refused(
    tech: User, parent: int, number: int
) -> None:
    refused_session(
        tech,
        parent,
        in_vessels(plants_per_vessel=number),
        "batch_estimate_vessel_only",
    )


def test_f7_numbered_children_leave_the_factor_as_it_was(
    tech: User, supervisor: User, plant: int
) -> None:
    """U5.8a F7: both sides counted with the parent's number, 3.0 as before."""
    parent = jars(tech, plant, plants_per_vessel=5)
    for _ in range(5):
        subcultured(tech, parent, used=2, children=2, per_child=3, plants_per_vessel=5)

    [cell] = factor_cells(factors(supervisor, ALL_TIME))

    assert (cell.factor, cell.used, cell.made, cell.is_estimate) == (
        Decimal("3.0"),
        50,
        150,
        True,
    )
