"""U1.3 AC11, AC13–AC20, design §4.3–§4.5, §6: split, close, reopen, and the
batches that are empty but still open.

`split`, `close` and `void` exist since U0.2b. U1.3 adds the carried unit,
container and estimate, "Only N left", the hidden-character note rule, "still
has N" on Close, and no reopening on a Retired or Voided plant. Tests that
don't need a count unit start their batch with U0.2b's helper, so each is red
only for its own rule; some guard existing rules and are green from the start.
"""

import uuid

import pytest
from django.contrib.auth.models import User

from cucumber.batches.services import empty_but_open
from cucumber.batches.tests.conftest import (
    NOT_WORKERS,
    VOID_REASON,
    WORKERS,
    batch_of,
    close_event_of,
    counted_as,
    refusal_of,
    started,
    written,
)
from cucumber.core.refusals import MESSAGES
from cucumber.core.tests.stock import (
    days_ago,
    intake_into_new_batch,
    live_count,
    log,
    not_allowed,
    refused,
)
from cucumber.events.models import Event
from cucumber.events.services import Saved, close, split, void
from cucumber.plants.lifecycle import Move, change_status
from cucumber.plants.tests.conftest import a_change, plant_in

pytestmark = pytest.mark.django_db

NOTE = "pre-order for Kim"
LOSS_REASON = "loss_rot"  # seeded (U0.2a)


@pytest.fixture
def held(user: int) -> int:
    return plant_in("collection", user)


@pytest.fixture
def twelve(tech: User, held: int) -> int:
    """An open Nursery batch of 12, from U0.2b's intake."""
    return intake_into_new_batch(tech, held, 12)


def split_off(by: User, batch: int, qty: int, note: str = NOTE) -> Saved:
    return split(uuid.uuid4(), by, batch, qty, note)


def child_of(saved: Saved) -> int:
    [child] = saved.batch_ids
    return child


def close_now(by: User, batch: int) -> Saved:
    return close(uuid.uuid4(), by, batch)


def emptied(by: User, batch: int) -> int:
    """Split every unit off, so the batch is at 0; the child's id."""
    return child_of(split_off(by, batch, live_count(batch)))


# ------------------------------------------------------ split (AC11, AC13)
def test_ac11_a_split_keeps_the_unit_container_and_estimate(
    tech: User, held: int
) -> None:
    parent = started(tech, held)

    child = child_of(split_off(tech, parent, 4))

    assert counted_as(child) == (
        "vessel",
        "magenta_box",
        5,
    )


def test_ac13_a_split_seed_lot_keeps_counting_seeds(tech: User, held: int) -> None:
    """`seed` and `mg` never mix: the child counts what its parent counts."""
    lot = started(
        tech,
        held,
        location_code="nursery",
        stage_code="S0",
        count_unit="seed",
        plants_per_vessel=None,
        qty=400,
    )

    child = child_of(split_off(tech, lot, 150))

    assert counted_as(child)[0] == "seed"
    assert (batch_of(child).stage_id, live_count(child)) == ("S0", 150)
    assert live_count(lot) == 250


def test_ac13_the_parent_and_child_still_add_up(tech: User, twelve: int) -> None:
    child = batch_of(child_of(split_off(tech, twelve, 4)))
    parent = batch_of(twelve)

    assert (parent.live_count, child.live_count) == (8, 4)
    assert parent.live_count + child.live_count == 12
    assert (child.plant_id, child.location_id, child.stage_id) == (
        parent.plant_id,
        parent.location_id,
        parent.stage_id,
    )
    assert (child.origin, child.parent_batch_id, child.status) == (
        "split",
        twelve,
        "open",
    )


def test_ac13_the_split_note_is_kept_on_the_split_event(
    tech: User, twelve: int
) -> None:
    split_off(tech, twelve, 4)

    assert Event.objects.get(batch_id=twelve, action="split").note == NOTE


# --------------------------------------------------------- split refusals (AC14)
def test_ac14_splitting_none_is_refused(tech: User, twelve: int) -> None:
    before = written()

    with refused("split_qty_positive"):
        split_off(tech, twelve, 0)

    assert written() == before


def test_ac14_splitting_more_than_is_left_says_how_many(
    tech: User, twelve: int
) -> None:
    before = written()

    refusal = refusal_of(lambda: split_off(tech, twelve, 13))

    assert refusal.rule == "split_more_than_left"
    assert refusal.message == "Only 12 left."
    assert written() == before
    assert live_count(twelve) == 12


