"""U1.6 AC1–AC15, AC18, design §4, §6, §9: the stage change and the transfer.

The source is PHL004's Lab batch from `started`: 24 vessels in Magenta boxes
at P2, 5 plants a vessel. An existing destination is a Nursery batch of the
same plant: 40 vessels in Magenta boxes at A1.

Contracts fixed here (where §4 left them open): `Move` as in §4.1;
`stage_change` and `transfer` take the form's operation id first, then who
typed it, then the batch; a refusal leaves no row anywhere (`everything()`).

Red until G3: `events/moves.py` is stubs and the new words don't exist.
"""

import uuid
from typing import Any

import pytest
from django.contrib.auth.models import User

from cucumber.batches.models import Batch
from cucumber.batches.tests.conftest import counted_as, started
from cucumber.core.refusals import MESSAGES, Refused
from cucumber.core.tests.rows import make_plant
from cucumber.core.tests.stock import (
    days_ago,
    intake_into_new_batch,
    live_count,
    log,
    make_staff,
    not_allowed,
    refused,
)
from cucumber.events.models import Event
from cucumber.events.moves import (
    Move,
    check_destination,
    destinations,
    other_location,
    stage_change,
    transfer,
)
from cucumber.events.services import close, void
from cucumber.events.tests.test_subculture_services import everything, quarantined
from cucumber.references.lists import ListName
from cucumber.references.tests.support import switched_off

pytestmark = pytest.mark.django_db

VOID_REASON = "void_wrong_batch"
CORRECTION_REASON = "correction_wrong_quantity"  # seeded (references 0012)

NEW_WORDS = {
    "batch_quarantined": "This batch is in quarantine. Release it first.",
    "stage_change_needs_stage": "Choose the new stage.",
    "stage_change_same": "The batch is already at {stage}.",
    "stage_change_not_seed": (
        "A batch can't go back to S0. Seed lots start on the Start page."
    ),
    "transfer_same_batch": "Choose another batch than this one.",
    "transfer_destination_quarantined": (
        "That batch is in quarantine. Choose another or a new batch."
    ),
    "destination_not_listed": "Choose one of the batches listed.",
    "transfer_other_plant": "That batch is another plant.",
    "transfer_other_unit": (
        "That batch counts {theirs}; this one counts {ours}. Choose a new batch."
    ),
    "transfer_same_place": (
        "A transfer moves units to the other place."
        " To keep units apart here, use Split."
    ),
    "transfer_seed_lot": "A seed lot moves only into another seed lot at S0.",
    "transfer_before_destination": (
        "That batch has entries after this date. Choose a later date or a new batch."
    ),
    "transfer_needs_stage": "Choose the new batch's stage.",
    "transfer_needs_medium": "A new batch in the Lab before P4 needs a medium.",
}


# ------------------------------------------------------------------ helpers
def a_move(**overrides: Any) -> Move:
    """10 vessels into a new Nursery batch at A1 (the Tray of the source)."""
    values: dict[str, Any] = {
        "qty": 10,
        "destination_id": None,
        "stage_code": "A1",
        "media_code": None,
        **overrides,
    }
    return Move(**values)


def run_transfer(
    by: User, source: int, move: Move, operation_id: uuid.UUID | None = None
) -> uuid.UUID:
    operation_id = operation_id or uuid.uuid4()
    transfer(operation_id, by, source, move)
    return operation_id


def run_stage(by: User, batch: int, stage: str | None, **values: Any) -> uuid.UUID:
    operation_id = values.pop("operation_id", None) or uuid.uuid4()
    stage_change(operation_id, by, batch, stage, **values)
    return operation_id


def refused_move(by: User, source: int, move: Move, rule: str) -> None:
    """The transfer is refused by `rule` and nothing at all is written."""
    before = everything()
    with refused(rule):
        run_transfer(by, source, move)
    assert everything() == before


def refused_stage(by: User, batch: int, stage: str | None, rule: str, **v: Any) -> None:
    before = everything()
    with refused(rule):
        run_stage(by, batch, stage, **v)
    assert everything() == before


