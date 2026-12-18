"""U5.1b AC10–AC17, design F1–F15, §4.2: what each table counts, from events,
and who may see it.

Batches are made through the services, so their events are the real ones.
"""

import uuid
from collections.abc import Callable
from datetime import date

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.http import Http404
from django.test.utils import CaptureQueriesContext

from cucumber.accounts.permissions import NotAllowed
from cucumber.batches.growth import (
    Growth,
    LineCounted,
    LineEnd,
    SessionCounted,
    Stay,
    StayEnd,
    behind,
    factors,
    lines,
    stays,
)
from cucumber.batches.metrics import Period
from cucumber.batches.models import Batch, BatchStatus

# U5.8a: vessels count as plants in reports; with no number, one plant each.
from cucumber.batches.tests.conftest import VOID_REASON, started_old_mg
from cucumber.batches.tests.conftest import started_unnumbered as started
from cucumber.batches.tests.growth_measured import (
    ALL_TIME,
    ago,
    entry_of,
    event_on,
    jars,
    moved,
    started_on,
    subcultured,
)
from cucumber.core.tests.rows import as_system, run
from cucumber.core.tests.stock import log
from cucumber.events.models import Action, Event
from cucumber.events.moves import transfer
from cucumber.events.services import close, correct, split, void
from cucumber.events.subculture import quarantine, subculture_session
from cucumber.events.tests.test_move_services import a_move
from cucumber.events.tests.test_subculture_services import a_session, children_of
from cucumber.plants.tests.conftest import plant_in

pytestmark = pytest.mark.django_db

Read = Callable[[User, Period], tuple[object, ...]]
NURSERY = {"location_code": "nursery", "stage_code": "A1", "media_code": None}


@pytest.fixture
def plant(user: int) -> int:
    return plant_in("portfolio", user, sku="PHL004")


def session_of(by: User, parent: int) -> SessionCounted:
    [found] = [s for s in factors(by, ALL_TIME) if s.batch_id == parent]
    return found


def stay_of(by: User, batch: int, stage: str) -> Stay:
    [found] = [
        s for s in stays(by, ALL_TIME) if (s.batch_id, s.stage) == (batch, stage)
    ]
    return found


def entrants(by: User) -> set[tuple[int, str]]:
    return {(s.batch_id, s.stage) for s in stays(by, ALL_TIME)}


def line_of(by: User, top: int) -> LineCounted:
    [found] = [each for each in lines(by, ALL_TIME) if each.batch_id == top]
    return found


def taken_by(parent: int) -> int:
    return Event.objects.get(batch_id=parent, action=Action.SUBCULTURE).pk


# ------------------------------------------------------- multiplication


def test_ac13_5_jars_to_55_in_28_days(tech: User, supervisor: User, plant: int) -> None:
    parent = jars(tech, plant, days=28)
    subcultured(tech, parent, used=5, children=5, per_child=11)

    found = session_of(supervisor, parent)

    assert (found.used, found.made, found.cycle_days) == (5, 55, 28)
    assert (found.plant_pk, found.count_unit, found.day) == (plant, "plant", ago(0))
    assert (found.event_id, found.shown_id) == (taken_by(parent), "PHL004 · B001")


def test_ac10_children_in_another_unit_are_not_a_factor(
    tech: User, supervisor: User, plant: int
) -> None:
    subcultured(tech, jars(tech, plant), count_unit="plant")

    assert factors(supervisor, ALL_TIME) == ()


def test_f1_contaminated_units_of_the_session_are_not_used_or_made(
    tech: User, supervisor: User, plant: int
) -> None:
    parent = jars(tech, plant)
    subcultured(
        tech, parent, used=6, children=2, per_child=3,
        thrown=1, thrown_reason="contamination_fungal", kept=1,
    )  # fmt: skip

    found = session_of(supervisor, parent)

    assert (found.used, found.made) == (4, 6)


def test_ac12_a_germination_is_left_out(
    tech: User, supervisor: User, plant: int
) -> None:
    seeds = started_old_mg(
        tech, plant, stage_code="S0", container_type_code="jar",
        plants_per_vessel=None, qty=500,
    )  # fmt: skip
    subculture_session(uuid.uuid4(), tech, seeds, a_session(taken=100))

    assert factors(supervisor, ALL_TIME) == ()


