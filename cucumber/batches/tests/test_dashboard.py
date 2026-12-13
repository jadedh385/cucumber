"""U5.3 AC2–AC6, AC11, AC12, design F3–F11, F17, §4: the Dashboard's figures.

Charts 2–6 must be the Metrics tables' own cells (AC3), so each is checked
against the table's function on the same batches. Batches are made through
the services, so their events are the real ones.
"""

import uuid
from datetime import date

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.http import Http404
from django.test.utils import CaptureQueriesContext

from cucumber.batches import growth
from cucumber.batches.dashboard import NowCell, board, now_behind, stage_now
from cucumber.batches.growth import (
    factor_cells,
    factors,
    read_family,
    stage_cells,
    stays,
)
from cucumber.batches.metrics import (
    EVERYTHING,
    By,
    Period,
    Scope,
    behind,
    cells,
    metric_batches,
    mine_of,
    scoped,
)
from cucumber.batches.tests.available_stock import plants_at, quarantined

# U5.8a: vessels count as plants in reports; with no number, one plant each.
from cucumber.batches.tests.conftest import started_unnumbered as started
from cucumber.batches.tests.growth_measured import jars, moved, subcultured
from cucumber.batches.tests.measured import (
    ALL_TIME,
    contaminate,
    five_batches,
    five_used_55_made,
    table,
)
from cucumber.core.audit import Reason
from cucumber.core.dates import bangkok_today, iso_week
from cucumber.core.tests.rows import as_system, run
from cucumber.core.tests.stock import not_allowed
from cucumber.events.services import close
from cucumber.plants.tests.conftest import plant_in

pytestmark = pytest.mark.django_db

BEFORE_ANY = Period(date(2001, 1, 1), date(2001, 1, 2))


@pytest.fixture
def plant(user: int) -> int:
    return plant_in("portfolio", user, sku="PHL004")


@pytest.fixture
def other_plant(user: int) -> int:
    return plant_in("portfolio", user, sku="PHL005", full_name="Birkin")


def emptied(by: User, plant: int) -> int:
    """An open Lab batch with nothing left in it."""
    batch = started(by, plant)
    contaminate(by, batch, 12)
    return batch


def at_reserved_stage(by: User, plant: int, qty: int) -> int:
    """A Nursery batch at P3: reserved, so inactive with no `sort_order`."""
    with as_system():  # only a migration may change stages (U0.9)
        run("UPDATE stages SET active = true, sort_order = 1000 WHERE code = 'P3'", [])
    batch = plants_at(by, plant, qty, stage="P3")
    with as_system(Reason("archive_no_longer_used")):
        run("UPDATE stages SET active = false, sort_order = NULL WHERE code = 'P3'", [])
    return batch


def a_week_of_everything(tech: User, plant: int) -> None:
    """Something behind each of charts 2–6."""
    batches = five_batches(tech, plant)
    contaminate(tech, batches[0], 3)
    five_used_55_made(tech, batches[1])
    parent = jars(tech, plant)
    for _ in range(5):
        subcultured(tech, parent, used=2, children=2, per_child=3)
    moved(tech, batches[2], "P4")


# ---------------------------------------------------------- AC2: chart 1


def test_ac2_open_units_by_stage_and_unit_quarantined_apart(
    tech: User, supervisor: User, plant: int
) -> None:
    plants_at(tech, plant, 10, stage="P1")
    twenty = plants_at(tech, plant, 20, stage="P2")
    quarantined(tech, twenty, 4)
    started(tech, plant)  # 12 vessels at P2
    emptied(tech, plant)
    close(uuid.uuid4(), tech, emptied(tech, plant))
    plants_at(tech, plant, 7, stage=None)  # an unstaged Nursery batch
    at_reserved_stage(tech, plant, 5)

    assert stage_now(supervisor, None) == (
        NowCell("P1", "plant", False, 1, 10),
        NowCell("P2", "plant", False, 2, 16 + 12),  # vessels join plants (U5.8a)
        NowCell("P3", "plant", False, 1, 5),  # no rank: after the ranked ones
        NowCell("", "plant", False, 1, 7),  # no stage: last
        NowCell("P2", "plant", True, 1, 4),
    )


