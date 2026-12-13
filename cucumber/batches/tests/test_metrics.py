"""U5.1a AC1–AC5, AC7–AC9, design F2–F7, F10, §4.2: which batches each table
counts, and who may see them.

Batches are made through the services, so their events are the real ones.
"""

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.http import Http404
from django.test.utils import CaptureQueriesContext

from cucumber.accounts.permissions import NotAllowed
from cucumber.batches.metrics import (
    By,
    Cell,
    Period,
    behind,
    may_see_staff,
    metric_batches,
)

# U5.8a: vessels count as plants in reports; with no number, one plant each.
from cucumber.batches.tests.conftest import VOID_REASON
from cucumber.batches.tests.conftest import started_unnumbered as started
from cucumber.batches.tests.measured import (
    ALL_TIME,
    contaminate,
    five_batches,
    five_used_55_made,
    ids,
    moved_to,
    on_day,
    table,
)
from cucumber.core.dates import bangkok_today, iso_week
from cucumber.core.tests.rows import as_int, fetch_one
from cucumber.core.tests.stock import days_ago, log, not_allowed
from cucumber.events.moves import transfer
from cucumber.events.services import correct, split, void
from cucumber.events.subculture import quarantine, subculture_session
from cucumber.events.tests.test_move_services import a_move
from cucumber.events.tests.test_subculture_services import a_session, children_of
from cucumber.plants.tests.conftest import plant_in

pytestmark = pytest.mark.django_db

RATE_TABLES = [By.PLANT, By.MEDIUM, By.WEEK]


@pytest.fixture
def plant(user: int) -> int:
    return plant_in("portfolio", user, sku="PHL004")


def key_for(by: By, plant: int, staff: User) -> str:
    return {
        By.PLANT: str(plant),
        By.MEDIUM: "M001",
        By.WEEK: iso_week(bangkok_today()),
        By.STAFF: str(staff.pk),
        By.OUTPUT: iso_week(bangkok_today()),
    }[by]


def entry_of(batch: int) -> int:
    return as_int(
        fetch_one("SELECT min(id) FROM events WHERE batch_id = %s", [batch])[0]
    )


def totals(line: Cell) -> tuple[int, int, int]:
    return line.batches, line.put_on, line.contaminated


# -------------------------------------------------------------- AC1, AC2


@pytest.mark.parametrize("by", [*RATE_TABLES, By.STAFF])
def test_ac1_thrown_and_quarantined_out_of_units_put_on(
    tech: User, supervisor: User, plant: int, by: By
) -> None:
    batches = five_batches(tech, plant)
    for batch in batches[:3]:
        contaminate(tech, batch, 1)
    quarantine(uuid.uuid4(), tech, batches[3], 2)
    log(tech, batches[4], "loss", qty_out=1, reason_code="loss_rot")

    [line] = table(supervisor, by)

    assert line.key == key_for(by, plant, tech)
    assert (*totals(line), str(line.percent), line.made) == (5, 100, 5, "5.0", 0)


def test_f2_a_batch_never_put_on_a_medium_is_in_no_table(
    tech: User, supervisor: User, plant: int
) -> None:
    nursery = started(
        tech, plant, location_code="nursery", stage_code="A1", media_code=None
    )
    contaminate(tech, nursery, 1)

    assert [table(supervisor, by) for by in By] == [()] * len(By)


def test_ac2_a_split_child_counts_on_its_root_s_week_medium_and_staff(
    tech: User, supervisor: User, plant: int
) -> None:
    batch = started(tech, plant)
    on_day(batch, date(2026, 11, 18))
    [child] = split(uuid.uuid4(), supervisor, batch, 4, "for Kim").batch_ids
    contaminate(supervisor, child, 2)

    [found] = metric_batches(supervisor, By.STAFF, ALL_TIME)

    assert (found.counted.batch_id, found.staff_id) == (batch, tech.pk)
    assert (found.media_code, found.counted.entered_on) == ("M001", date(2026, 11, 18))
    assert (found.counted.put_on, found.counted.contaminated) == (12, 2)


def test_ac2_a_quarantine_batch_adds_no_units(
    tech: User, supervisor: User, plant: int
) -> None:
    batch = started(tech, plant)
    [held] = quarantine(uuid.uuid4(), tech, batch, 3).batch_ids
    contaminate(tech, held, 2)

    [line] = table(supervisor, By.PLANT)

    assert totals(line) == (1, 12, 3)


