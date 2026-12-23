"""U2.2 AC1–AC11, design §4.1, §10: which Lab batches are due or overdue.

The clock is never frozen: batches are started now, and the rule is asked
for a later `today`, as the count sheet's overdue tests do (backdating stops
at 7 days). Stage P2 has 14 days unless a test says otherwise.
"""

import logging
import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.test.utils import CaptureQueriesContext

from cucumber.accounts.permissions import NotAllowed
from cucumber.batches.due import (
    DueRow,
    counts_of,
    due_counts,
    due_row,
    due_rows,
    stages_with_days,
)
from cucumber.batches.models import Batch
from cucumber.batches.tests.conftest import started
from cucumber.core.audit import Reason
from cucumber.core.dates import bangkok_today
from cucumber.core.tests.rows import as_system, make_batch, reason_code, update
from cucumber.core.tests.stock import log
from cucumber.events.models import Event
from cucumber.events.services import close, split, void
from cucumber.events.subculture import Session, release, subculture_session
from cucumber.events.tests.test_subculture_services import quarantined
from cucumber.plants.tests.conftest import plant_in
from cucumber.references.models import Stage

pytestmark = pytest.mark.django_db

DAYS = 14
VOID_REASON = "void_wrong_batch"


def set_days(code: str, days: int | None) -> None:
    with as_system():
        Stage.objects.filter(code=code).update(default_subculture_days=days)


def later(days: int) -> date:
    return bangkok_today() + timedelta(days=days)


def rows_on(by: User, today: date) -> list[DueRow]:
    return due_rows(by, today)


def listed(by: User, today: date) -> list[int]:
    return [row.batch.pk for row in rows_on(by, today)]


@pytest.fixture(autouse=True)
def p2_days() -> None:
    set_days("P2", DAYS)


@pytest.fixture
def plant(user: int) -> int:
    return plant_in("portfolio", user, sku="PHL004")


@pytest.fixture
def batch(tech: User, plant: int) -> int:
    """PHL004 · B001: 12 vessels, Lab at P2, on M001, started now."""
    return started(tech, plant)


def session(**overrides: object) -> Session:
    values: dict[str, object] = {
        "taken": 12,
        "children": 2,
        "per_child": 3,
        "count_unit": "plant",
        "container_type_code": "jar",
        "media_code": "M001",
        "stage_code": "P1",
        **overrides,
    }
    return Session(**values)  # type: ignore[arg-type]


# ------------------------------------------------- AC1, AC2, AC5: the edges
def test_a_batch_is_not_listed_the_day_before_it_is_due(tech: User, batch: int) -> None:
    assert listed(tech, later(DAYS - 1)) == []


def test_a_batch_is_due_today_on_day_n(tech: User, batch: int) -> None:
    [row] = rows_on(tech, later(DAYS))

    assert (row.batch.pk, row.days_late, row.due_on) == (batch, 0, later(DAYS))
    assert row.started_on == bangkok_today()


def test_a_batch_is_one_day_late_on_day_n_plus_one(tech: User, batch: int) -> None:
    [row] = rows_on(tech, later(DAYS + 1))

    assert row.days_late == 1


def test_a_stage_with_no_days_is_never_listed(tech: User, batch: int) -> None:
    set_days("P2", None)

    assert listed(tech, later(400)) == []
    assert due_counts(later(400)) == (0, 0)


def test_the_start_is_the_bangkok_date_not_the_utc_date(tech: User, batch: int) -> None:
    """00:30 in Bangkok on 2 Dec is still 1 Dec in UTC."""
    one = Batch.objects.select_related("plant", "stage").get(pk=batch)
    moment = datetime(2026, 12, 1, 17, 30, tzinfo=UTC)

    assert due_row(one, (moment, "start"), date(2026, 12, 15)) is None
    row = due_row(one, (moment, "start"), date(2026, 12, 16))
    assert row is not None
    assert (row.started_on, row.due_on) == (date(2026, 12, 2), date(2026, 12, 16))


# ----------------------------------------------------------- AC3: the clock
def test_a_count_does_not_move_the_clock(tech: User, batch: int) -> None:
    log(tech, batch, "count", counted_qty=11)

    [row] = rows_on(tech, later(DAYS))
    assert row.started_on == bangkok_today()


def test_a_started_batch_says_started(tech: User, batch: int) -> None:
    [row] = rows_on(tech, later(DAYS))

    assert row.started_by == "start"


