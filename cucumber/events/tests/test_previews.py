"""U1.4b §4, §9: the check step runs the real write and rolls it back.

What a Void or Correction would change (before and after counts, a Close that
reopens, a batch that becomes voided) and nothing left behind. For every
refusal the check step and the save refuse by the same rule ("check = save").
Red until G3: the previews are stubs.
"""

import uuid
from collections.abc import Callable
from typing import Any

import pytest
from django.contrib.auth.models import User

from cucumber.batches.models import Batch
from cucumber.core.refusals import Refused
from cucumber.core.tests.stock import (
    days_ago,
    intake_into_new_batch,
    live_count,
    log,
    new_lab_batch,
)
from cucumber.events.models import Event, EventReview, Operation
from cucumber.events.previews import FixPreview, preview_correction, preview_void
from cucumber.events.services import Restated, close, correct, split, void

pytestmark = pytest.mark.django_db

VOID_REASON = "void_wrong_batch"
FIX_REASON = "correction_wrong_quantity"


def everything() -> tuple[int, int, int, int, int]:
    """Row counts of every table a save writes: unchanged means rolled back."""
    return (
        Operation.objects.count(),
        Event.objects.count(),
        EventReview.objects.count(),
        Batch.objects.count(),
        sum(b.live_count for b in Batch.objects.all()),
    )


def changes_of(preview: FixPreview) -> dict[int, tuple[int, int, str | None]]:
    return {c.batch.pk: (c.before, c.after, c.becomes) for c in preview.changes}


# ------------------------------------------------------------------ what it says
def test_a_void_of_an_out_says_the_batch_goes_from_7_to_10(
    tech: User, supervisor: User, plant: int
) -> None:
    batch = new_lab_batch(tech, plant, 10)
    out = log(tech, batch, "out", qty_out=3)

    preview = preview_void(supervisor, uuid.uuid4(), out, VOID_REASON)

    assert [e.pk for e in preview.originals] == [out]
    assert changes_of(preview) == {batch: (7, 10, None)}


def test_a_void_of_a_split_lists_both_sides_and_the_batch_it_voids(
    tech: User, supervisor: User, plant: int
) -> None:
    parent = new_lab_batch(tech, plant, 10)
    saved = split(uuid.uuid4(), tech, parent, 4, "for Kim")
    [child] = saved.batch_ids

    preview = preview_void(supervisor, uuid.uuid4(), saved.event_ids[0], VOID_REASON)

    assert {e.pk for e in preview.originals} == set(saved.event_ids)
    assert changes_of(preview) == {parent: (6, 10, None), child: (4, 0, "voided")}


def test_a_void_of_a_close_says_the_batch_reopens(
    tech: User, supervisor: User, plant: int
) -> None:
    batch = intake_into_new_batch(tech, plant, 2)
    log(tech, batch, "out", qty_out=2)
    [closing] = close(uuid.uuid4(), tech, batch).event_ids

    preview = preview_void(supervisor, uuid.uuid4(), closing, VOID_REASON)

    assert changes_of(preview) == {batch: (0, 0, "open")}


def test_a_correction_of_a_count_says_8_becomes_9(
    tech: User, supervisor: User, plant: int
) -> None:
    batch = new_lab_batch(tech, plant, 10)
    counted = log(tech, batch, "count", counted_qty=8)

    preview = preview_correction(
        supervisor, uuid.uuid4(), counted, FIX_REASON, Restated(counted_qty=9)
    )

    assert changes_of(preview) == {batch: (8, 9, None)}


def test_a_correction_of_a_split_changes_both_sides(
    tech: User, supervisor: User, plant: int
) -> None:
    parent = new_lab_batch(tech, plant, 10)
    saved = split(uuid.uuid4(), tech, parent, 5, "for Kim")
    [child] = saved.batch_ids
    out = next(e for e in saved.event_ids if Event.objects.get(pk=e).action == "split")

    preview = preview_correction(
        supervisor, uuid.uuid4(), out, FIX_REASON, Restated(qty_out=4)
    )

    assert changes_of(preview) == {parent: (5, 6, None), child: (5, 4, None)}


# ------------------------------------------------------- it writes nothing
def test_a_preview_leaves_no_row_and_the_save_after_it_is_a_first_save(
    tech: User, supervisor: User, plant: int
) -> None:
    batch = new_lab_batch(tech, plant, 10)
    out = log(tech, batch, "out", qty_out=3)
    operation = uuid.uuid4()
    before = everything()

    preview_void(supervisor, operation, out, VOID_REASON)

    assert everything() == before
    assert live_count(batch) == 7
    saved = void(supervisor, out, VOID_REASON, operation_id=operation)
    assert not saved.already_saved
    assert live_count(batch) == 10