@pytest.mark.parametrize("note", ["", "   ", "\t\n"])
def test_ac14_a_blank_note_is_refused(tech: User, twelve: int, note: str) -> None:
    before = written()

    with refused("split_needs_note"):
        split_off(tech, twelve, 4, note)

    assert written() == before


@pytest.mark.parametrize("note", ["pre-order​Kim", "pre-order\x07", "​"])
def test_ac14_a_note_with_a_hidden_character_is_refused(
    tech: User, twelve: int, note: str
) -> None:
    before = written()

    with refused("split_note_chars"):
        split_off(tech, twelve, 4, note)

    assert written() == before


def test_g4_a_split_note_of_500_characters_is_kept_and_501_refused(
    tech: User, twelve: int
) -> None:
    split_off(tech, twelve, 1, "n" * 500)

    with refused("reason_note_too_long"):
        split_off(tech, twelve, 1, "n" * 501)


@pytest.mark.parametrize("note", ["closed​wrong", "closed\x07wrong", "n" * 501])
def test_g4_a_reopen_note_is_checked_like_a_split_note(
    tech: User, held: int, note: str
) -> None:
    batch = intake_into_new_batch(tech, held, 2)
    emptied(tech, batch)
    close_now(tech, batch)
    before = written()

    with refused("split_note_chars" if len(note) < 500 else "reason_note_too_long"):
        void(tech, close_event_of(batch), VOID_REASON, note)

    assert written() == before
    assert batch_of(batch).status == "closed"


# ------------------------------------------------------------ split all (AC15)
def test_ac15_splitting_all_leaves_the_parent_open_at_zero(
    tech: User, twelve: int
) -> None:
    emptied(tech, twelve)

    parent = batch_of(twelve)
    assert (parent.status, parent.live_count) == ("open", 0)


# --------------------------------------------- closed or voided parent (AC16a)
def test_ac16a_a_closed_batch_cannot_be_split(tech: User, twelve: int) -> None:
    emptied(tech, twelve)
    close_now(tech, twelve)

    with refused("batch_not_open"):
        split_off(tech, twelve, 1)


def test_ac16a_a_voided_batch_cannot_be_split(tech: User, twelve: int) -> None:
    void(tech, Event.objects.get(batch_id=twelve).pk, VOID_REASON)

    with refused("batch_not_open"):
        split_off(tech, twelve, 1)


# -------------------------------------------------------- close (AC16, AC17)
def test_ac17_a_batch_above_zero_cannot_be_closed_and_says_what_it_has(
    tech: User, held: int
) -> None:
    batch = started(tech, held)
    before = written()

    refusal = refusal_of(lambda: close_now(tech, batch))

    assert refusal.rule == "batch_still_has"
    assert refusal.message == (
        "This batch still has 12 vessels. It can be closed only at 0."
    )
    assert written() == before


@pytest.mark.parametrize(
    ("unit", "qty", "words"),
    [
        ("plant", 1, "1 plant"),
        ("plant", 3, "3 plants"),
        ("mg", 250, "250 mg"),
        ("seed", 40, "40 seeds"),
        ("vessel", 1, "1 vessel"),
    ],
)
def test_ac17_the_count_is_said_in_the_batch_s_unit(
    tech: User, held: int, unit: str, qty: int, words: str
) -> None:
    batch = started(tech, held, count_unit=unit, plants_per_vessel=None, qty=qty)

    refusal = refusal_of(lambda: close_now(tech, batch))

    assert refusal.message.startswith(f"This batch still has {words}.")


def test_ac17_the_database_rule_stays_the_backstop() -> None:
    assert "batch_closed_needs_zero" in MESSAGES


def test_ac16_a_batch_at_zero_closes_with_a_close_event(
    tech: User, twelve: int
) -> None:
    emptied(tech, twelve)

    close_now(tech, twelve)

    batch = batch_of(twelve)
    assert batch.status == "closed"
    assert batch.closed_at is not None
    assert Event.objects.filter(batch_id=twelve, action="close").count() == 1


# --------------------------------------------------------------- reopen (AC18)
def test_ac18_voiding_the_close_reopens_at_zero_with_its_history(
    tech: User, twelve: int
) -> None:
    emptied(tech, twelve)
    close_now(tech, twelve)
    history = Event.objects.filter(batch_id=twelve).count()

    void(tech, close_event_of(twelve), VOID_REASON, "closed the wrong one")

    batch = batch_of(twelve)
    assert (batch.status, batch.live_count, batch.closed_at) == ("open", 0, None)
    assert Event.objects.filter(batch_id=twelve).count() == history + 1
    assert [row.batch.pk for row in empty_but_open()] == [twelve]