def test_ac2_batches_at_one_stage_add_up(
    tech: User, supervisor: User, plant: int
) -> None:
    started(tech, plant)
    started(tech, plant, qty=8)

    assert stage_now(supervisor, None) == (NowCell("P2", "plant", False, 2, 20),)


def test_ac6_chart_1_follows_the_plant(
    tech: User, supervisor: User, plant: int, other_plant: int
) -> None:
    started(tech, plant)
    plants_at(tech, other_plant, 9, stage="P1")

    assert stage_now(supervisor, other_plant) == (NowCell("P1", "plant", False, 1, 9),)


def test_f9_the_list_behind_a_bar_is_the_bar_s_batches(
    tech: User, supervisor: User, plant: int
) -> None:
    one, two = started(tech, plant), started(tech, plant)
    quarantined(tech, one, 2)
    nine = plants_at(tech, plant, 9, stage="P2")
    plants_at(tech, plant, 9, stage="P1")

    found = now_behind(supervisor, None, "P2", "plant", is_quarantined=False)

    assert {each.pk for each in found} == {one, two, nine}  # U5.8a: one bar


def test_f9_no_stage_has_its_own_list(tech: User, supervisor: User, plant: int) -> None:
    unstaged = plants_at(tech, plant, 7, stage=None)

    [found] = now_behind(supervisor, None, "", "plant", is_quarantined=False)

    assert found.pk == unstaged


@pytest.mark.parametrize(
    ("stage", "unit", "is_quarantined"),
    [("P1", "plant", False), ("P2", "vessel", False), ("P2", "plant", True)],
)
def test_f9_a_bar_with_nothing_behind_it_is_a_404(
    tech: User,
    supervisor: User,
    plant: int,
    stage: str,
    unit: str,
    is_quarantined: bool,
) -> None:
    started(tech, plant)

    with pytest.raises(Http404):
        now_behind(supervisor, None, stage, unit, is_quarantined)


def test_chart_1_needs_view_dashboards(no_role: User) -> None:
    with not_allowed():
        stage_now(no_role, None)


# --------------------------------------------------- AC3: the tables' cells


def test_ac3_charts_2_to_6_are_the_tables_cells(
    tech: User, supervisor: User, plant: int
) -> None:
    a_week_of_everything(tech, plant)

    found = board(supervisor, ALL_TIME, EVERYTHING)

    assert found.weeks == table(supervisor, By.WEEK)
    assert found.output == table(supervisor, By.OUTPUT)
    assert found.media == table(supervisor, By.MEDIUM)
    assert found.factors == factor_cells(factors(supervisor, ALL_TIME))
    assert found.stages == stage_cells(stays(supervisor, ALL_TIME))
    assert found.weeks and found.output and found.media
    assert found.factors and found.stages
    assert (found.my_weeks, found.my_output, found.my_media) == (None, None, None)


def test_ac3_with_a_plant_they_are_that_plant_s_cells(
    tech: User, supervisor: User, plant: int, other_plant: int
) -> None:
    a_week_of_everything(tech, plant)
    a_week_of_everything(tech, other_plant)
    only = Scope(plant_pk=plant)

    found = board(supervisor, ALL_TIME, only)

    for by, shown in (
        (By.WEEK, found.weeks),
        (By.OUTPUT, found.output),
        (By.MEDIUM, found.media),
    ):
        assert shown == cells(metric_batches(supervisor, by, ALL_TIME, only), by)
        assert {
            each.plant_pk for each in metric_batches(supervisor, by, ALL_TIME, only)
        } == {plant}
    assert found.factors == factor_cells(
        each for each in factors(supervisor, ALL_TIME) if each.plant_pk == plant
    )
    assert found.stages == stage_cells(
        each for each in stays(supervisor, ALL_TIME) if each.plant_pk == plant
    )


