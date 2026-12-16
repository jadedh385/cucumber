"""U2.1 AC1, AC4–AC8, AC10–AC12, F2, F6, F7, F10–F13 (design §2, §4.2, §10):
what `read_line`, `plant_lines`, `top_id` and the two figures work out.

The line is built through the services (`line_stock.built_line`), so its
events are the real ones. Red until G3: `batches/line.py` is a stub.
"""

import uuid

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.http import Http404
from django.test.utils import CaptureQueriesContext

from cucumber.accounts.permissions import NotAllowed
from cucumber.batches.growth import lines
from cucumber.batches.line import (
    Contaminated,
    Line,
    plant_lines,
    quarantined,
    read_line,
    thrown_away,
    top_id,
)
from cucumber.batches.tests.conftest import VOID_REASON, written
from cucumber.batches.tests.growth_measured import (
    ALL_TIME,
    ago,
    event_on,
    jars,
    moved,
    started_on,
    subcultured,
)
from cucumber.batches.tests.line_stock import (
    Stock,
    built_line,
    contaminate,
    lost,
    quarantine_event_of,
    reason_of,
    released,
)
from cucumber.core.tests.rows import as_system, update
from cucumber.core.tests.stock import days_ago, log
from cucumber.events.models import Action, Event
from cucumber.events.moves import transfer
from cucumber.events.services import close, correct, void
from cucumber.events.subculture import quarantine
from cucumber.events.tests.test_move_services import a_move
from cucumber.plants.tests.conftest import plant_in
from cucumber.references.fixed import SALEABLE_STAGE
from cucumber.references.tests.support import ARCHIVE_REASON

pytestmark = pytest.mark.django_db


@pytest.fixture
def plant(user: int) -> int:
    return plant_in("portfolio", user, sku="PHL004")


@pytest.fixture
def stock(tech: User, plant: int) -> Stock:
    return built_line(tech, plant)


def actions_of(line: Line) -> list[str]:
    return [row.action for row in line.contaminated]


# ------------------------------------------------------------ AC1, F4, F5


def test_ac1_the_line_is_the_top_and_all_it_made_and_no_other_line(
    supervisor: User, stock: Stock
) -> None:
    line = read_line(supervisor, stock.top)

    assert (line.top_id, set(line.batch_ids)) == (stock.top, stock.batches)
    assert line.batch_ids[0] == stock.top
    assert stock.other_top not in line.batch_ids
    assert not line.is_imported


def test_ac1_a_parent_comes_before_its_child(supervisor: User, stock: Stock) -> None:
    order = read_line(supervisor, stock.top).batch_ids

    assert order.index(stock.first_child) < order.index(stock.split_child)
    assert order.index(stock.second_child) < order.index(stock.quarantined)


@pytest.mark.parametrize(
    "member",
    [
        "top",
        "first_child",
        "second_child",
        "split_child",
        "quarantined",
        "transfer_child",
    ],
)
def test_f4_any_batch_of_the_line_finds_its_top(
    supervisor: User, stock: Stock, member: str
) -> None:
    batch = getattr(stock, member)

    assert top_id(stock.plant, batch) == stock.top
    assert read_line(supervisor, batch).top_id == stock.top


def test_f4_the_other_line_has_its_own_top(supervisor: User, stock: Stock) -> None:
    assert top_id(stock.plant, stock.other_top) == stock.other_top
    assert read_line(supervisor, stock.other_top).batch_ids == (stock.other_top,)


def test_f4_top_id_is_one_query(stock: Stock) -> None:
    with CaptureQueriesContext(connection) as queries:
        top_id(stock.plant, stock.transfer_child)

    assert len(queries) == 1


def test_no_such_batch_is_a_404(supervisor: User) -> None:
    with pytest.raises(Http404):
        read_line(supervisor, 999_999)


# ------------------------------------------------------------ AC2: no writes


def test_ac2_reading_a_line_writes_nothing(supervisor: User, stock: Stock) -> None:
    before = written()

    read_line(supervisor, stock.top)
    plant_lines(supervisor, stock.plant)

    assert written() == before


# ------------------------------------------------------------ AC5, F2: stages


def test_ac5_each_stage_with_its_first_date_batch_and_days(
    supervisor: User, stock: Stock
) -> None:
    found = [
        (s.stage, s.on, s.batch_id, s.days_from_previous)
        for s in read_line(supervisor, stock.top).stages
    ]

    assert found == [
        ("P0", ago(60), stock.top, None),
        ("P1", ago(40), stock.top, 20),
        ("P2", ago(20), stock.first_child, 20),
        ("A1", ago(5), stock.first_child, 15),
    ]