def test_ac2_the_week_is_the_bangkok_date_s(
    tech: User, supervisor: User, plant: int
) -> None:
    """Sunday 22 Nov 23:30 UTC is Monday 23 Nov in Bangkok."""
    batch = started(tech, plant)
    moved_to(batch, datetime(2026, 11, 22, 23, 30, tzinfo=UTC))

    assert [line.key for line in table(supervisor, By.WEEK)] == ["2026-W48"]


def test_plant_labels_and_ids_come_with_each_batch(
    tech: User, supervisor: User, plant: int
) -> None:
    started(tech, plant)

    [found] = metric_batches(supervisor, By.PLANT, ALL_TIME)

    assert (found.plant_pk, found.imported, found.made) == (plant, False, 0)
    assert "PHL004" in found.plant_label


# ------------------------------------------------------------------- AC4


def test_ac4_five_used_55_made(tech: User, supervisor: User, plant: int) -> None:
    parent = started(tech, plant)
    children = five_used_55_made(tech, parent)

    [line] = table(supervisor, By.OUTPUT)

    assert (line.key, line.count_unit, line.made) == (
        iso_week(bangkok_today()),
        "plant",
        55,
    )
    assert ids(supervisor, By.OUTPUT) == set(children)  # not the parent's Intake


def test_ac4_two_weeks_stay_apart(tech: User, supervisor: User, plant: int) -> None:
    children = five_used_55_made(tech, started(tech, plant))
    on_day(children[0], date(2026, 11, 18))
    on_day(children[1], date(2026, 11, 25))
    for child in children[2:]:
        on_day(child, date(2026, 11, 25))

    found = table(supervisor, By.OUTPUT)

    assert [(line.key, line.made) for line in found] == [
        ("2026-W48", 44),
        ("2026-W47", 11),
    ]


def test_ac4_a_germination_is_output(tech: User, supervisor: User, plant: int) -> None:
    lot = started(
        tech, plant, stage_code="S0", count_unit="mg", plants_per_vessel=None, qty=400
    )
    session = a_session(taken=100, count_unit="vessel", stage_code="P0")
    subculture_session(uuid.uuid4(), tech, lot, session)

    [line] = table(supervisor, By.OUTPUT)

    assert (line.count_unit, line.made) == ("plant", 15)  # P0 vessels (U5.8a)


def test_f5_units_moved_in_and_counts_are_not_output(
    tech: User, supervisor: User, plant: int
) -> None:
    child = five_used_55_made(tech, started(tech, plant))[0]
    nursery = started(
        tech,
        plant,
        location_code="nursery",
        stage_code="A1",
        media_code=None,
        count_unit="plant",
        container_type_code="jar",
        plants_per_vessel=None,
    )
    transfer(uuid.uuid4(), tech, nursery, a_move(qty=3, destination_id=child))
    log(tech, child, "count", counted_qty=30)

    [line] = table(supervisor, By.OUTPUT)

    assert line.made == 55


# ------------------------------------------------------------------- AC5


def test_u5_8a_jars_and_plants_are_one_line(
    tech: User, supervisor: User, plant: int
) -> None:
    started(tech, plant)
    started(
        tech,
        plant,
        count_unit="plant",
        container_type_code="jar",
        plants_per_vessel=None,
        qty=7,
    )

    found = table(supervisor, By.PLANT)

    assert [(line.count_unit, line.put_on) for line in found] == [("plant", 19)]


# ------------------------------------------------------------------- AC7


@pytest.mark.parametrize("by", list(By))
def test_ac7_the_batches_behind_a_line_add_up_to_it(
    tech: User, supervisor: User, plant: int, by: By
) -> None:
    batches = five_batches(tech, plant)
    contaminate(tech, batches[0], 3)
    five_used_55_made(tech, batches[1])

    for line in table(supervisor, by):
        found = behind(supervisor, by, ALL_TIME, line.key, line.count_unit)

        assert len(found) == line.batches
        assert sum(each.counted.put_on for each in found) == line.put_on
        assert sum(each.counted.contaminated for each in found) == line.contaminated
        assert sum(each.made for each in found) == line.made