def test_f17_chart_6_reads_its_own_dates(
    tech: User, supervisor: User, plant: int
) -> None:
    a_week_of_everything(tech, plant)

    found = board(supervisor, BEFORE_ANY, EVERYTHING, stages_period=ALL_TIME)

    assert found.weeks == ()
    assert found.stages == stage_cells(stays(supervisor, ALL_TIME))


# ------------------------------------------------------- AC5, AC6: figures


def test_ac5_rates_below_5_batches_have_no_figure(
    tech: User, supervisor: User, plant: int
) -> None:
    for _ in range(4):
        started(tech, plant)

    [week] = board(supervisor, ALL_TIME, EVERYTHING).weeks

    assert (week.batches, week.percent) == (4, None)


def test_ac6_dates_change_charts_2_to_5_but_not_chart_1(
    tech: User, supervisor: User, plant: int
) -> None:
    a_week_of_everything(tech, plant)
    every = board(supervisor, ALL_TIME, EVERYTHING)

    found = board(supervisor, BEFORE_ANY, EVERYTHING)

    assert (found.weeks, found.output, found.media, found.factors, found.stages) == (
        (), (), (), (), (),
    )  # fmt: skip
    assert found.now == every.now != ()


def test_ac6_a_plant_changes_all_six(
    tech: User, supervisor: User, plant: int, other_plant: int
) -> None:
    a_week_of_everything(tech, plant)

    found = board(supervisor, ALL_TIME, Scope(plant_pk=other_plant))

    for chart in (found.now, found.weeks, found.output, found.media):
        assert chart == ()
    assert (found.factors, found.stages) == ((), ())


# ------------------------------------------------------- AC11: "Just me"


def test_ac11_just_me_is_the_person_s_own_batches_beside_the_team_s(
    tech: User, other_tech: User, plant: int
) -> None:
    contaminate(tech, five_batches(tech, plant)[0], 2)
    five_batches(other_tech, plant)
    five_used_55_made(tech, started(tech, plant))
    mine = Scope(is_mine=True)

    found = board(tech, ALL_TIME, mine)

    own = metric_batches(tech, By.WEEK, ALL_TIME, mine)
    assert {each.staff_id for each in own} == {tech.pk}
    assert found.my_weeks == cells(own, By.WEEK) != found.weeks
    assert found.my_output == cells(
        metric_batches(tech, By.OUTPUT, ALL_TIME, mine), By.OUTPUT
    )
    assert found.my_media == cells(
        metric_batches(tech, By.MEDIUM, ALL_TIME, mine), By.MEDIUM
    )


def test_ac11_just_me_keeps_the_plant(tech: User, plant: int, other_plant: int) -> None:
    five_batches(tech, plant)
    five_batches(tech, other_plant)

    [week] = board(tech, ALL_TIME, Scope(plant_pk=plant, is_mine=True)).my_weeks or ()

    assert week.batches == 5


def test_ac11_just_me_never_counts_an_imported_batch(
    tech: User, supervisor: User, plant: int
) -> None:
    started(tech, plant, note="V2 PHL004/A/P1 Kim")  # imported
    ordinary = started(tech, plant)

    found = scoped(
        tech, metric_batches(supervisor, By.PLANT, ALL_TIME), Scope(is_mine=True)
    )

    assert {each.counted.batch_id for each in found} == {ordinary}


def test_f4_scoped_by_plant(
    tech: User, supervisor: User, plant: int, other_plant: int
) -> None:
    mine = started(tech, plant)
    started(tech, other_plant)

    found = scoped(
        supervisor, metric_batches(supervisor, By.PLANT, ALL_TIME), Scope(plant)
    )

    assert [each.counted.batch_id for each in found] == [mine]