def lost_and_closed(by: User, batch: int) -> None:
    """Every unit lost, then closed: the plant keeps no open batch."""
    log(by, batch, "loss", qty_out=live_count(batch), reason_code=LOSS_REASON)
    close_now(by, batch)


def test_f2_a_batch_on_a_retired_plant_is_not_reopened(
    tech: User, admin: User, held: int, twelve: int
) -> None:
    """A Voided plant has no batch to reopen: Void needs none at all (U1.2)."""
    lost_and_closed(tech, twelve)
    change_status(admin, held, a_change(Move.RETIRE, "collection"))

    refusal = refusal_of(lambda: void(admin, close_event_of(twelve), VOID_REASON))

    assert refusal.rule == "plant_takes_no_batch"
    assert "Bring it back first." in refusal.message
    assert batch_of(twelve).status == "closed"


def test_f2_a_batch_on_a_held_plant_is_reopened_by_a_reviewer(
    tech: User, supervisor: User, twelve: int
) -> None:
    lost_and_closed(tech, twelve)

    void(supervisor, close_event_of(twelve), VOID_REASON)

    assert batch_of(twelve).status == "open"


# ------------------------------------------------------- empty but open (AC19)
def test_ac19_the_list_holds_open_batches_at_zero_only(tech: User, held: int) -> None:
    empty = intake_into_new_batch(tech, held, 3)
    emptied(tech, empty)  # its child holds 3
    closed = intake_into_new_batch(tech, held, 2)
    emptied(tech, closed)
    close_now(tech, closed)
    voided = intake_into_new_batch(tech, held, 5)
    void(tech, Event.objects.get(batch_id=voided).pk, VOID_REASON)

    assert [row.batch.pk for row in empty_but_open()] == [empty]


def test_ac19_each_says_the_date_it_reached_zero_oldest_first(
    tech: User, held: int
) -> None:
    newer = intake_into_new_batch(tech, held, 2, occurred_at=days_ago(3, 9))
    older = intake_into_new_batch(tech, held, 2, occurred_at=days_ago(5, 9))
    split(uuid.uuid4(), tech, newer, 2, NOTE, occurred_at=days_ago(2, 10))
    split(uuid.uuid4(), tech, older, 2, NOTE, occurred_at=days_ago(4, 10))

    listed = empty_but_open()

    assert [row.batch.pk for row in listed] == [older, newer]
    assert [row.reached_zero_at for row in listed] == [days_ago(4, 10), days_ago(2, 10)]


def test_f9_a_reopened_batch_reached_zero_on_the_split_not_the_void(
    tech: User, held: int
) -> None:
    batch = intake_into_new_batch(tech, held, 2, occurred_at=days_ago(3, 9))
    split(uuid.uuid4(), tech, batch, 2, NOTE, occurred_at=days_ago(2, 10))
    close_now(tech, batch)
    void(tech, close_event_of(batch), VOID_REASON)

    [listed] = empty_but_open()

    assert listed.reached_zero_at == days_ago(2, 10)


def test_ac19_nothing_empty_is_an_empty_list(tech: User, twelve: int) -> None:
    assert empty_but_open() == []


# ------------------------------------------------------- who may (AC20)
@pytest.mark.parametrize("person", WORKERS)
def test_ac20_tech_supervisor_and_admin_may_split_and_close(
    person: str, twelve: int, request: pytest.FixtureRequest
) -> None:
    who = request.getfixturevalue(person)

    emptied(who, twelve)
    close_now(who, twelve)

    assert batch_of(twelve).status == "closed"


@pytest.mark.parametrize("person", NOT_WORKERS)
def test_ac20_read_only_and_no_role_may_not_split(
    person: str, twelve: int, request: pytest.FixtureRequest
) -> None:
    before = written()

    with not_allowed():
        split_off(request.getfixturevalue(person), twelve, 4)

    assert written() == before


@pytest.mark.parametrize("person", NOT_WORKERS)
def test_ac20_read_only_and_no_role_may_not_close(
    person: str, tech: User, twelve: int, request: pytest.FixtureRequest
) -> None:
    emptied(tech, twelve)
    before = written()

    with not_allowed():
        close_now(request.getfixturevalue(person), twelve)

    assert written() == before