def made_by(operation_id: uuid.UUID) -> Batch:
    return Batch.objects.get(created_operation_id=operation_id)


@pytest.fixture
def source(tech: User, plant: int) -> int:
    """PHL004 · B001 in the Lab: 24 vessels at P2."""
    return started(tech, plant, qty=24)


@pytest.fixture
def nursery(tech: User, plant: int, source: int) -> int:
    """An open Nursery batch of the same plant and unit: 40 vessels at A1."""
    return started(tech, plant, location_code="nursery", stage_code="A1", qty=40)


@pytest.fixture
def nursery_source(tech: User, plant: int) -> int:
    """A Nursery batch to move into the Lab: 24 vessels at A1."""
    return started(tech, plant, location_code="nursery", stage_code="A1", qty=24)


@pytest.fixture
def seed_lot(tech: User, plant: int) -> int:
    return started(
        tech,
        plant,
        stage_code="S0",
        count_unit="mg",
        plants_per_vessel=None,
        qty=400,
    )


# ------------------------------------------------------------ the words (§6)
@pytest.mark.parametrize(("rule", "words"), NEW_WORDS.items())
def test_s6_each_new_rule_has_its_words(rule: str, words: str) -> None:
    assert MESSAGES[rule] == words


def test_f5_the_old_quarantine_rule_name_is_gone() -> None:
    assert "subculture_quarantined" not in MESSAGES


# ------------------------------------------------------ stage change (AC1)
def test_ac1_one_stage_change_event_moves_the_batch(tech: User, source: int) -> None:
    operation = run_stage(tech, source, "A1", note="hardened")

    [event] = Event.objects.filter(batch_id=source, action="stage_change")
    assert (event.stage_to_id, event.note, event.operation_id) == (
        "A1",
        "hardened",
        operation,
    )
    batch = Batch.objects.get(pk=source)
    assert (batch.stage_id, batch.live_count, batch.location_id) == ("A1", 24, "lab")
    assert (event.qty_in, event.qty_out) == (0, 0)  # the columns default to 0


def test_ac1_a_nursery_batch_changes_stage_too(tech: User, nursery_source: int) -> None:
    run_stage(tech, nursery_source, "P4")

    assert Batch.objects.get(pk=nursery_source).stage_id == "P4"


# ------------------------------------------------------- the stage (AC2, AC5)
@pytest.mark.parametrize(
    ("stage", "rule"),
    [
        (None, "stage_change_needs_stage"),
        ("P2", "stage_change_same"),
        ("S0", "stage_change_not_seed"),
        ("P3", "list_item_inactive"),  # reserved: switched off
        ("ZZ", "list_item_unknown"),
    ],
)
def test_ac2_a_bad_stage_is_refused_and_nothing_is_saved(
    tech: User, source: int, stage: str | None, rule: str
) -> None:
    refused_stage(tech, source, stage, rule)


def test_ac2_a_switched_off_stage_is_refused(tech: User, source: int) -> None:
    switched_off(ListName.STAGES, "P1")

    refused_stage(tech, source, "P1", "list_item_inactive")


def test_ac2_same_stage_words_name_the_stage(tech: User, source: int) -> None:
    with pytest.raises(Refused) as caught:
        run_stage(tech, source, "P2")

    assert caught.value.message == "The batch is already at P2."


# ------------------------------------------------------------- the batch (AC3)
def test_ac3_a_closed_batch_is_refused(tech: User, source: int) -> None:
    log(tech, source, "out", qty_out=24)
    close(uuid.uuid4(), tech, source)

    refused_stage(tech, source, "A1", "batch_not_open")


def test_ac3_a_voided_batch_is_refused(
    tech: User, supervisor: User, source: int
) -> None:
    void(
        supervisor, Event.objects.get(batch_id=source, action="intake").pk, VOID_REASON
    )

    refused_stage(tech, source, "A1", "batch_not_open")


def test_ac3_a_quarantined_batch_is_refused_on_both_pages(
    tech: User, source: int
) -> None:
    held = quarantined(tech, source, 4)

    refused_stage(tech, held, "A1", "batch_quarantined")
    refused_move(tech, held, a_move(qty=1), "batch_quarantined")