def test_f5_put_on_is_the_latest_medium_entry_before_the_session(
    tech: User, supervisor: User, plant: int
) -> None:
    parent = jars(tech, plant, days=40)
    nursery = started_on(tech, plant, 41, **NURSERY)
    transfer(
        uuid.uuid4(), tech, nursery,
        a_move(qty=3, destination_id=parent),
    )  # fmt: skip
    move_in = Event.objects.get(batch_id=parent, action=Action.TRANSFER).pk
    event_on(move_in, ago(10))  # first: the correction keeps the date
    correct(supervisor, move_in, "correction_wrong_media_code", media_code="M003")
    subcultured(tech, parent)

    assert session_of(supervisor, parent).cycle_days == 10


@pytest.mark.parametrize("apart", ["split", "quarantine"])
def test_f5_a_set_apart_child_uses_its_parent_s_date(
    tech: User, supervisor: User, plant: int, apart: str
) -> None:
    parent = jars(tech, plant, days=30)
    if apart == "split":
        [child] = split(uuid.uuid4(), tech, parent, 10, "shelf").batch_ids
        [child] = split(uuid.uuid4(), tech, child, 5, "again").batch_ids
    else:
        [child] = quarantine(uuid.uuid4(), tech, parent, 10).batch_ids
        run("UPDATE batches SET quarantined = false WHERE id = %s", [child])
    subcultured(tech, child)

    assert session_of(supervisor, child).cycle_days == 30


def test_f5_no_put_on_date_still_counts(
    tech: User, supervisor: User, plant: int
) -> None:
    parent = started(tech, plant, location_code="lab", stage_code="P4", media_code=None)
    subcultured(tech, parent)

    found = session_of(supervisor, parent)

    assert (found.used, found.cycle_days) == (1, None)


def test_f14_an_imported_parent_counts_but_gives_no_cycle(
    tech: User, supervisor: User, plant: int
) -> None:
    parent = jars(tech, plant, days=30, note="V2 PHL004/A/P1 Kim")
    [apart] = split(uuid.uuid4(), tech, parent, 10, "shelf").batch_ids
    subcultured(tech, parent)
    subcultured(tech, apart)

    assert [s.cycle_days for s in factors(supervisor, ALL_TIME)] == [None, None]


# --------------------------------------------------------------- stages


def test_ac14_its_own_stage_change_finishes_the_stay(
    tech: User, supervisor: User, plant: int
) -> None:
    batch = started_on(tech, plant, 20)
    moved(tech, batch, "A1", days=6)

    found = stay_of(supervisor, batch, "P2")

    assert (found.entered_on, found.moved_on) == (ago(20), ago(6))
    assert (found.end, found.days) == (StayEnd.FINISHED, 14)
    assert stay_of(supervisor, batch, "A1").end == StayEnd.RUNNING


def test_ac14_a_grandchild_finishes_the_child_s_stay_not_the_parent_s(
    tech: User, supervisor: User, plant: int
) -> None:
    parent = jars(tech, plant, days=30, stage_code="P1")
    [child] = subcultured(tech, parent, per_child=10, days=20, stage_code="P1")
    subcultured(tech, child, days=5, stage_code="P2")

    old, young = stay_of(supervisor, parent, "P1"), stay_of(supervisor, child, "P1")

    assert (young.end, young.days) == (StayEnd.FINISHED, 15)
    assert (old.end, old.days, old.moved_on) == (StayEnd.RUNNING, None, ago(5))


def test_ac14_a_direct_child_at_a_higher_stage_finishes_the_stay(
    tech: User, supervisor: User, plant: int
) -> None:
    parent = jars(tech, plant, days=30, stage_code="P1")
    subcultured(tech, parent, days=9, stage_code="P2")

    found = stay_of(supervisor, parent, "P1")

    assert (found.end, found.days) == (StayEnd.FINISHED, 21)