@pytest.mark.parametrize(
    ("by", "key", "unit"),
    [
        (By.PLANT, "999999", "vessel"),
        (By.PLANT, "abc", "vessel"),
        (By.MEDIUM, "M999", "vessel"),
        (By.WEEK, "1999-W01", "vessel"),
        (By.STAFF, "999999", "vessel"),
        (By.OUTPUT, "1999-W01", "vessel"),
        (By.MEDIUM, "M001", "vessel"),  # P2 vessels are in plants (U5.8a)
        (By.MEDIUM, "M001", ""),
    ],
)
def test_a_line_that_is_not_there_is_not_found(
    tech: User, supervisor: User, plant: int, by: By, key: str, unit: str
) -> None:
    started(tech, plant)

    with pytest.raises(Http404):
        behind(supervisor, by, ALL_TIME, key, unit)


# ------------------------------------------------------------------- AC8


def test_ac8_a_void_takes_the_batch_out(
    tech: User, supervisor: User, plant: int
) -> None:
    batch = started(tech, plant)

    void(supervisor, entry_of(batch), VOID_REASON)

    assert table(supervisor, By.PLANT) == ()


def test_ac8_a_voided_contamination_no_longer_counts(
    tech: User, supervisor: User, plant: int
) -> None:
    batch = started(tech, plant)
    event = log(tech, batch, "contamination", qty_out=2)

    void(supervisor, event, VOID_REASON)

    [line] = table(supervisor, By.PLANT)
    assert line.contaminated == 0


def test_ac8_a_corrected_quantity(tech: User, supervisor: User, plant: int) -> None:
    batch = started(tech, plant)

    correct(supervisor, entry_of(batch), "correction_wrong_quantity", qty_in=30)

    [line] = table(supervisor, By.PLANT)
    assert line.put_on == 30


def test_ac8_a_corrected_medium(tech: User, supervisor: User, plant: int) -> None:
    batch = started(tech, plant)

    correct(
        supervisor, entry_of(batch), "correction_wrong_media_code", media_code="M003"
    )

    assert [line.key for line in table(supervisor, By.MEDIUM)] == ["M003"]


def test_ac8_a_corrected_date_moves_the_week_and_the_range(
    tech: User, supervisor: User, plant: int
) -> None:
    batch = started(tech, plant)
    when = days_ago(5, 10)

    correct(supervisor, entry_of(batch), "correction_wrong_date", occurred_at=when)

    day = when.date()
    assert [line.key for line in table(supervisor, By.WEEK)] == [iso_week(day)]
    assert ids(supervisor, By.WEEK, Period(day, day)) == {batch}
    assert ids(supervisor, By.WEEK, Period(bangkok_today(), None)) == set()


# ------------------------------------------------------------------- AC9

FIRST, LAST = date(2026, 11, 10), date(2026, 11, 20)


@pytest.mark.parametrize(
    ("day", "inside"),
    [
        (FIRST - timedelta(days=1), False),
        (FIRST, True),
        (LAST, True),
        (LAST + timedelta(days=1), False),
    ],
)
def test_ac9_both_dates_are_inclusive(
    tech: User, supervisor: User, plant: int, day: date, inside: bool
) -> None:
    batch = started(tech, plant)
    on_day(batch, day)

    assert (batch in ids(supervisor, By.PLANT, Period(FIRST, LAST))) is inside


@pytest.mark.parametrize(("hour", "inside"), [(16, False), (17, True)])
def test_ac9_the_range_starts_at_bangkok_midnight(
    tech: User, supervisor: User, plant: int, hour: int, inside: bool
) -> None:
    batch = started(tech, plant)
    moved_to(batch, datetime(2026, 11, 9, hour, tzinfo=UTC))

    assert (batch in ids(supervisor, By.PLANT, Period(FIRST, LAST))) is inside


def test_ac9_an_open_side_has_no_limit(
    tech: User, supervisor: User, plant: int
) -> None:
    old, new = started(tech, plant), started(tech, plant)
    on_day(old, FIRST)
    on_day(new, LAST)

    assert ids(supervisor, By.PLANT, Period(None, FIRST)) == {old}
    assert ids(supervisor, By.PLANT, Period(LAST, None)) == {new}
    assert ids(supervisor, By.PLANT, ALL_TIME) == {old, new}


def test_f6_contamination_found_after_the_range_counts(
    tech: User, supervisor: User, plant: int
) -> None:
    batch = started(tech, plant)
    on_day(batch, FIRST)
    contaminate(tech, batch, 2)  # today

    [line] = table(supervisor, By.PLANT, Period(FIRST, LAST))

    assert line.contaminated == 2