def test_ac3_a_transfer_from_a_closed_batch_is_refused(tech: User, source: int) -> None:
    log(tech, source, "out", qty_out=24)
    close(uuid.uuid4(), tech, source)

    refused_move(tech, source, a_move(qty=1), "batch_not_open")


# ------------------------------------------------------------ seed lots (AC4)
def test_ac4_a_seed_lot_never_changes_stage(tech: User, seed_lot: int) -> None:
    refused_stage(tech, seed_lot, "P0", "batch_seed_stage_fixed")


def test_ac4_an_s0_source_carries_s0_and_asks_nothing_else(
    tech: User, seed_lot: int
) -> None:
    """Review A-N3: no stage, no medium; the new lot stays `S0` in `mg`."""
    operation = run_transfer(
        tech, seed_lot, a_move(qty=100, stage_code=None, media_code=None)
    )

    lot = made_by(operation)
    assert (lot.stage_id, lot.count_unit, lot.live_count, lot.location_id) == (
        "S0",
        "mg",
        100,
        "nursery",
    )
    assert live_count(seed_lot) == 300


def test_ac4_a_seed_lot_joins_only_another_seed_lot(
    tech: User, plant: int, seed_lot: int, nursery: int
) -> None:
    refused_move(
        tech, seed_lot, a_move(qty=10, destination_id=nursery), "transfer_other_unit"
    )
    other_lot = started(
        tech,
        plant,
        location_code="nursery",
        stage_code="S0",
        count_unit="mg",
        plants_per_vessel=None,
        qty=50,
    )

    run_transfer(tech, seed_lot, a_move(qty=10, destination_id=other_lot))

    assert (live_count(seed_lot), live_count(other_lot)) == (390, 60)


def test_ac4_a_batch_never_joins_a_seed_lot(tech: User, plant: int) -> None:
    """A seed lot counts mg or seeds, so the source counts seeds at A1."""
    seedlings = started(
        tech,
        plant,
        location_code="nursery",
        stage_code="A1",
        count_unit="seed",
        plants_per_vessel=None,
        qty=50,
    )
    lot = started(
        tech, plant, stage_code="S0", count_unit="seed", plants_per_vessel=None, qty=5
    )

    refused_move(
        tech, seedlings, a_move(qty=1, destination_id=lot), "transfer_seed_lot"
    )


def test_ac4_a_new_batch_can_not_start_at_s0(tech: User, source: int) -> None:
    refused_move(tech, source, a_move(stage_code="S0"), "transfer_seed_lot")


# ------------------------------------------------- a backdated change (F6)
def test_f6_a_backdated_stage_change_behind_a_newer_one_saves(
    tech: User, source: int
) -> None:
    run_stage(tech, source, "A1")

    run_stage(tech, source, "P1", occurred_at=days_ago(2, 9))

    assert Batch.objects.get(pk=source).stage_id == "A1"
    assert Event.objects.filter(batch_id=source, action="stage_change").count() == 2


# --------------------------------------------------- transfer, new batch (AC6)
def test_ac6_units_leave_the_source_and_arrive_in_a_new_batch(
    tech: User, source: int, plant: int
) -> None:
    operation = run_transfer(tech, source, a_move())

    new = made_by(operation)
    assert live_count(source) == 14
    assert (new.live_count, new.origin, new.parent_batch_id) == (10, "transfer", source)
    assert (new.plant_id, new.location_id, new.stage_id) == (plant, "nursery", "A1")
    assert (new.status, new.quarantined) == ("open", False)


def test_ac6_the_new_batch_carries_the_sources_unit_and_container(
    tech: User, source: int
) -> None:
    operation = run_transfer(tech, source, a_move())

    assert (
        counted_as(made_by(operation).pk)
        == counted_as(source)
        == (
            "vessel",
            "magenta_box",
            5,
        )
    )