def test_a_line_page_reads_when_saleable_has_no_place_in_the_order(
    supervisor: User, stock: Stock
) -> None:
    with as_system(ARCHIVE_REASON):
        update("stages", SALEABLE_STAGE, {"active": False, "sort_order": None}, "code")

    assert read_line(supervisor, stock.top).days_to_saleable is None


def test_ac5_the_line_is_not_saleable_yet(supervisor: User, stock: Stock) -> None:
    assert read_line(supervisor, stock.top).days_to_saleable is None


def test_ac5_intake_to_saleable_equals_the_growth_page_s_days(
    supervisor: User, stock: Stock
) -> None:
    moved(supervisor, stock.first_child, "P4", days=2)
    [counted] = [c for c in lines(supervisor, ALL_TIME) if c.batch_id == stock.top]

    line = read_line(supervisor, stock.top)

    assert line.days_to_saleable == counted.days == 58
    assert line.stages[-1].stage == "P4"
    assert (line.stages[-1].on, line.stages[-1].batch_id) == (
        counted.saleable_on,
        counted.saleable_batch_id,
    )


def test_ac5_a_corrected_stage_change_date_moves_the_stage_date(
    supervisor: User, tech: User, plant: int
) -> None:
    top = started_on(tech, plant, 20, stage_code="P0")
    stage = moved(tech, top, "P1", days=6)
    correct(supervisor, stage, "correction_wrong_date", occurred_at=days_ago(3, 9))

    stages = {s.stage: s for s in read_line(supervisor, top).stages}

    assert (stages["P1"].on, stages["P1"].days_from_previous) == (ago(3), 17)


def test_ac4_a_voided_stage_change_is_not_a_stage_date(
    supervisor: User, stock: Stock
) -> None:
    [stage] = Event.objects.filter(
        batch_id=stock.first_child, action=Action.STAGE_CHANGE, stage_to_id="A1"
    )
    void(supervisor, stage.pk, VOID_REASON)

    stages = {s.stage: s for s in read_line(supervisor, stock.top).stages}

    # Only the A1 of the Split and Transfer children, dated today, is left.
    assert stages["A1"].on == ago(0)
    assert stages["A1"].batch_id != stock.first_child


def test_f2_a_stage_reached_before_a_lower_one_shows_no_days(
    supervisor: User, tech: User, plant: int
) -> None:
    """A1 on day 20 from a Transfer child, P2 only on day 10 from another branch:
    A1 would be -10 days after P2, so it shows none."""
    top = started_on(tech, plant, 30, stage_code="P0", qty=100)
    transfer(uuid.uuid4(), tech, top, a_move(qty=1, stage_code="A1", media_code=None))
    [carried] = Event.objects.filter(action=Action.TRANSFER, batch__parent_batch=top)
    event_on(carried.pk, ago(20))
    subcultured(tech, top, days=10, stage_code="P2")

    stages = {s.stage: s for s in read_line(supervisor, top).stages}

    assert stages["P0"].days_from_previous is None
    assert stages["A1"].days_from_previous is None
    assert stages["P2"].days_from_previous == 20
    assert all(
        s.days_from_previous is None or s.days_from_previous >= 0
        for s in stages.values()
    )


def test_f6_units_moved_to_another_line_s_batch_add_no_stage_here(
    supervisor: User, tech: User, stock: Stock
) -> None:
    before = read_line(supervisor, stock.top)
    [other] = transfer(
        uuid.uuid4(), tech, stock.other_top, a_move(qty=1, stage_code="A1")
    ).batch_ids  # a Nursery batch of the other line
    transfer(
        uuid.uuid4(), tech, stock.second_child,
        a_move(qty=1, destination_id=other, stage_code="A1", media_code=None),
    )  # fmt: skip

    after = read_line(supervisor, stock.top)

    assert after.stages == before.stages
    assert other not in after.batch_ids
    assert read_line(supervisor, other).top_id == stock.other_top


# ------------------------------------------------------------ F7: imported


def test_f7_an_imported_line_is_shown_and_says_so(
    supervisor: User, tech: User, plant: int
) -> None:
    top = started_on(tech, plant, 30, note="V2 PHL004/A/P1 Kim")

    line = read_line(supervisor, top)

    assert line.is_imported
    assert line.stages[0].batch_id == top


# --------------------------------------------- F10, AC6: the contamination log


