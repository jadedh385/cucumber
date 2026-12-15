"""U1.6 §4.3, §9 (Preview): the check step runs the real write and rolls it back.

It shows the source (and an existing destination) before and after, and
leaves no row behind. For every refusal the check step and the save refuse
by the same rule ("check = save"), as `test_subculture_previews.py`.

Red until G3: `preview_move` and the move services are stubs.
"""

import uuid
from collections.abc import Callable

import pytest
from django.contrib.auth.models import User

from cucumber.batches.models import Batch
from cucumber.batches.tests.conftest import started
from cucumber.core.refusals import Refused
from cucumber.core.tests.stock import intake_into_new_batch, log
from cucumber.events.moves import (
    Move,
    stage_change,
    transfer,
    write_stage_change,
    write_transfer,
)
from cucumber.events.previews import preview_move
from cucumber.events.tests.test_move_services import a_move
from cucumber.events.tests.test_subculture_services import everything

pytestmark = pytest.mark.django_db


@pytest.fixture
def source(tech: User, plant: int) -> int:
    return started(tech, plant, qty=24)


@pytest.fixture
def nursery(tech: User, plant: int, source: int) -> int:
    return started(tech, plant, location_code="nursery", stage_code="A1", qty=40)


def previewed_transfer(tech: User, source: int, move: Move, op: uuid.UUID):  # type: ignore[no-untyped-def]
    ids = {source} if move.destination_id is None else {source, move.destination_id}
    return preview_move(tech, ids, lambda: write_transfer(op, tech, source, move))


# ------------------------------------------------------------- what it says
def test_the_preview_shows_the_source_before_and_after(tech: User, source: int) -> None:
    op = uuid.uuid4()

    preview = previewed_transfer(tech, source, a_move(), op)

    assert preview.before[source].live_count == 24
    after = {b.pk: b for b in preview.after}
    assert after[source].live_count == 14


def test_the_preview_shows_the_new_batch(tech: User, source: int) -> None:
    preview = previewed_transfer(tech, source, a_move(), uuid.uuid4())

    [new] = [b for b in preview.after if b.pk != source]
    assert (new.live_count, new.location_id, new.stage_id, new.origin) == (
        10,
        "nursery",
        "A1",
        "transfer",
    )


def test_the_preview_shows_an_existing_destination_before_and_after(
    tech: User, source: int, nursery: int
) -> None:
    preview = previewed_transfer(
        tech, source, a_move(destination_id=nursery), uuid.uuid4()
    )

    assert preview.before[nursery].live_count == 40
    assert {b.pk: b.live_count for b in preview.after} == {source: 14, nursery: 50}


def test_a_stage_change_preview_shows_the_new_stage(tech: User, source: int) -> None:
    op = uuid.uuid4()

    preview = preview_move(
        tech, {source}, lambda: write_stage_change(op, tech, source, "A1")
    )

    assert preview.before[source].stage_id == "P2"
    assert [b.stage_id for b in preview.after] == ["A1"]


# ------------------------------------------------------- nothing left behind
def test_a_preview_leaves_no_row_and_the_save_after_it_is_a_first_save(
    tech: User, source: int
) -> None:
    op = uuid.uuid4()
    before = everything()

    previewed_transfer(tech, source, a_move(), op)

    assert everything() == before
    assert not transfer(op, tech, source, a_move()).already_saved
    assert Batch.objects.get(pk=source).live_count == 14


def test_a_refused_preview_writes_nothing_either(tech: User, source: int) -> None:
    before = everything()

    with pytest.raises(Refused):
        previewed_transfer(tech, source, a_move(qty=25), uuid.uuid4())

    assert everything() == before


def test_a_preview_doesn_t_take_the_batch_number(tech: User, source: int) -> None:
    """F7: the number the preview used is free again after the rollback."""
    preview = previewed_transfer(tech, source, a_move(), uuid.uuid4())
    [shown] = [b.plant_seq for b in preview.after if b.pk != source]

    saved = transfer(uuid.uuid4(), tech, source, a_move())

    [made] = saved.batch_ids
    assert Batch.objects.get(pk=made).plant_seq == shown


# ------------------------------------------------------ check = save, one table
Case = Callable[[User, int], tuple[int, Move | str | None]]


