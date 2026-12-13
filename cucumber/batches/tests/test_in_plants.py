"""U5.8a G2: a plants figure for plant and vessel batches (design §10).

The rule (`batches/in_plants.py`) and every reader that adds counts: Metrics,
medium results, multiplication, Dashboard chart 1 and availability. The pages
are in `test_in_plants_pages.py`.
"""

from decimal import Decimal

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.test.utils import CaptureQueriesContext

from cucumber.batches.availability import sellable, sellable_detail
from cucumber.batches.dashboard import NowCell, stage_now
from cucumber.batches.growth import factor_cells, factors
from cucumber.batches.in_plants import Basis, basis, batch_basis, reported_as
from cucumber.batches.media_results import batches_counted, figures, rate_words
from cucumber.batches.metrics import By, Cell
from cucumber.batches.models import Batch
from cucumber.batches.tests.available_stock import plants_at
from cucumber.batches.tests.conftest import started
from cucumber.batches.tests.growth_measured import jars, subcultured
from cucumber.batches.tests.measured import ALL_TIME, table
from cucumber.plants.tests.conftest import plant_in
from cucumber.references.fixed import count_words

pytestmark = pytest.mark.django_db

CODE = "M001"  # the medium `started` puts batches on


@pytest.fixture
def plant(user: int) -> int:
    return plant_in("portfolio", user, sku="PHL004")


# ------------------------------------------------- AC1–AC4: the rule (§4.1)


@pytest.mark.parametrize(
    ("count_unit", "stage", "per", "expected"),
    [
        ("plant", "P2", None, Basis("plant", 1, False)),
        ("plant", None, None, Basis("plant", 1, False)),
        ("vessel", "P2", None, Basis("plant", 1, False)),  # AC1
        ("vessel", "P2", 5, Basis("plant", 5, True)),  # AC3
        ("vessel", None, None, Basis("plant", 1, False)),  # unstaged Nursery
        ("vessel", None, 4, Basis("plant", 4, True)),
        ("vessel", "S0", None, Basis("vessel", 1, False)),  # AC2
        ("vessel", "S0", 5, Basis("vessel", 1, False)),
        ("mg", "S0", None, Basis("mg", 1, False)),  # AC4
        ("mg", "P2", None, Basis("mg", 1, False)),
        ("seed", "S0", None, Basis("seed", 1, False)),
    ],
)
def test_ac1_to_ac4_every_row_of_the_rule(
    count_unit: str, stage: str | None, per: int | None, expected: Basis
) -> None:
    assert basis(count_unit, stage, per) == expected


def test_a_basis_multiplies_a_stored_count() -> None:
    assert Basis("plant", 5, True).of(12) == 60
    assert Basis("plant", 1, False).of(12) == 12


@pytest.mark.parametrize(
    ("count_unit", "per"), [("jar", None), ("", None), ("vessel", 0), ("vessel", -1)]
)
def test_an_impossible_batch_is_a_value_error(count_unit: str, per: int | None) -> None:
    with pytest.raises(ValueError):
        basis(count_unit, "P2", per)


def every_combination(tech: User, plant: int) -> list[int]:
    """One batch of each kind the rule tells apart. Only a Collection plant's
    batch at the Nursery may have no stage."""
    collection = plant_in("collection", tech.pk, sku="PHL007", full_name="Birkin")
    return [
        plants_at(tech, plant, 10, stage="P2"),
        started(tech, plant, plants_per_vessel=None),
        started(tech, plant, plants_per_vessel=5),
        started(
            tech,
            collection,
            location_code="nursery",
            stage_code=None,
            media_code=None,
            plants_per_vessel=None,
        ),  # fmt: skip
        started(tech, plant, stage_code="S0", media_code=None, plants_per_vessel=5),
        started(
            tech,
            plant,
            stage_code="S0",
            count_unit="mg",
            media_code=None,
            plants_per_vessel=None,
            qty=400,
        ),  # fmt: skip
        started(
            tech,
            plant,
            stage_code="S0",
            count_unit="seed",
            media_code=None,
            plants_per_vessel=None,
            qty=50,
        ),  # fmt: skip
    ]


@pytest.mark.parametrize("unit", ["plant", "vessel", "mg", "seed"])
def test_f1_the_query_and_the_rule_pick_the_same_batches(
    tech: User, plant: int, unit: str
) -> None:
    every_combination(tech, plant)
    by_rule = {
        each.pk for each in Batch.objects.all() if batch_basis(each).unit == unit
    }

    by_query = set(Batch.objects.filter(reported_as(unit)).values_list("pk", flat=True))

    assert by_query == by_rule
    assert by_query  # the fixture holds each unit