def test_ac14_a_closed_batch_with_no_higher_stage_ended_without_a_time(
    tech: User, supervisor: User, plant: int
) -> None:
    batch = started(tech, plant, qty=1)
    log(tech, batch, "out", qty_out=1, reason_code="out_given_away")
    close(uuid.uuid4(), supervisor, batch)

    found = stay_of(supervisor, batch, "P2")

    assert (found.end, found.days, found.moved_on, found.is_open) == (
        StayEnd.ENDED,
        None,
        None,
        False,
    )


def test_f7_a_lower_move_and_back_is_one_stay(
    tech: User, supervisor: User, plant: int
) -> None:
    batch = started_on(tech, plant, 30)
    moved(tech, batch, "P1", days=20)

    assert stay_of(supervisor, batch, "P2").end == StayEnd.ENDED
    assert stay_of(supervisor, batch, "P2").moved_on is None

    moved(tech, batch, "P2", days=10)

    assert stay_of(supervisor, batch, "P2").entered_on == ago(30)
    assert stay_of(supervisor, batch, "P1").days == 10


def test_f7_stock_moved_apart_is_not_a_new_entrant(
    tech: User, supervisor: User, plant: int
) -> None:
    parent = jars(tech, plant)
    split(uuid.uuid4(), tech, parent, 10, "shelf")
    quarantine(uuid.uuid4(), tech, parent, 5)
    transfer(
        uuid.uuid4(), tech, parent,
        a_move(qty=3, stage_code="P2", media_code=None),
    )  # fmt: skip

    assert entrants(supervisor) == {(parent, "P2")}


def test_f7_what_a_split_child_does_counts_as_its_parent_s(
    tech: User, supervisor: User, plant: int
) -> None:
    parent = jars(tech, plant)
    [child] = split(uuid.uuid4(), tech, parent, 10, "shelf").batch_ids
    moved(tech, child, "A1")

    assert entrants(supervisor) == {(parent, "P2")}
    assert stay_of(supervisor, parent, "P2").moved_on == ago(0)


def test_f7_a_split_child_s_own_move_finishes_its_parent_s_stay(
    tech: User, supervisor: User, plant: int
) -> None:
    parent = jars(tech, plant, days=30)
    [child] = split(uuid.uuid4(), tech, parent, 10, "shelf").batch_ids
    moved(tech, child, "A1")

    stay = stay_of(supervisor, parent, "P2")

    assert (stay.end, stay.days) == (StayEnd.FINISHED, 30)


def test_f7_a_split_child_s_child_finishes_its_parent_s_stay(
    tech: User, supervisor: User, plant: int
) -> None:
    parent = jars(tech, plant, days=30)
    [child] = split(uuid.uuid4(), tech, parent, 10, "shelf").batch_ids
    subcultured(tech, child, stage_code="A1")

    stay = stay_of(supervisor, parent, "P2")

    assert (stay.end, stay.days) == (StayEnd.FINISHED, 30)


def test_f7_an_open_split_child_keeps_its_closed_parent_s_stay_running(
    tech: User, supervisor: User, plant: int
) -> None:
    parent = jars(tech, plant)
    split(uuid.uuid4(), tech, parent, 100, "shelf")
    close(uuid.uuid4(), supervisor, parent)
    assert not Batch.objects.filter(pk=parent, status=BatchStatus.OPEN).exists()

    assert stay_of(supervisor, parent, "P2").end is StayEnd.RUNNING


def test_f7_children_at_another_stage_are_entrants(
    tech: User, supervisor: User, plant: int
) -> None:
    parent = jars(tech, plant)
    [child] = subcultured(tech, parent, stage_code="P1")
    [sent] = transfer(uuid.uuid4(), tech, parent, a_move(qty=3)).batch_ids

    assert entrants(supervisor) == {(parent, "P2"), (child, "P1"), (sent, "A1")}


def test_f8_a_transfer_into_an_existing_batch_credits_nothing(
    tech: User, supervisor: User, plant: int
) -> None:
    source = started(tech, plant)
    into = started(tech, plant, **NURSERY)
    transfer(uuid.uuid4(), tech, source, a_move(qty=3, destination_id=into))

    assert stay_of(supervisor, source, "P2").moved_on is None