def test_ac6_a_contamination_with_its_reason_and_note(
    supervisor: User, tech: User, stock: Stock
) -> None:
    event = contaminate(tech, stock.second_child, 2, days=3, note="white fuzz")

    [row] = read_line(supervisor, stock.top).contaminated[
        :1
    ]  # older than the Quarantine

    assert (row.event_id, row.batch_id, row.action) == (
        event, stock.second_child, "contamination",
    )  # fmt: skip
    assert (row.qty, row.unit, row.note) == (2, "vessel", "white fuzz")
    assert row.reason == reason_of(event)
    assert row.on.date() == ago(3)
    assert row.child_id is None


def test_ac6_a_quarantine_sits_on_the_parent_and_names_its_child(
    supervisor: User, stock: Stock
) -> None:
    [row] = read_line(supervisor, stock.top).contaminated

    assert (row.action, row.batch_id, row.child_id) == (
        "quarantine", stock.second_child, stock.quarantined,
    )  # fmt: skip
    assert (row.event_id, row.qty) == (quarantine_event_of(stock.second_child).pk, 2)


def test_ac6_a_release_has_no_units(supervisor: User, tech: User, stock: Stock) -> None:
    released(tech, stock.quarantined)

    last = read_line(supervisor, stock.top).contaminated[-1]

    assert (last.action, last.batch_id, last.qty) == ("release", stock.quarantined, 0)


def test_ac6_a_loss_of_the_quarantined_child_is_in_the_log(
    supervisor: User, tech: User, stock: Stock
) -> None:
    lost(tech, stock.quarantined, 1, note="rot")

    rows = read_line(supervisor, stock.top).contaminated

    assert [(r.action, r.batch_id, r.qty, r.note) for r in rows] == [
        ("quarantine", stock.second_child, 2, ""),
        ("loss", stock.quarantined, 1, "rot"),
    ]


def test_ac6_a_loss_on_a_normal_batch_is_not_in_the_log(
    supervisor: User, tech: User, stock: Stock
) -> None:
    lost(tech, stock.second_child, 1)

    assert actions_of(read_line(supervisor, stock.top)) == ["quarantine"]


def test_f10_a_loss_after_release_is_an_ordinary_loss(
    supervisor: User, tech: User, stock: Stock
) -> None:
    released(tech, stock.quarantined)
    lost(tech, stock.quarantined, 1)

    assert actions_of(read_line(supervisor, stock.top)) == ["quarantine", "release"]


def test_f10_the_log_is_oldest_first(
    supervisor: User, tech: User, stock: Stock
) -> None:
    later = contaminate(tech, stock.first_child, 1, days=1)
    earlier = contaminate(tech, stock.first_child, 1, days=4)

    ids = [r.event_id for r in read_line(supervisor, stock.top).contaminated]

    assert ids.index(earlier) < ids.index(later)
    assert [r.on for r in read_line(supervisor, stock.top).contaminated] == sorted(
        r.on for r in read_line(supervisor, stock.top).contaminated
    )


def test_f10_a_corrected_quantity_and_date_count_but_not_the_reason(
    supervisor: User, tech: User, stock: Stock
) -> None:
    event = contaminate(tech, stock.top, 5, days=1, note="first note")
    correct(supervisor, event, "correction_wrong_quantity", qty_out=3)

    [row] = [
        r for r in read_line(supervisor, stock.top).contaminated if r.event_id == event
    ]

    assert (row.qty, row.note) == (3, "first note")


def test_ac4_a_voided_contamination_is_not_in_the_log_or_the_figures(
    supervisor: User, tech: User, stock: Stock
) -> None:
    event = contaminate(tech, stock.top, 4)
    void(supervisor, event, VOID_REASON)

    rows = read_line(supervisor, stock.top).contaminated

    assert event not in [r.event_id for r in rows]
    assert thrown_away(rows) == {}


# ------------------------------------------------------ F11, AC7: the figures


def row(action: str, qty: int, unit: str = "vessel", number: int = 1) -> Contaminated:
    return Contaminated(number, 1, action, None, ago(0), qty, unit, "", "")  # type: ignore[arg-type]


def test_ac7_units_are_kept_apart_never_one_sum() -> None:
    found = [row("contamination", 40, "plant"), row("contamination", 3, "vessel", 2)]

    assert thrown_away(found) == {"plant": 40, "vessel": 3}


def test_f11_thrown_away_is_contamination_and_loss_not_quarantine_or_release() -> None:
    found = [
        row("contamination", 5, number=1),
        row("loss", 2, number=2),
        row("quarantine", 8, number=3),
        row("release", 0, number=4),
    ]

    assert thrown_away(found) == {"vessel": 7}
    assert quarantined(found) == {"vessel": 8}