def test_ac6_both_sides_are_transfer_events_of_one_operation(
    tech: User, source: int
) -> None:
    """F1: never an intake, so reports counting intake don't count the move."""
    operation = run_transfer(tech, source, a_move(note="to the bench"))

    events = Event.objects.filter(operation_id=operation).order_by("id")
    assert [e.action for e in events] == ["transfer", "transfer"]
    out, into = events
    assert (out.batch_id, out.qty_out, out.qty_in) == (source, 10, 0)
    assert (into.batch_id, into.qty_in, into.qty_out) == (
        made_by(operation).pk,
        10,
        0,
    )
    assert {e.note for e in events} == {"to the bench"}
    assert not Event.objects.filter(action="intake", operation_id=operation).exists()
    assert made_by(operation).created_operation_id == operation


def test_ac6_the_sum_of_live_counts_is_unchanged(tech: User, source: int) -> None:
    before = sum(Batch.objects.values_list("live_count", flat=True))

    run_transfer(tech, source, a_move(qty=24))

    assert sum(Batch.objects.values_list("live_count", flat=True)) == before


def test_ac6_the_new_batch_s_event_holds_its_stage_and_no_medium_at_the_nursery(
    tech: User, source: int
) -> None:
    operation = run_transfer(tech, source, a_move(media_code="M001"))

    into = Event.objects.get(operation_id=operation, qty_in=10)
    assert (into.stage_to_id, into.media_code_id) == ("A1", None)


def test_f10_a_container_type_switched_off_since_refuses_the_transfer(
    tech: User, source: int
) -> None:
    switched_off(ListName.CONTAINER_TYPES, "magenta_box")

    refused_move(tech, source, a_move(), "list_item_inactive")


# ------------------------------------------------------------ the number (AC7)
@pytest.mark.parametrize(
    ("qty", "rule"),
    [(0, "log_qty_range"), (-1, "log_qty_range"), (25, "log_more_than_left")],
)
def test_ac7_a_bad_quantity_is_refused_and_nothing_is_saved(
    tech: User, source: int, qty: int, rule: str
) -> None:
    refused_move(tech, source, a_move(qty=qty), rule)


def test_ac7_more_than_left_says_only_n_left(tech: User, source: int) -> None:
    with pytest.raises(Refused) as caught:
        run_transfer(tech, source, a_move(qty=25))

    assert caught.value.message == "Only 24 vessels left."


def test_ac7_a_quantity_that_fits_now_but_not_at_its_date_is_refused(
    tech: User, plant: int
) -> None:
    source = intake_into_new_batch(
        tech, plant, 10, location="lab", stage="P2", occurred_at=days_ago(3, 9)
    )
    log(tech, source, "count", counted_qty=20, occurred_at=days_ago(1, 9))

    refused_move(
        tech,
        source,
        a_move(qty=15, occurred_at=days_ago(2, 9), media_code=None),
        "log_more_than_left",
    )


# ------------------------------------------------- existing destination (AC8, AC9)
def test_ac9_units_join_an_existing_batch_and_keep_its_stage_and_container(
    tech: User, source: int, nursery: int
) -> None:
    operation = run_transfer(tech, source, a_move(destination_id=nursery))

    assert (live_count(source), live_count(nursery)) == (14, 50)
    batch = Batch.objects.get(pk=nursery)
    assert (batch.stage_id, batch.location_id) == ("A1", "nursery")
    assert Batch.objects.filter(created_operation_id=operation).count() == 0
    into = Event.objects.get(operation_id=operation, batch_id=nursery)
    assert (into.action, into.qty_in) == ("transfer", 10)


def test_sec_m2_an_existing_batch_never_gets_a_stage_or_medium_written(
    tech: User, source: int, nursery: int
) -> None:
    """Whatever was posted: the units take the destination's stage."""
    operation = run_transfer(
        tech, source, a_move(destination_id=nursery, stage_code="P4", media_code="M001")
    )

    into = Event.objects.get(operation_id=operation, batch_id=nursery)
    assert (into.stage_to_id, into.media_code_id) == (None, None)
    assert Batch.objects.get(pk=nursery).stage_id == "A1"


def test_ac8_the_destination_can_not_be_the_source(tech: User, source: int) -> None:
    refused_move(tech, source, a_move(destination_id=source), "transfer_same_batch")