# ------------------------------------------------------- AC3, F4, F7: staff


@pytest.mark.parametrize("fixture", ["admin", "supervisor"])
def test_ac3_reviewers_see_every_row(
    tech: User,
    other_tech: User,
    plant: int,
    request: pytest.FixtureRequest,
    fixture: str,
) -> None:
    started(tech, plant)
    started(other_tech, plant)

    found = table(request.getfixturevalue(fixture), By.STAFF)

    assert {line.key for line in found} == {str(tech.pk), str(other_tech.pk)}


def test_ac3_a_tech_sees_only_their_own_row(
    tech: User, other_tech: User, plant: int
) -> None:
    mine = started(tech, plant)
    started(other_tech, plant)

    assert [line.key for line in table(tech, By.STAFF)] == [str(tech.pk)]
    found = behind(tech, By.STAFF, ALL_TIME, str(tech.pk), "plant")
    assert [each.counted.batch_id for each in found] == [mine]


@pytest.mark.parametrize("key", ["other", "999999", "abc"])
def test_f7_a_tech_asking_for_any_other_key_is_refused_not_told_it_is_missing(
    tech: User, other_tech: User, plant: int, key: str
) -> None:
    started(other_tech, plant)
    asked = str(other_tech.pk) if key == "other" else key

    with not_allowed():
        behind(tech, By.STAFF, ALL_TIME, asked, "vessel")


@pytest.mark.parametrize("fixture", ["read_only", "no_role"])
def test_ac3_others_are_refused_the_staff_table(
    request: pytest.FixtureRequest, fixture: str
) -> None:
    with not_allowed():
        metric_batches(request.getfixturevalue(fixture), By.STAFF, ALL_TIME)


def test_a_deactivated_account_is_refused(deactivated_tech: User) -> None:
    with pytest.raises(NotAllowed):
        metric_batches(deactivated_tech, By.PLANT, ALL_TIME)


@pytest.mark.parametrize(
    ("fixture", "expected"),
    [
        ("admin", True),
        ("supervisor", True),
        ("tech", True),
        ("read_only", False),
        ("no_role", False),
    ],
)
def test_ac3_may_see_staff(
    request: pytest.FixtureRequest, fixture: str, expected: bool
) -> None:
    assert may_see_staff(request.getfixturevalue(fixture)) is expected


def test_f4_an_imported_v2_batch_is_left_out_of_staff_only(
    tech: User, supervisor: User, plant: int
) -> None:
    imported = started(tech, plant, note="V2 PHL004/A/P1 Kim")
    ordinary = started(tech, plant, note="moved from V2 shelf")

    assert ids(supervisor, By.STAFF) == {ordinary}
    assert ids(supervisor, By.PLANT) == {imported, ordinary}
    found = metric_batches(supervisor, By.PLANT, ALL_TIME)
    assert {each.counted.batch_id for each in found if each.imported} == {imported}


def test_f4_only_an_intake_note_marks_a_v2_import(
    tech: User, supervisor: User, plant: int
) -> None:
    nursery = started(
        tech, plant, location_code="nursery", stage_code="A1", media_code=None
    )
    move = a_move(qty=4, stage_code="P2", media_code="M001", note="V2 shelf")
    [moved] = transfer(uuid.uuid4(), tech, nursery, move).batch_ids

    assert ids(supervisor, By.STAFF) == {moved}


# ------------------------------------------------------------------- F10


def queries(by_user: User, by: By) -> int:
    with CaptureQueriesContext(connection) as captured:
        metric_batches(by_user, by, ALL_TIME)
    return len(captured.captured_queries)


@pytest.mark.parametrize("by", list(By))
def test_f10_more_batches_take_no_more_queries(
    tech: User, supervisor: User, plant: int, by: By
) -> None:
    first = started(tech, plant)
    split(uuid.uuid4(), tech, first, 2, "one level")
    five_used_55_made(tech, first)
    once = queries(supervisor, by)
    for _ in range(5):
        more = started(tech, plant)
        split(uuid.uuid4(), tech, more, 2, "one level")
        five_used_55_made(tech, more)

    assert queries(supervisor, by) == once
    assert len(children_of(first)) == 5