def test_f1_an_unstaged_vessel_batch_is_in_plants(tech: User, plant: int) -> None:
    """Django's `~Q` keeps a null stage (§4.1)."""
    unstaged = every_combination(tech, plant)[3]

    assert Batch.objects.filter(reported_as("plant"), pk=unstaged).exists()


def test_f1_an_unknown_unit_is_a_value_error() -> None:
    with pytest.raises(ValueError):
        reported_as("jar")


# ------------------------------------- AC5: one hand-counted fixture, every reader


def hand_fixture(tech: User, plant: int) -> None:
    """Each on M001 today, in the Lab at P4 (so availability counts them too):

    - 10 plants
    - 12 vessels, no number: 12 plants
    - 4 vessels, 5 a vessel: about 20 plants
    - 6 vessels at S0: 6 vessels, their own line
    - 400 mg at S0: their own line

    Plants: 10 + 12 + 20 = 42, an estimate.
    """
    started(tech, plant, stage_code="P4", count_unit="plant",
            container_type_code="jar", plants_per_vessel=None, qty=10)  # fmt: skip
    started(tech, plant, stage_code="P4", plants_per_vessel=None, qty=12)
    started(tech, plant, stage_code="P4", plants_per_vessel=5, qty=4)
    started(tech, plant, stage_code="S0", plants_per_vessel=None, qty=6)
    started(tech, plant, stage_code="S0", count_unit="mg", plants_per_vessel=None,
            qty=400)  # fmt: skip


HAND_COUNT = {"plant": 42, "vessel": 6, "mg": 400}


def test_ac5_metrics_cells_add_the_plants_figure(
    tech: User, supervisor: User, plant: int
) -> None:
    hand_fixture(tech, plant)

    found = table(supervisor, By.PLANT)

    assert {line.count_unit: line.put_on for line in found} == HAND_COUNT
    assert {line.count_unit: line.is_estimate for line in found} == {
        "plant": True,
        "vessel": False,
        "mg": False,
    }


def test_ac5_medium_figures_add_the_plants_figure(tech: User, plant: int) -> None:
    hand_fixture(tech, plant)

    found = figures(batches_counted(CODE, None))

    assert {each.count_unit: each.put_on for each in found} == HAND_COUNT
    assert [each.is_estimate for each in found if each.count_unit == "plant"] == [True]


def test_ac5_chart_1_adds_the_plants_figure(
    tech: User, supervisor: User, plant: int
) -> None:
    hand_fixture(tech, plant)

    found = stage_now(supervisor, None)

    assert NowCell("P4", "plant", False, 3, 42, True) in found
    assert NowCell("S0", "vessel", False, 1, 6, False) in found
    assert NowCell("S0", "mg", False, 1, 400, False) in found
    assert len(found) == 3


def test_ac5_availability_adds_the_plants_figure(tech: User, plant: int) -> None:
    hand_fixture(tech, plant)

    [found] = sellable([plant]).values()

    assert (found.units_available, found.is_estimate) == (42, True)


def test_ac5_metrics_output_is_in_plants(
    tech: User, supervisor: User, plant: int
) -> None:
    """Vessels made by a session count as plants; children have no number of
    their own (§1), so one plant a vessel."""
    parent = jars(tech, plant, plants_per_vessel=5)
    subcultured(tech, parent, used=2, children=2, per_child=3)

    [line] = table(supervisor, By.OUTPUT)

    assert (line.count_unit, line.made, line.is_estimate) == ("plant", 6, False)


# ------------------------------------------------ AC6: estimates say "about"


def test_ac6_count_words_say_about() -> None:
    assert count_words("plant", 60, is_about=True) == "about 60 plants"
    assert count_words("plant", 1, is_about=True) == "about 1 plant"
    assert count_words("plant", 60) == "60 plants"


def test_ac6_a_rate_says_of_about() -> None:
    assert rate_words(Decimal("3.1"), 4, 128, 9, is_about=True) == (
        "3.1 % (4 of about 128)"
    )
    assert rate_words(Decimal("3.1"), 4, 128, 9) == "3.1 % (4 of 128)"


def test_ac6_a_rate_below_the_minimum_has_no_about() -> None:
    assert rate_words(None, 4, 128, 3, is_about=True) == (
        "Not enough batches yet (3 of 5)"
    )


def test_ac6_plants_and_unnumbered_vessels_are_not_an_estimate(
    tech: User, supervisor: User, plant: int
) -> None:
    plants_at(tech, plant, 10, stage="P2")
    started(tech, plant, plants_per_vessel=None)

    lines, bars = table(supervisor, By.PLANT), stage_now(supervisor, None)

    assert lines and bars
    assert not any(line.is_estimate for line in lines)
    assert not any(bar.is_estimate for bar in bars)