def test_a_batch_with_no_events_is_left_out_and_logged(
    tech: User, plant: int, caplog: pytest.LogCaptureFixture
) -> None:
    empty = make_batch(
        plant, tech.pk, location_code="lab", stage_code="P2", live_count=5
    )

    with caplog.at_level(logging.WARNING):
        assert listed(tech, later(400)) == []
    assert f"Batch {empty} " in caplog.text


# --------------------------------------------- AC4, F5: a stage change
def test_a_stage_change_uses_the_new_stages_days_and_keeps_the_start(
    tech: User, batch: int
) -> None:
    set_days("P4", 7)
    log(tech, batch, "stage_change", stage_to="P4")

    [row] = rows_on(tech, later(7))
    assert (row.due_on, row.started_on) == (later(7), bangkok_today())


# ------------------------------------------- AC6, AC7: a subculture, a void
def test_a_subculture_taking_the_last_units_takes_the_parent_off(
    tech: User, batch: int
) -> None:
    subculture_session(uuid.uuid4(), tech, batch, session(taken=12))

    assert batch not in listed(tech, later(DAYS))


def test_units_left_in_the_parent_keep_it_listed(tech: User, batch: int) -> None:
    subculture_session(uuid.uuid4(), tech, batch, session(taken=8))

    assert batch in listed(tech, later(DAYS))


def test_a_subculture_that_takes_no_units_changes_nothing_for_the_parent(
    tech: User, batch: int
) -> None:
    log(tech, batch, "count", counted_qty=12)  # a Count is what an event of 0 is like

    assert batch in listed(tech, later(DAYS))


def test_children_start_their_own_clock_and_say_subcultured(
    tech: User, batch: int
) -> None:
    subculture_session(uuid.uuid4(), tech, batch, session(taken=8, stage_code="P2"))

    rows = {r.batch.parent_batch_id: r for r in rows_on(tech, later(DAYS))}
    child = rows[batch]
    assert (child.started_by, child.started_on) == ("subculture", bangkok_today())


def test_voiding_the_subculture_brings_the_parent_back(tech: User, batch: int) -> None:
    operation = uuid.uuid4()
    subculture_session(operation, tech, batch, session(taken=12))
    event = Event.objects.filter(operation_id=operation, batch_id=batch).first()
    assert event is not None

    void(tech, event.pk, VOID_REASON)

    assert batch in listed(tech, later(DAYS))


# ----------------------------------------- H1: children of a parent's clock
def test_a_split_child_takes_its_parents_clock(tech: User, batch: int) -> None:
    split(uuid.uuid4(), tech, batch, 4, "a note")

    rows = rows_on(tech, later(DAYS))

    assert len(rows) == 2
    assert {r.started_by for r in rows} == {"start"}
    assert {r.started_on for r in rows} == {bangkok_today()}


def test_a_split_of_a_split_walks_two_levels(tech: User, batch: int) -> None:
    split(uuid.uuid4(), tech, batch, 6, "first")
    [first] = Batch.objects.filter(parent_batch_id=batch)
    split(uuid.uuid4(), tech, first.pk, 2, "second")

    assert len(rows_on(tech, later(DAYS))) == 3


def test_a_parent_cycle_ends_instead_of_looping(tech: User, batch: int) -> None:
    split(uuid.uuid4(), tech, batch, 6, "first")
    [first] = Batch.objects.filter(parent_batch_id=batch)
    split(uuid.uuid4(), tech, first.pk, 2, "second")
    [second] = Batch.objects.filter(parent_batch_id=first.pk)
    with as_system():
        update("batches", first.pk, {"parent_batch_id": second.pk})

    assert rows_on(tech, later(DAYS)) is not None  # returns, not hangs


def test_a_released_quarantine_child_takes_its_parents_clock(
    tech: User, batch: int
) -> None:
    child = quarantined(tech, batch, qty=2)
    assert child not in listed(tech, later(DAYS))

    release(uuid.uuid4(), tech, child)

    [row] = [r for r in rows_on(tech, later(DAYS)) if r.batch.pk == child]
    assert (row.started_by, row.started_on) == ("start", bangkok_today())