def test_ac15_through_a_grandchild_and_a_skipped_stage(
    tech: User, supervisor: User, plant: int
) -> None:
    parent = jars(tech, plant, days=10, stage_code="P1")
    [child] = subcultured(tech, parent, per_child=10, days=8, stage_code="P1")
    moved(tech, child, "A1", days=3)

    found = stay_of(supervisor, parent, "P1")

    assert found.moved_on == ago(3)
    assert (parent, "P2") not in entrants(supervisor)


def test_f8_the_order_is_the_current_sort_order(
    tech: User, supervisor: User, plant: int
) -> None:
    batch = started(tech, plant, stage_code="P1")
    moved(tech, batch, "P2")
    with as_system():  # only a migration may reorder stages (U0.9)
        run("UPDATE stages SET sort_order = -1 WHERE code = 'P2'", [])

    assert stay_of(supervisor, batch, "P1").moved_on is None


def test_f11_the_highest_stage_has_no_stay(
    tech: User, supervisor: User, plant: int
) -> None:
    batch = started(tech, plant)
    moved(tech, batch, "P4")

    assert entrants(supervisor) == {(batch, "P2")}


def test_f14_an_imported_line_is_left_out_of_stages_and_saleable(
    tech: User, supervisor: User, plant: int
) -> None:
    imported = jars(tech, plant, note="V2 PHL004/A/P1 Kim")
    subcultured(tech, imported, stage_code="P1")

    assert stays(supervisor, ALL_TIME) == ()
    assert lines(supervisor, ALL_TIME) == ()


# ------------------------------------------------------ weeks to saleable


def test_f12_days_to_the_first_saleable_stage_anywhere_in_the_line(
    tech: User, supervisor: User, plant: int
) -> None:
    top = jars(tech, plant, days=100)
    [first] = subcultured(tech, top, per_child=10, days=60)
    [second] = subcultured(tech, top, per_child=10, days=60)
    moved(tech, second, "P4", days=10)
    moved(tech, first, "P4", days=30)

    found = line_of(supervisor, top)

    assert (found.end, found.days, found.saleable_batch_id) == (
        LineEnd.ARRIVED,
        70,
        first,
    )
    assert (found.started_on, found.saleable_on) == (ago(100), ago(30))
    assert [each.batch_id for each in lines(supervisor, ALL_TIME)] == [top]


def test_f13_a_line_that_starts_saleable_is_left_out(
    tech: User, supervisor: User, plant: int
) -> None:
    started(tech, plant, location_code="nursery", stage_code="P4", media_code=None)

    assert lines(supervisor, ALL_TIME) == ()


def test_f12_open_and_ended_lines_are_apart(
    tech: User, supervisor: User, plant: int
) -> None:
    growing = started(tech, plant)
    gone = started(tech, plant, qty=1)
    log(tech, gone, "out", qty_out=1, reason_code="out_given_away")
    close(uuid.uuid4(), supervisor, gone)

    assert line_of(supervisor, growing).end == LineEnd.NOT_YET
    assert line_of(supervisor, gone).end == LineEnd.ENDED
    assert line_of(supervisor, growing).days is None


def test_f12_a_top_batch_with_no_medium_starts_at_its_intake(
    tech: User, supervisor: User, plant: int
) -> None:
    top = started_on(tech, plant, 14, **NURSERY)
    moved(tech, top, "P4")

    assert line_of(supervisor, top).days == 14


# ------------------------------------------------- AC8, AC9: changes, ranges


def test_ac8_a_void_takes_each_figure_back(
    tech: User, supervisor: User, plant: int
) -> None:
    top = jars(tech, plant)
    subcultured(tech, top, stage_code="P1")
    void(supervisor, taken_by(top), VOID_REASON)

    assert factors(supervisor, ALL_TIME) == ()
    assert entrants(supervisor) == {(top, "P2")}

    void(supervisor, entry_of(top), VOID_REASON)

    assert (stays(supervisor, ALL_TIME), lines(supervisor, ALL_TIME)) == ((), ())


def test_ac8_a_correction_moves_each_figure(
    tech: User, supervisor: User, plant: int
) -> None:
    top = jars(tech, plant)
    subcultured(tech, top, used=2)
    event = moved(tech, top, "A1")
    correct(supervisor, taken_by(top), "correction_wrong_quantity", qty_out=3)
    correct(supervisor, event, "correction_wrong_date", stage_to="P4")

    assert session_of(supervisor, top).used == 3
    assert line_of(supervisor, top).end == LineEnd.ARRIVED


