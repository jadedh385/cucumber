"""U3.4b AC14, AC16, D-22, design F3–F9, §4.3: which batches a medium's
figures count, and how many units each puts on and loses to contamination.

Batches are made through the services, so their events are the real ones.
Versions with dates the 7-day window refuses today are written as set-up
(`dated_version`).

Red until G3: `batches_counted` is a stub.
"""

import uuid
from datetime import UTC, datetime, time, timedelta

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.test.utils import CaptureQueriesContext

from cucumber.batches.media_results import (
    SPLIT_DEPTH_MAX,
    BatchCounted,
    batches_counted,
)

# U5.8a: vessels count as plants in reports; with no number, one plant each.
from cucumber.batches.tests.conftest import VOID_REASON
from cucumber.batches.tests.conftest import started_unnumbered as started
from cucumber.core.tests.rows import as_int, fetch_one
from cucumber.core.tests.stock import days_ago, log
from cucumber.events.moves import transfer
from cucumber.events.services import close, correct, split, void
from cucumber.events.subculture import quarantine, release, subculture_session
from cucumber.events.tests.test_move_services import a_move
from cucumber.events.tests.test_subculture_services import a_session, children_of
from cucumber.media.tests.support import (
    add_stock_items,
    dated_version,
    days_back,
    first_version,
)
from cucumber.plants.tests.conftest import plant_in

pytestmark = pytest.mark.django_db

CODE = "M003"
WRONG_MEDIUM = "correction_wrong_media_code"
FUNGAL = "contamination_fungal"
ROT = "loss_rot"


@pytest.fixture(autouse=True)
def stock_items(db: None) -> None:
    add_stock_items()


@pytest.fixture
def plant(user: int) -> int:
    return plant_in("portfolio", user, sku="PHL004")


def on_code(by: User, plant: int, **overrides: object) -> int:
    """A Lab batch put on `CODE`: 12 vessels at P2 (today unless dated)."""
    return started(by, plant, **({"media_code": CODE} | overrides))


def entry_of(batch: int) -> int:
    """The batch's first event: its medium entry."""
    return as_int(
        fetch_one("SELECT min(id) FROM events WHERE batch_id = %s", [batch])[0]
    )


def counted_by_batch(stage: str | None = None) -> dict[int, BatchCounted]:
    return {each.batch_id: each for each in batches_counted(CODE, stage)}


def the(batch: int) -> BatchCounted:
    return counted_by_batch()[batch]


def contaminate(by: User, batch: int, qty: int) -> None:
    log(by, batch, "contamination", qty_out=qty, reason_code=FUNGAL)


# ----------------------------------------- F3, AC16: which version, by date


def test_ac16_a_back_dated_entry_lands_on_the_version_in_use_that_day(
    tech: User, plant: int
) -> None:
    dated_version(tech.pk, 1, days_back(10))
    dated_version(tech.pk, 2, days_back(3))
    older = on_code(tech, plant, occurred_at=days_ago(5, 10))
    newer = on_code(tech, plant)

    assert the(older).version_no == 1
    assert the(newer).version_no == 2


def test_q5_contamination_found_later_counts_with_the_batch_s_version(
    tech: User, plant: int
) -> None:
    dated_version(tech.pk, 1, days_back(10))
    batch = on_code(tech, plant, occurred_at=days_ago(5, 10))
    dated_version(tech.pk, 2, days_back(1))
    contaminate(tech, batch, 2)  # today, with version 2 in use

    found = the(batch)

    assert (found.version_no, found.contaminated) == (1, 2)
    assert [each.version_no for each in counted_by_batch().values()] == [1]


def test_the_entry_s_bangkok_date_decides(tech: User, plant: int) -> None:
    """23:30 UTC is the next morning in Bangkok."""
    day = days_back(4)
    dated_version(tech.pk, 1, days_back(10))
    dated_version(tech.pk, 2, day + timedelta(days=1))
    batch = on_code(
        tech, plant, occurred_at=datetime.combine(day, time(23, 30), tzinfo=UTC)
    )

    found = the(batch)

    assert (found.entered_on, found.version_no) == (day + timedelta(days=1), 2)


def test_f7_an_entry_before_version_1_has_no_version(tech: User, plant: int) -> None:
    batch = on_code(tech, plant, occurred_at=days_ago(3, 10))
    first_version(tech)  # in use from today

    assert the(batch).version_no is None


def test_a_medium_with_no_recipe_still_counts_its_batches(
    tech: User, plant: int
) -> None:
    batch = on_code(tech, plant)

    assert the(batch).version_no is None


# ------------------------------------------------- F9: effective events only


def test_f9_a_correction_onto_the_code_counts_the_batch(
    tech: User, supervisor: User, plant: int
) -> None:
    batch = started(tech, plant, media_code="M001")

    correct(supervisor, entry_of(batch), WRONG_MEDIUM, media_code=CODE)

    assert batch in counted_by_batch()