def test_a_split_child_of_a_subcultured_batch_says_subcultured(
    tech: User, batch: int
) -> None:
    subculture_session(uuid.uuid4(), tech, batch, session(taken=8, stage_code="P2"))
    [made] = Batch.objects.filter(parent_batch_id=batch)[:1]
    split(uuid.uuid4(), tech, made.pk, 1, "a note")

    rows = [r for r in rows_on(tech, later(DAYS)) if r.batch.parent_batch_id == made.pk]
    assert [r.started_by for r in rows] == ["subculture"]


# ----------------------------------------------- AC8–AC11: who is listed
def test_a_closed_batch_is_not_listed(tech: User, batch: int) -> None:
    log(tech, batch, "out", qty_out=12)
    close(uuid.uuid4(), tech, batch)

    assert listed(tech, later(DAYS)) == []


def test_a_voided_batch_is_not_listed(tech: User, batch: int) -> None:
    event = Event.objects.filter(batch_id=batch).first()
    assert event is not None
    void(tech, event.pk, VOID_REASON)

    assert listed(tech, later(DAYS)) == []


def test_a_batch_of_a_retired_plant_is_not_listed(
    tech: User, batch: int, plant: int
) -> None:
    with as_system(Reason(reason_code("retire"))):
        update("plants", plant, {"status": "retired"})

    assert listed(tech, later(DAYS)) == []


def test_a_quarantined_batch_is_not_listed(tech: User, batch: int) -> None:
    child = quarantined(tech, batch, qty=2)

    assert child not in listed(tech, later(DAYS))


def test_an_empty_open_batch_is_not_listed(tech: User, batch: int) -> None:
    log(tech, batch, "out", qty_out=12)

    assert listed(tech, later(DAYS)) == []


def test_a_nursery_batch_is_not_listed(tech: User, plant: int) -> None:
    set_days("A1", DAYS)
    started(tech, plant, location_code="nursery", stage_code="A1", media_code=None)

    assert listed(tech, later(DAYS)) == []


# ------------------------------------------------------- order and counts
def test_overdue_come_first_most_late_first_then_due_today(
    tech: User, plant: int
) -> None:
    first, second = started(tech, plant), started(tech, plant)
    set_days("P4", 20)
    third = started(tech, plant, stage_code="P4")  # due 6 days after the others

    rows = rows_on(tech, later(DAYS + 2))

    assert [r.batch.pk for r in rows] == [first, second]  # P3 is not due yet
    assert [r.days_late for r in rows_on(tech, later(20))] == [6, 6, 0]
    assert rows_on(tech, later(20))[-1].batch.pk == third
    assert counts_of(rows_on(tech, later(20))) == (2, 1)


def test_units_are_counted_beside_their_own_unit_never_added(
    tech: User, plant: int
) -> None:
    started(tech, plant)  # vessels
    started(tech, plant, count_unit="plant", plants_per_vessel=None, qty=40)

    rows = rows_on(tech, later(DAYS))

    assert sorted(r.batch.count_unit for r in rows) == ["plant", "vessel"]
    assert counts_of(rows) == (0, 2)  # batches, never units


# -------------------------------------------------------- who may ask
def test_a_read_only_account_may_read_the_list(read_only: User, batch: int) -> None:
    assert listed(read_only, later(DAYS)) == [batch]


def test_an_account_with_no_role_is_refused(no_role: User, batch: int) -> None:
    with pytest.raises(NotAllowed):
        due_rows(no_role, later(DAYS))


# ------------------------------------------------------------- AC18: size
def query_count(by: User, today: date) -> int:
    with CaptureQueriesContext(connection) as queries:
        due_rows(by, today)
    return len(queries)


def test_the_work_is_the_same_for_3_and_for_30_batches(tech: User, plant: int) -> None:
    for _ in range(3):
        started(tech, plant)
    three = query_count(tech, later(DAYS))
    for _ in range(27):
        started(tech, plant)

    assert query_count(tech, later(DAYS)) == three


def test_a_split_child_adds_one_events_read_per_level_not_listed(
    tech: User, batch: int
) -> None:
    """A parent that is itself listed is already read; one at 0 is read once."""
    plain = query_count(tech, later(DAYS))
    split(uuid.uuid4(), tech, batch, 12, "all of it")  # the parent is left at 0

    assert listed(tech, later(DAYS)) != [batch]
    assert query_count(tech, later(DAYS)) == plain + 1


def test_stages_with_days_tells_none_set_from_nothing_due(tech: User) -> None:
    assert stages_with_days()
    set_days("P2", None)
    assert not stages_with_days()