def test_a_preview_that_is_refused_writes_nothing_either(
    tech: User, supervisor: User, plant: int
) -> None:
    batch = new_lab_batch(tech, plant, 10)
    log(tech, batch, "out", qty_out=3)
    intake = Event.objects.get(batch_id=batch, action="intake").pk
    before = everything()

    with pytest.raises(Refused):
        preview_void(supervisor, uuid.uuid4(), intake, VOID_REASON)

    assert everything() == before


# ------------------------------------------- check = save, one table (AC19)
class Case:
    """A state, and the fix tried on it: `try_` is a preview or a save."""

    def __init__(
        self, name: str, rule: str, build: Callable[..., Callable[[bool], object]]
    ) -> None:
        self.name, self.rule, self.build = name, rule, build

    def __repr__(self) -> str:
        return self.name


def void_later_events(
    tech: User, supervisor: User, plant: int, **_: User
) -> Callable[[bool], object]:
    batch = new_lab_batch(tech, plant, 10)
    log(tech, batch, "out", qty_out=3)
    intake = Event.objects.get(batch_id=batch, action="intake").pk
    return lambda save: (_void if save else _p_void)(supervisor, intake)


def void_below_zero(
    tech: User, supervisor: User, plant: int, **_: User
) -> Callable[[bool], object]:
    batch = intake_into_new_batch(
        tech, plant, 10, location="lab", stage="P2", occurred_at=days_ago(3, 9)
    )
    counted = log(tech, batch, "count", counted_qty=20, occurred_at=days_ago(2, 9))
    log(tech, batch, "out", qty_out=15, occurred_at=days_ago(1, 9))
    return lambda save: (_void if save else _p_void)(supervisor, counted)


def void_not_yours(
    tech: User, other_tech: User, plant: int, **_: User
) -> Callable[[bool], object]:
    batch = new_lab_batch(tech, plant, 10)
    out = log(tech, batch, "out", qty_out=3)
    return lambda save: (_void if save else _p_void)(other_tech, out)


def void_of_void(
    tech: User, supervisor: User, plant: int, **_: User
) -> Callable[[bool], object]:
    batch = new_lab_batch(tech, plant, 10)
    out = log(tech, batch, "out", qty_out=3)
    [first] = void(supervisor, out, VOID_REASON).event_ids
    return lambda save: (_void if save else _p_void)(supervisor, first)


def correct_nothing_changed(
    tech: User, supervisor: User, plant: int, **_: User
) -> Callable[[bool], object]:
    batch = new_lab_batch(tech, plant, 10)
    out = log(tech, batch, "out", qty_out=3)
    return lambda save: (_correct if save else _p_correct)(supervisor, out, qty_out=3)


def correct_own_entry(
    supervisor: User, plant: int, **_: User
) -> Callable[[bool], object]:
    batch = new_lab_batch(supervisor, plant, 10)
    out = log(supervisor, batch, "out", qty_out=3)
    return lambda save: (_correct if save else _p_correct)(supervisor, out, qty_out=2)


def correct_a_void(
    tech: User, supervisor: User, plant: int, **_: User
) -> Callable[[bool], object]:
    batch = new_lab_batch(tech, plant, 10)
    out = log(tech, batch, "out", qty_out=3)
    [fix] = void(supervisor, out, VOID_REASON).event_ids
    return lambda save: (_correct if save else _p_correct)(supervisor, fix, qty_out=2)


def _p_void(who: User, event: int) -> FixPreview:
    return preview_void(who, uuid.uuid4(), event, VOID_REASON)


def _p_correct(who: User, event: int, **values: Any) -> FixPreview:
    return preview_correction(who, uuid.uuid4(), event, FIX_REASON, Restated(**values))


def _void(who: User, event: int) -> object:
    return void(who, event, VOID_REASON)


def _correct(who: User, event: int, **values: Any) -> object:
    return correct(who, event, FIX_REASON, **values)


CASES = [
    Case("later-events", "void_has_later_events", void_later_events),
    Case("below-zero", "batch_count_not_negative", void_below_zero),
    Case("not-yours", "undo_not_yours", void_not_yours),
    Case("void-of-void", "void_of_void", void_of_void),
    Case("no-change", "correction_no_change", correct_nothing_changed),
    Case("own-entry", "fix_own_entry", correct_own_entry),
    Case("correct-a-void", "event_not_correctable", correct_a_void),
]


def rule_of(call: Callable[[], object]) -> str:
    with pytest.raises(Refused) as caught:
        call()
    return caught.value.rule


@pytest.mark.parametrize("case", CASES, ids=repr)
def test_the_check_step_and_the_save_refuse_by_the_same_rule(
    case: Case,
    tech: User,
    other_tech: User,
    supervisor: User,
    plant: int,
) -> None:
    attempt = case.build(
        tech=tech, other_tech=other_tech, supervisor=supervisor, plant=plant
    )
    before = everything()

    checked = rule_of(lambda: attempt(False))
    assert everything() == before
    saved = rule_of(lambda: attempt(True))

    assert checked == saved == case.rule