def test_ac6_the_cells_behind_a_total_mark_exactly_the_numbered_batches(
    tech: User, plant: int
) -> None:
    unnumbered = started(tech, plant, plants_per_vessel=None)
    numbered = started(tech, plant, plants_per_vessel=5)

    found = {each.batch_id: each.is_estimate for each in batches_counted(CODE, None)}

    assert found == {unnumbered: False, numbered: True}


# ------------------------------------------- F7: the multiplication factor


def factor_of(by: User) -> tuple[Decimal | None, int, int, bool]:
    [cell] = factor_cells(factors(by, ALL_TIME))
    return cell.factor, cell.used, cell.made, cell.is_estimate


def test_f7_a_numbered_parent_counts_both_sides_with_its_number(
    tech: User, supervisor: User, plant: int
) -> None:
    """Q5 a: 10 vessels × 5 used, 30 vessels made with no number of their own:
    50 → 150 plants, a factor of 3.0, not 0.6."""
    parent = jars(tech, plant, plants_per_vessel=5)
    for _ in range(5):
        subcultured(tech, parent, used=2, children=2, per_child=3)

    assert factor_of(supervisor) == (Decimal("3.0"), 50, 150, True)


def test_f7_an_unnumbered_parent_is_not_an_estimate(
    tech: User, supervisor: User, plant: int
) -> None:
    parent = jars(tech, plant, plants_per_vessel=None)
    for _ in range(5):
        subcultured(tech, parent, used=2, children=2, per_child=3)

    assert factor_of(supervisor) == (Decimal("3.0"), 10, 30, False)


def test_f7_vessel_and_plant_sessions_share_the_plant_s_line(
    tech: User, supervisor: User, plant: int
) -> None:
    vessels = jars(tech, plant, plants_per_vessel=None)
    plants = jars(tech, plant, count_unit="plant", container_type_code="jar",
                  plants_per_vessel=None)  # fmt: skip
    for _ in range(3):
        subcultured(tech, vessels, used=2, children=2, per_child=3)
        subcultured(tech, plants, used=2, children=2, per_child=3, count_unit="plant")

    [cell] = factor_cells(factors(supervisor, ALL_TIME))

    assert (cell.count_unit, cell.sessions, cell.factor) == ("plant", 6, Decimal("3.0"))


def test_f7_an_s0_parent_with_p_stage_children_is_left_out(
    tech: User, supervisor: User, plant: int
) -> None:
    """Both sides store vessels, but they fall in two reported units."""
    seeds = started(tech, plant, stage_code="S0", media_code=None,
                    plants_per_vessel=None, qty=100)  # fmt: skip
    subcultured(tech, seeds, used=2, children=2, per_child=3, stage_code="P1")

    assert [s for s in factors(supervisor, ALL_TIME) if s.batch_id == seeds] == []


def test_f7_a_session_across_stored_units_is_still_left_out(
    tech: User, supervisor: User, plant: int
) -> None:
    parent = jars(tech, plant, plants_per_vessel=None)
    subcultured(tech, parent, used=2, children=2, per_child=3, count_unit="plant")

    assert factors(supervisor, ALL_TIME) == ()


# --------------------------------------------- F9: availability's batches


def test_f9_each_counted_batch_carries_its_plants_and_they_add_up(
    tech: User, plant: int
) -> None:
    hand_fixture(tech, plant)

    [found] = sellable_detail(tech, [plant]).values()

    assert {(b.live_count, b.plants, b.is_estimate) for b in found.batches} == {
        (10, 10, False),
        (12, 12, False),
        (4, 20, True),
    }
    assert sum(b.plants for b in found.batches) == found.units == 42


# ---------------------------------------------- query counts do not grow


def queries_of(read: object) -> int:
    with CaptureQueriesContext(connection) as captured:
        read()  # type: ignore[operator]
    return len(captured.captured_queries)


def test_chart_1_factors_and_sellable_read_the_same_whatever_the_batches(
    tech: User, supervisor: User, plant: int
) -> None:
    parent = jars(tech, plant, plants_per_vessel=5)
    subcultured(tech, parent, used=2, children=2, per_child=3)
    reads = (
        lambda: stage_now(supervisor, None),
        lambda: factors(supervisor, ALL_TIME),
        lambda: sellable([plant]),
    )
    once = [queries_of(read) for read in reads]
    for per in (None, 3, 7, 9):
        started(tech, plant, stage_code="P4", plants_per_vessel=per)
        subcultured(tech, parent, used=2, children=2, per_child=3)

    assert [queries_of(read) for read in reads] == once


# ------------------------------------------- the read models keep their names


def test_f4_cell_keeps_count_unit_meaning_the_figure_s_unit() -> None:
    cell = Cell("1", "plant", 1, 1, 60, 0, None, 0, is_estimate=True)

    assert (cell.count_unit, cell.is_estimate) == ("plant", True)