def test_f9_a_correction_off_the_code_drops_the_batch(
    tech: User, supervisor: User, plant: int
) -> None:
    batch = on_code(tech, plant)

    correct(supervisor, entry_of(batch), WRONG_MEDIUM, media_code="M001")

    assert batch not in counted_by_batch()


def test_a_voided_batch_is_left_out(tech: User, supervisor: User, plant: int) -> None:
    batch = on_code(tech, plant)

    void(supervisor, entry_of(batch), VOID_REASON)

    assert batch not in counted_by_batch()


def test_a_subculture_parent_is_not_counted_on_its_children_s_medium(
    tech: User, plant: int
) -> None:
    """Its take-out names the children's medium; its own is another."""
    parent = started(tech, plant, media_code="M001")
    subculture_session(uuid.uuid4(), tech, parent, a_session(media_code=CODE))
    children = [child.pk for child in children_of(parent)]

    assert set(counted_by_batch()) == set(children)


# --------------------------------------------- F5: what is put on and lost


def test_f5_the_entry_s_units_are_put_on(tech: User, plant: int) -> None:
    batch = on_code(tech, plant, qty=12)

    found = the(batch)

    assert (found.put_on, found.contaminated, found.count_unit) == (12, 0, "plant")
    assert (found.stage, found.is_open) == ("P2", True)


def test_f5_thrown_away_and_quarantined_are_contaminated(
    tech: User, plant: int
) -> None:
    batch = on_code(tech, plant, qty=12)
    contaminate(tech, batch, 2)
    quarantine(uuid.uuid4(), tech, batch, 3)

    assert the(batch).contaminated == 5


def test_f5_a_subculture_s_thrown_and_kept_units_count_on_the_parent(
    tech: User, plant: int
) -> None:
    """The take-out's used units are not contamination (F4)."""
    batch = on_code(tech, plant, qty=12)
    session = a_session(media_code="M001", thrown=1, thrown_reason=FUNGAL, kept=1)
    subculture_session(uuid.uuid4(), tech, batch, session)

    assert the(batch).contaminated == 2


def test_q2_a_released_quarantine_still_counts(tech: User, plant: int) -> None:
    batch = on_code(tech, plant, qty=12)
    [held] = quarantine(uuid.uuid4(), tech, batch, 3).batch_ids

    release(uuid.uuid4(), tech, held)

    assert the(batch).contaminated == 3


def test_f4_a_quarantine_batch_is_left_out_and_adds_nothing(
    tech: User, plant: int
) -> None:
    """Its units were counted when they left the parent."""
    batch = on_code(tech, plant, qty=12)
    [held] = quarantine(uuid.uuid4(), tech, batch, 3).batch_ids
    contaminate(tech, held, 2)

    assert held not in counted_by_batch()
    assert the(batch).contaminated == 3


def test_a_loss_is_not_contamination(tech: User, plant: int) -> None:
    batch = on_code(tech, plant, qty=12)

    log(tech, batch, "loss", qty_out=1, reason_code=ROT)

    assert the(batch).contaminated == 0


def test_f5_a_transfer_into_the_batch_adds_to_units_put_on(
    tech: User, plant: int
) -> None:
    """A Transfer into an existing batch carries no medium; leaving it out
    could push a figure over 100 % (architect review)."""
    batch = on_code(tech, plant, qty=12)
    nursery = started(
        tech, plant, location_code="nursery", stage_code="A1", media_code=None
    )
    transfer(uuid.uuid4(), tech, nursery, a_move(qty=3, destination_id=batch))
    contaminate(tech, batch, 14)

    found = the(batch)

    assert (found.put_on, found.contaminated) == (15, 14)
    assert found.contaminated <= found.put_on


def test_f5_a_batch_put_on_by_a_transfer_counts_its_units_once(
    tech: User, plant: int
) -> None:
    """The Transfer is the medium entry, so it isn't added a second time."""
    nursery = started(
        tech, plant, location_code="nursery", stage_code="A1", media_code=None
    )
    move = a_move(qty=4, stage_code="P2", media_code=CODE)
    [moved] = transfer(uuid.uuid4(), tech, nursery, move).batch_ids

    assert the(moved).put_on == 4


def count_to(by: User, batch: int, qty: int) -> None:
    log(by, batch, "count", counted_qty=qty)


def test_g4_units_a_count_finds_are_put_on(tech: User, plant: int) -> None:
    """Without them a figure could pass 100 %."""
    batch = on_code(tech, plant, qty=12)
    count_to(tech, batch, 20)
    contaminate(tech, batch, 15)

    found = the(batch)

    assert (found.put_on, found.contaminated) == (20, 15)