def test_f11_8_quarantined_then_8_lost_is_8_and_8_not_16(
    supervisor: User, tech: User, plant: int
) -> None:
    top = jars(tech, plant, days=5)
    [apart] = quarantine(uuid.uuid4(), tech, top, 8).batch_ids
    lost(tech, apart, 8)

    rows = read_line(supervisor, top).contaminated

    assert quarantined(rows) == {"vessel": 8}
    assert thrown_away(rows) == {"vessel": 8}


def test_ac7_nothing_to_count_gives_empty_figures() -> None:
    assert (thrown_away([]), quarantined([])) == ({}, {})


# --------------------------------------------------------- F13: voided top


def test_f13_a_voided_top_is_read_without_a_start_date(
    supervisor: User, tech: User, plant: int
) -> None:
    top = jars(tech, plant, days=2)
    intake = Event.objects.get(batch_id=top, action=Action.INTAKE).pk
    void(supervisor, intake, VOID_REASON)

    line = read_line(supervisor, top)

    assert (line.is_voided, line.started_on) == (True, None)
    assert top in line.batch_ids


# ------------------------------------------------------- F12: the plant's lines


def test_f12_one_row_per_line_newest_first(supervisor: User, stock: Stock) -> None:
    rows = plant_lines(supervisor, stock.plant)

    assert [r.top_id for r in rows] == [stock.other_top, stock.top]
    assert [r.started_on for r in rows] == [ago(10), ago(60)]


def test_f12_furthest_stage_and_open_batches(supervisor: User, stock: Stock) -> None:
    by_top = {r.top_id: r for r in plant_lines(supervisor, stock.plant)}

    assert by_top[stock.top].furthest_stage == "A1"
    assert by_top[stock.top].open_batches == 6
    other = by_top[stock.other_top]
    assert (other.furthest_stage, other.open_batches) == ("P2", 1)


def test_f12_a_closed_batch_is_not_open(
    supervisor: User, tech: User, stock: Stock
) -> None:
    log(tech, stock.other_top, "out", qty_out=100, reason_code="out_given_away")
    close(uuid.uuid4(), supervisor, stock.other_top)

    by_top = {r.top_id: r for r in plant_lines(supervisor, stock.plant)}

    assert by_top[stock.other_top].open_batches == 0


def test_f12_thrown_away_by_unit_uses_the_same_rule(
    supervisor: User, tech: User, stock: Stock
) -> None:
    contaminate(tech, stock.first_child, 3)

    [mine] = [r for r in plant_lines(supervisor, stock.plant) if r.top_id == stock.top]

    assert mine.thrown_away == thrown_away(
        read_line(supervisor, stock.top).contaminated
    )
    assert mine.thrown_away == {"vessel": 3}


def test_f13_a_voided_top_is_not_in_the_plant_s_lines(
    supervisor: User, tech: User, stock: Stock
) -> None:
    intake = Event.objects.get(batch_id=stock.other_top, action=Action.INTAKE).pk
    void(supervisor, intake, VOID_REASON)

    assert [r.top_id for r in plant_lines(supervisor, stock.plant)] == [stock.top]


def test_f12_a_plant_with_no_batch_has_no_lines(supervisor: User, plant: int) -> None:
    assert plant_lines(supervisor, plant) == ()


# ------------------------------------------------- AC10: who may read


@pytest.mark.parametrize("who", ["tech", "supervisor", "admin", "read_only"])
def test_ac10_every_role_may_read(
    request: pytest.FixtureRequest, who: str, stock: Stock
) -> None:
    person = request.getfixturevalue(who)

    assert read_line(person, stock.top).top_id == stock.top
    assert len(plant_lines(person, stock.plant)) == 2


@pytest.mark.parametrize("who", ["no_role", "deactivated_tech"])
def test_ac10_no_role_is_refused_before_anything_is_read(
    request: pytest.FixtureRequest, who: str, stock: Stock
) -> None:
    person = request.getfixturevalue(who)
    before = written()

    with pytest.raises(NotAllowed):
        read_line(person, stock.top)
    with pytest.raises(NotAllowed):
        plant_lines(person, stock.plant)

    assert written() == before


def test_ac10_a_missing_batch_is_refused_before_it_is_a_404(no_role: User) -> None:
    with pytest.raises(NotAllowed):
        read_line(no_role, 999_999)