def test_f4_scoped_everything_keeps_everything(
    tech: User, supervisor: User, plant: int
) -> None:
    started(tech, plant)
    found = metric_batches(supervisor, By.PLANT, ALL_TIME)

    assert scoped(supervisor, found, EVERYTHING) == found


def test_f13_the_line_behind_a_bar_keeps_the_scope(
    tech: User, other_tech: User, plant: int, other_plant: int
) -> None:
    mine = five_batches(tech, plant)
    five_batches(other_tech, plant)
    five_batches(tech, other_plant)
    week = iso_week(bangkok_today())

    found = behind(tech, By.WEEK, ALL_TIME, week, "plant", Scope(plant, is_mine=True))

    assert {each.counted.batch_id for each in found} == set(mine)


def test_f4_a_growth_line_keeps_the_plant(
    tech: User, supervisor: User, plant: int, other_plant: int
) -> None:
    a_week_of_everything(tech, plant)
    a_week_of_everything(tech, other_plant)

    found = growth.behind(supervisor, growth.Growth.STAGE, ALL_TIME, "P2", "", plant)

    assert found and {each.plant_pk for each in found} == {plant}


def test_f5_a_stay_carries_its_plant(tech: User, supervisor: User, plant: int) -> None:
    moved(tech, started(tech, plant), "P4")

    [found] = stays(supervisor, ALL_TIME)

    assert found.plant_pk == plant


# ------------------------------------------- AC12: only ever one's own


@pytest.mark.parametrize("fixture", ["admin", "supervisor", "tech"])
def test_ac12_just_me_is_always_the_signed_in_person(
    request: pytest.FixtureRequest, fixture: str
) -> None:
    who = request.getfixturevalue(fixture)

    assert mine_of(who) == who.pk


def test_ac12_read_only_has_no_figures_of_its_own(read_only: User) -> None:
    with not_allowed():
        mine_of(read_only)


def test_ac12_read_only_is_refused_before_anything_is_read(
    read_only: User, tech: User, plant: int
) -> None:
    five_batches(tech, plant)

    with CaptureQueriesContext(connection) as queries, not_allowed():
        board(read_only, ALL_TIME, Scope(is_mine=True))

    assert len(queries) == 1  # `require` reads the person's standing


@pytest.mark.parametrize("call", ["metric_batches", "behind", "scoped"])
def test_ac12_every_reader_refuses_read_only_just_me(
    read_only: User, tech: User, plant: int, call: str
) -> None:
    five_batches(tech, plant)
    mine = Scope(is_mine=True)
    week = iso_week(bangkok_today())

    with not_allowed():
        match call:
            case "metric_batches":
                metric_batches(read_only, By.WEEK, ALL_TIME, mine)
            case "behind":
                behind(read_only, By.WEEK, ALL_TIME, week, "vessel", mine)
            case _:
                scoped(read_only, (), mine)


# ------------------------------------------------------- F3: one read each


def test_f3_a_family_passed_in_gives_the_same_answer(
    tech: User, supervisor: User, plant: int
) -> None:
    a_week_of_everything(tech, plant)
    family = read_family()

    assert factors(supervisor, ALL_TIME, family) == factors(supervisor, ALL_TIME)
    assert stays(supervisor, ALL_TIME, family) == stays(supervisor, ALL_TIME)


def board_queries(by_user: User) -> int:
    with CaptureQueriesContext(connection) as captured:
        board(by_user, ALL_TIME, Scope(is_mine=True))
    return len(captured.captured_queries)


def test_f3_more_batches_take_no_more_queries(tech: User, plant: int) -> None:
    a_week_of_everything(tech, plant)
    once = board_queries(tech)
    a_week_of_everything(tech, plant)
    for _ in range(20):
        plants_at(tech, plant, 3, stage="P1")

    assert board_queries(tech) == once