def lab(**overrides: object) -> Callable[[User, int], tuple[int, Move]]:
    return lambda tech, plant: (started(tech, plant, qty=24), a_move(**overrides))


def into_nursery(**overrides: object) -> Callable[[User, int], tuple[int, Move]]:
    def build(tech: User, plant: int) -> tuple[int, Move]:
        source = started(tech, plant, qty=24)
        nursery = started(tech, plant, location_code="nursery", stage_code="A1")
        return source, a_move(destination_id=nursery, **overrides)

    return build


def same_place(tech: User, plant: int) -> tuple[int, Move]:
    source = started(tech, plant, qty=24)
    return source, a_move(destination_id=started(tech, plant, qty=2))


def another_unit(tech: User, plant: int) -> tuple[int, Move]:
    """An S0 vessel lot never goes into plants (U5.8b F1)."""
    source = started(tech, plant, stage_code="S0", plants_per_vessel=None, qty=24)
    return source, a_move(destination_id=intake_into_new_batch(tech, plant, 5))


def held(tech: User, plant: int) -> tuple[int, Move]:
    from cucumber.events.tests.test_subculture_services import quarantined

    source = started(tech, plant, qty=24)
    nursery = started(tech, plant, location_code="nursery", stage_code="A1")
    return source, a_move(destination_id=quarantined(tech, nursery))


def from_nursery(**overrides: object) -> Callable[[User, int], tuple[int, Move]]:
    return lambda tech, plant: (
        started(tech, plant, location_code="nursery", stage_code="A1", qty=24),
        a_move(**overrides),
    )


CASES: dict[str, tuple[Callable[[User, int], tuple[int, Move]], str]] = {
    "zero": (lab(qty=0), "log_qty_range"),
    "too-many": (lab(qty=25), "log_more_than_left"),
    "no-stage": (lab(stage_code=None), "transfer_needs_stage"),
    "new-at-s0": (lab(stage_code="S0"), "transfer_seed_lot"),
    "no-medium": (from_nursery(stage_code="P2"), "batch_needs_medium"),
    "reserved": (lab(stage_code="P3"), "list_item_inactive"),
    "same-place": (same_place, "transfer_same_place"),
    "other-unit": (another_unit, "transfer_other_unit"),
    "quarantined-destination": (held, "transfer_destination_quarantined"),
    "unknown-destination": (lab(destination_id=999_999), "batch_not_found"),
    "bad-note": (lab(note="a\x07"), "split_note_chars"),
}


def rule_of(call: Callable[[], object]) -> str:
    with pytest.raises(Refused) as caught:
        call()
    return caught.value.rule


@pytest.mark.parametrize("case", CASES)
def test_the_check_step_and_the_save_refuse_by_the_same_rule(
    case: str, tech: User, plant: int
) -> None:
    build, rule = CASES[case]
    source, move = build(tech, plant)
    before = everything()

    checked = rule_of(lambda: previewed_transfer(tech, source, move, uuid.uuid4()))
    assert everything() == before
    saved = rule_of(lambda: transfer(uuid.uuid4(), tech, source, move))

    assert checked == saved == rule


@pytest.mark.parametrize(
    ("stage", "rule"),
    [(None, "stage_change_needs_stage"), ("P2", "stage_change_same")],
)
def test_a_stage_change_check_and_save_refuse_by_the_same_rule(
    tech: User, source: int, stage: str | None, rule: str
) -> None:
    before = everything()

    checked = rule_of(
        lambda: preview_move(
            tech,
            {source},
            lambda: write_stage_change(uuid.uuid4(), tech, source, stage),
        )
    )
    assert everything() == before
    saved = rule_of(lambda: stage_change(uuid.uuid4(), tech, source, stage))

    assert checked == saved == rule


def test_a_backdated_quantity_is_refused_by_the_check_step_too(
    tech: User, plant: int
) -> None:
    from cucumber.core.tests.stock import days_ago

    source = intake_into_new_batch(
        tech, plant, 10, location="lab", stage="P2", occurred_at=days_ago(3, 9)
    )
    log(tech, source, "count", counted_qty=20, occurred_at=days_ago(1, 9))

    move = a_move(qty=15, occurred_at=days_ago(2, 9))

    assert (
        rule_of(lambda: previewed_transfer(tech, source, move, uuid.uuid4()))
        == "log_more_than_left"
    )