def test_ac8_a_destination_in_the_same_place_is_refused(
    tech: User, plant: int, source: int
) -> None:
    same_place = started(tech, plant, qty=5)

    refused_move(tech, source, a_move(destination_id=same_place), "transfer_same_place")


def test_ac9_a_closed_destination_is_refused(
    tech: User, source: int, nursery: int
) -> None:
    log(tech, nursery, "out", qty_out=40)
    close(uuid.uuid4(), tech, nursery)

    refused_move(tech, source, a_move(destination_id=nursery), "batch_not_open")


def test_ac9_a_quarantined_destination_is_refused(
    tech: User, source: int, nursery: int
) -> None:
    held = quarantined(tech, nursery, 3)

    refused_move(
        tech, source, a_move(destination_id=held), "transfer_destination_quarantined"
    )


def test_ac9_another_plants_batch_is_refused_before_any_lock(
    tech: User, source: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = started(
        tech,
        make_plant(tech.pk, full_name="Other Plant"),
        location_code="nursery",
        stage_code="A1",
        qty=5,
    )

    def no_lock(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("a lock was taken before the refusal")

    with monkeypatch.context() as m:
        m.setattr("cucumber.events.moves.lock_plants", no_lock)
        m.setattr("cucumber.events.moves.lock_batches", no_lock)
        refused_move(tech, source, a_move(destination_id=other), "transfer_other_plant")


def test_a_person_with_no_role_can_neither_change_stage_nor_transfer(
    source: int,
) -> None:
    mali = make_staff("mali", None)

    before = everything()
    with not_allowed():
        run_stage(mali, source, "A1")
    with not_allowed():
        run_transfer(mali, source, a_move())
    assert everything() == before


def test_ac9_another_unit_is_refused(tech: User, plant: int, source: int) -> None:
    plants = intake_into_new_batch(tech, plant, 30)  # counts plants, in the Nursery

    refused_move(tech, source, a_move(destination_id=plants), "transfer_other_unit")


def test_ac9_an_unknown_destination_is_refused(tech: User, source: int) -> None:
    refused_move(tech, source, a_move(destination_id=999_999), "batch_not_found")


def test_f11_a_date_before_the_destinations_first_entry_is_refused(
    tech: User, plant: int, source: int
) -> None:
    nursery = started(tech, plant, location_code="nursery", stage_code="A1", qty=40)

    refused_move(
        tech,
        source,
        a_move(destination_id=nursery, occurred_at=days_ago(2, 9)),
        "transfer_before_destination",
    )


def test_f11_a_date_before_the_destinations_latest_count_is_refused(
    tech: User, plant: int
) -> None:
    source = intake_into_new_batch(
        tech, plant, 30, location="lab", stage="P2", occurred_at=days_ago(5, 9)
    )
    other = intake_into_new_batch(
        tech, plant, 30, location="nursery", occurred_at=days_ago(5, 10)
    )
    log(tech, other, "count", counted_qty=30, occurred_at=days_ago(1, 9))

    refused_move(
        tech,
        source,
        a_move(destination_id=other, occurred_at=days_ago(3, 9)),
        "transfer_before_destination",
    )


def test_f11_a_date_after_the_latest_count_saves(tech: User, plant: int) -> None:
    source = intake_into_new_batch(
        tech, plant, 30, location="lab", stage="P2", occurred_at=days_ago(5, 9)
    )
    other = intake_into_new_batch(
        tech, plant, 30, location="nursery", occurred_at=days_ago(5, 10)
    )
    log(tech, other, "count", counted_qty=30, occurred_at=days_ago(3, 9))

    run_transfer(
        tech, source, a_move(qty=5, destination_id=other, occurred_at=days_ago(2, 9))
    )

    assert live_count(other) == 35


# ------------------------------------------------ the choices (F8, §5.2)
def test_f8_destinations_lists_exactly_the_batches_check_destination_accepts(
    tech: User, plant: int, source: int, nursery: int
) -> None:
    candidates = {
        "good": nursery,
        "same-place": started(tech, plant, qty=5),
        "other-unit": intake_into_new_batch(tech, plant, 30),
        "other-plant": started(
            tech,
            make_plant(tech.pk, full_name="Other Plant"),
            location_code="nursery",
            stage_code="A1",
        ),
        "closed": started(tech, plant, location_code="nursery", stage_code="A1", qty=1),
    }
    log(tech, candidates["closed"], "out", qty_out=1)
    close(uuid.uuid4(), tech, candidates["closed"])
    candidates["held"] = quarantined(tech, nursery, 2)

    listed = set(
        destinations(Batch.objects.get(pk=source)).values_list("pk", flat=True)
    )

    accepted = set()
    for pk in [source, *candidates.values()]:
        try:
            check_destination(
                Batch.objects.get(pk=source), Batch.objects.get(pk=pk), None
            )
        except Refused:
            continue
        accepted.add(pk)
    assert listed == accepted == {nursery}


def test_f8_other_location_is_lab_to_nursery_and_back(
    source: int, nursery_source: int
) -> None:
    assert other_location(Batch.objects.get(pk=source)) == "nursery"
    assert other_location(Batch.objects.get(pk=nursery_source)) == "lab"


# ---------------------------------------------------- a new batch's stage (AC10)
def test_ac10_a_new_batch_always_has_a_stage(
    tech: User, source: int, nursery_source: int
) -> None:
    """Q1 a: a blank stage stays a Start-page choice."""
    refused_move(tech, source, a_move(stage_code=None), "transfer_needs_stage")
    refused_move(tech, nursery_source, a_move(stage_code=None), "transfer_needs_stage")


def test_ac10_a_new_lab_batch_before_p4_needs_a_medium(
    tech: User, nursery_source: int
) -> None:
    refused_move(tech, nursery_source, a_move(stage_code="P2"), "transfer_needs_medium")


def test_ac10_a_new_lab_batch_with_a_medium_saves_and_keeps_it(
    tech: User, nursery_source: int
) -> None:
    operation = run_transfer(
        tech, nursery_source, a_move(stage_code="P2", media_code="M001")
    )

    new = made_by(operation)
    assert (new.location_id, new.stage_id) == ("lab", "P2")
    assert Event.objects.get(operation_id=operation, qty_in=10).media_code_id == "M001"


def test_ac10_a_new_lab_batch_at_p4_needs_no_medium(
    tech: User, nursery_source: int
) -> None:
    operation = run_transfer(tech, nursery_source, a_move(stage_code="P4"))

    assert made_by(operation).stage_id == "P4"


def test_ac10_a_reserved_stage_is_refused_with_the_medium_rule_first(
    tech: User, nursery_source: int
) -> None:
    refused_move(tech, nursery_source, a_move(stage_code="P3"), "transfer_needs_medium")


@pytest.mark.parametrize(
    ("list_name", "overrides"),
    [
        # A1 is before P4, so the Lab batch needs its medium (F3).
        (ListName.STAGES, {"stage_code": "A1", "media_code": "M001"}),
        (ListName.MEDIA_CODES, {"stage_code": "P2", "media_code": "M001"}),
    ],
)
def test_ac10_a_switched_off_pick_is_refused(
    tech: User, nursery_source: int, list_name: ListName, overrides: dict[str, Any]
) -> None:
    switched_off(list_name, "A1" if list_name is ListName.STAGES else "M001")

    refused_move(tech, nursery_source, a_move(**overrides), "list_item_inactive")


# ------------------------------------------------------------- all units (AC12)
def test_ac12_moving_every_unit_leaves_the_source_open_at_zero(
    tech: User, source: int
) -> None:
    run_transfer(tech, source, a_move(qty=24))

    batch = Batch.objects.get(pk=source)
    assert (batch.live_count, batch.status) == (0, "open")


# --------------------------------------------------------------- the note
def test_note_characters_are_checked_on_both_pages(tech: User, source: int) -> None:
    refused_move(tech, source, a_move(note="bench\x07"), "split_note_chars")
    refused_stage(tech, source, "A1", "split_note_chars", note="bench\x07")