@pytest.mark.parametrize("read", [factors, stays, lines])
def test_ac9_both_ends_of_a_range_count(
    tech: User,
    supervisor: User,
    plant: int,
    read: Read,
) -> None:
    top = jars(tech, plant, days=10)
    subcultured(tech, top, days=10)
    day: date = ago(10)

    assert read(supervisor, Period(day, day)) != ()
    assert read(supervisor, Period(ago(9), None)) == ()
    assert read(supervisor, Period(None, ago(11))) == ()


# ------------------------------------------------------------ AC7: behind


def test_ac7_what_is_behind_a_line_is_that_line(
    tech: User, supervisor: User, plant: int
) -> None:
    top = jars(tech, plant, stage_code="P1")
    [child] = subcultured(tech, top, stage_code="P2")
    other = jars(
        tech, plant_in("portfolio", tech.pk, sku="PHL005", full_name="White Knight")
    )

    factor = behind(supervisor, Growth.FACTOR, ALL_TIME, str(plant), "plant")
    stage = behind(supervisor, Growth.STAGE, ALL_TIME, "P2", "")
    sale = behind(supervisor, Growth.SALEABLE, ALL_TIME, str(plant), "")

    assert [s.batch_id for s in factor] == [top]
    assert {s.batch_id for s in stage} == {child, other}
    assert [s.batch_id for s in sale] == [top]


@pytest.mark.parametrize(
    ("by", "key", "unit"),
    [
        (Growth.FACTOR, "999999", "vessel"),
        (Growth.FACTOR, "abc", "vessel"),
        (Growth.FACTOR, "PLANT", "vessel"),  # P vessels are in plants (U5.8a)
        (Growth.FACTOR, "PLANT", ""),
        (Growth.STAGE, "P4", ""),
        (Growth.STAGE, "P2", "vessel"),
        (Growth.STAGE, "'; DROP TABLE batches;--", ""),
        (Growth.SALEABLE, "999999", ""),
        (Growth.SALEABLE, "PLANT", "vessel"),
    ],
)
def test_a_line_that_is_not_there_is_not_found(
    tech: User, supervisor: User, plant: int, by: Growth, key: str, unit: str
) -> None:
    subcultured(tech, jars(tech, plant))

    with pytest.raises(Http404):
        behind(supervisor, by, ALL_TIME, str(plant) if key == "PLANT" else key, unit)


# ------------------------------------------------------------ roles, speed


@pytest.mark.parametrize("read", [factors, stays, lines])
@pytest.mark.parametrize("fixture", ["admin", "supervisor", "tech", "read_only"])
def test_every_role_may_read(
    request: pytest.FixtureRequest,
    fixture: str,
    read: Read,
) -> None:
    assert read(request.getfixturevalue(fixture), ALL_TIME) == ()


@pytest.mark.parametrize("read", [factors, stays, lines])
@pytest.mark.parametrize("fixture", ["no_role", "deactivated_tech"])
def test_others_are_refused(
    request: pytest.FixtureRequest,
    fixture: str,
    read: Read,
) -> None:
    with pytest.raises(NotAllowed):
        read(request.getfixturevalue(fixture), ALL_TIME)


def queries(by: User, read: Read) -> int:
    with CaptureQueriesContext(connection) as captured:
        read(by, ALL_TIME)
    return len(captured.captured_queries)


def family(tech: User, plant: int) -> int:
    top = jars(tech, plant)
    [child] = subcultured(tech, top, per_child=10, stage_code="P1")
    split(uuid.uuid4(), tech, child, 2, "shelf")
    subcultured(tech, child)
    return top


@pytest.mark.parametrize("read", [factors, stays, lines])
def test_more_families_take_no_more_queries(
    tech: User,
    supervisor: User,
    plant: int,
    read: Read,
) -> None:
    top = family(tech, plant)
    once = queries(supervisor, read)
    for _ in range(5):
        family(tech, plant)

    assert queries(supervisor, read) == once
    assert len(children_of(top)) == 1