@pytest.mark.parametrize("counts", [(10,), (10, 12)], ids=["fewer", "put right"])
def test_g4_only_a_net_increase_changes_units_put_on(
    tech: User, plant: int, counts: tuple[int, ...]
) -> None:
    batch = on_code(tech, plant, qty=12)
    for qty in counts:
        count_to(tech, batch, qty)

    assert the(batch).put_on == 12


def test_g4_a_count_on_a_split_child_adds_to_its_root(tech: User, plant: int) -> None:
    batch = on_code(tech, plant, qty=12)
    [child] = split(uuid.uuid4(), tech, batch, 4, "for Kim").batch_ids
    count_to(tech, child, 6)

    assert the(batch).put_on == 14


def test_a_transfer_out_to_the_nursery_is_not_followed(tech: User, plant: int) -> None:
    batch = on_code(tech, plant, qty=12)
    [moved] = transfer(uuid.uuid4(), tech, batch, a_move(qty=4)).batch_ids
    contaminate(tech, moved, 1)

    assert moved not in counted_by_batch()
    assert the(batch).contaminated == 0


# -------------------------------------------- F4: split children roll up


def test_f4_a_split_child_adds_to_its_root_not_to_the_count(
    tech: User, plant: int
) -> None:
    batch = on_code(tech, plant, qty=12)
    [child] = split(uuid.uuid4(), tech, batch, 4, "for Kim").batch_ids
    contaminate(tech, batch, 1)
    contaminate(tech, child, 2)

    found = counted_by_batch()

    assert list(found) == [batch]
    assert (found[batch].put_on, found[batch].contaminated) == (12, 3)


def test_f4_however_many_splits_down_up_to_the_cap(tech: User, plant: int) -> None:
    assert SPLIT_DEPTH_MAX == 10
    batch = on_code(tech, plant, qty=SPLIT_DEPTH_MAX + 2)
    chain = [batch]
    for depth in range(1, SPLIT_DEPTH_MAX + 2):  # 11 levels
        left = SPLIT_DEPTH_MAX + 2 - depth
        [child] = split(uuid.uuid4(), tech, chain[-1], left, f"level {depth}").batch_ids
        chain.append(child)
    contaminate(tech, chain[SPLIT_DEPTH_MAX], 1)  # 10 levels down: counted
    contaminate(tech, chain[SPLIT_DEPTH_MAX + 1], 1)  # 11: past the cap

    assert the(batch).contaminated == 1


# ----------------------------------------- F6, D-22, F8: open, unit, stage


def test_f6_a_closed_batch_counts_and_is_not_open(tech: User, plant: int) -> None:
    batch = on_code(tech, plant, qty=12)
    contaminate(tech, batch, 12)
    close(uuid.uuid4(), tech, batch)

    found = the(batch)

    assert (found.is_open, found.contaminated) == (False, 12)


def test_f6_a_closed_batch_with_an_open_split_child_is_still_open(
    tech: User, plant: int
) -> None:
    """Its figure can still go up: the child's units are still on the medium."""
    batch = on_code(tech, plant, qty=12)
    split(uuid.uuid4(), tech, batch, 12, "all of them")
    close(uuid.uuid4(), tech, batch)

    assert the(batch).is_open is True


def test_u5_8a_vessels_outside_s0_count_in_plants(tech: User, plant: int) -> None:
    vessels = on_code(tech, plant)
    plants = on_code(
        tech,
        plant,
        count_unit="plant",
        container_type_code="jar",
        plants_per_vessel=None,
    )

    assert (the(vessels).count_unit, the(plants).count_unit) == ("plant", "plant")


def test_f8_the_stage_filter_uses_the_stage_when_put_on(tech: User, plant: int) -> None:
    at_p1 = on_code(tech, plant, stage_code="P1")
    at_p2 = on_code(tech, plant, stage_code="P2")

    assert set(counted_by_batch("P1")) == {at_p1}
    assert set(counted_by_batch("P2")) == {at_p2}
    assert set(counted_by_batch()) == {at_p1, at_p2}


def test_oldest_entry_first(tech: User, plant: int) -> None:
    newer = on_code(tech, plant)
    older = on_code(tech, plant, occurred_at=days_ago(2, 9))

    assert [each.batch_id for each in batches_counted(CODE, None)] == [older, newer]


# ----------------------------------------------- the same queries (§4.3)


def queries() -> int:
    with CaptureQueriesContext(connection) as captured:
        batches_counted(CODE, None)
    return len(captured.captured_queries)


def test_more_batches_take_no_more_queries(tech: User, plant: int) -> None:
    first_version(tech)
    batch = on_code(tech, plant)
    split(uuid.uuid4(), tech, batch, 2, "one level")
    once = queries()
    for _ in range(5):
        more = on_code(tech, plant)
        split(uuid.uuid4(), tech, more, 2, "one level")
        contaminate(tech, more, 1)

    assert queries() == once
