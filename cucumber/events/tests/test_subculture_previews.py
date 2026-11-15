"""U1.5 §4.3, §9 (Preview, S1): the session's check step runs the real
`write_session` and rolls it back.

It shows the parent before and after, the subculture's new batches and the
quarantine child (read with `session_batches`, review S1), and leaves no row
behind. For every refusal the check step and the save refuse by the same rule.
`preview_void` / `preview_correction` keep their own tests (test_previews.py).

Red until G3: `preview_subculture` and the session services are stubs.
"""

import uuid
from collections.abc import Callable
from typing import Any

import pytest
from django.contrib.auth.models import User

from cucumber.batches.models import Batch
from cucumber.batches.tests.conftest import started
from cucumber.core.refusals import Refused
from cucumber.core.tests.stock import (
    days_ago,
    intake_into_new_batch,
    live_count,
    log,
)
from cucumber.events.previews import preview_subculture
from cucumber.events.subculture import Session, subculture_session
from cucumber.events.tests.test_subculture_services import (
    FUNGAL,
    a_session,
    contaminated,
    everything,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def parent(tech: User, plant: int) -> int:
    return started(tech, plant)


# ------------------------------------------------------------- what it says
def test_s1_the_preview_shows_the_parent_before_and_after(
    tech: User, parent: int
) -> None:
    preview = preview_subculture(tech, uuid.uuid4(), parent, contaminated())

    assert preview.parent.batch.pk == parent
    assert (preview.parent.before, preview.parent.after) == (12, 6)


def test_s1_the_preview_shows_each_new_batch(tech: User, parent: int) -> None:
    preview = preview_subculture(tech, uuid.uuid4(), parent, contaminated())

    assert len(preview.children) == 5
    assert {
        (c.count_unit, c.container_type_id, c.stage_id, c.live_count)
        for c in preview.children
    } == {("plant", "jar", "P1", 3)}


def test_s1_the_preview_shows_the_quarantine_child(tech: User, parent: int) -> None:
    preview = preview_subculture(tech, uuid.uuid4(), parent, contaminated())

    assert preview.quarantined is not None
    assert (preview.quarantined.live_count, preview.quarantined.quarantined) == (
        1,
        True,
    )


def test_s1_nothing_kept_shows_no_quarantine_child(tech: User, parent: int) -> None:
    preview = preview_subculture(tech, uuid.uuid4(), parent, a_session())

    assert preview.quarantined is None
    assert preview.parent.after == 6


# ------------------------------------------------------- nothing left behind
def test_a_preview_leaves_no_row_and_the_save_after_it_is_a_first_save(
    tech: User, parent: int
) -> None:
    operation = uuid.uuid4()
    before = everything()

    preview_subculture(tech, operation, parent, contaminated())

    assert everything() == before
    saved = subculture_session(operation, tech, parent, contaminated())
    assert not saved.already_saved
    assert live_count(parent) == 6


def test_a_refused_preview_writes_nothing_either(tech: User, parent: int) -> None:
    before = everything()

    with pytest.raises(Refused):
        preview_subculture(tech, uuid.uuid4(), parent, a_session(taken=13))

    assert everything() == before


def test_a_preview_doesn_t_take_the_batch_numbers(
    tech: User, parent: int, plant: int
) -> None:
    """F7: the numbers the preview showed are free again after the rollback."""
    preview = preview_subculture(tech, uuid.uuid4(), parent, a_session())
    shown = sorted(c.plant_seq for c in preview.children)

    subculture_session(uuid.uuid4(), tech, parent, a_session())

    saved = sorted(
        Batch.objects.filter(parent_batch_id=parent).values_list("plant_seq", flat=True)
    )
    assert saved == shown


# ------------------------------------------------ check = save, one table
def backdated(tech: User, plant: int) -> tuple[int, Session]:
    parent = intake_into_new_batch(
        tech, plant, 10, location="lab", stage="P2", occurred_at=days_ago(3, 9)
    )
    log(tech, parent, "count", counted_qty=20, occurred_at=days_ago(1, 9))
    return parent, a_session(taken=15, occurred_at=days_ago(2, 9))


def nursery(tech: User, plant: int) -> tuple[int, Session]:
    return intake_into_new_batch(tech, plant, 12), a_session()


def lab(**overrides: Any) -> Callable[[User, int], tuple[int, Session]]:
    return lambda tech, plant: (started(tech, plant), a_session(**overrides))


CASES: dict[str, tuple[Callable[[User, int], tuple[int, Session]], str]] = {
    "too-many": (lab(taken=13), "log_more_than_left"),
    "backdated": (backdated, "log_more_than_left"),
    "none-used": (lab(taken=2, kept=2), "subculture_none_used"),
    "21-children": (lab(children=21), "subculture_children_range"),
    "no-medium": (lab(media_code=None), "subculture_needs_medium"),
    "no-stage": (lab(stage_code=None), "batch_lab_needs_stage"),
    "child-at-s0": (lab(stage_code="S0"), "subculture_child_not_seed"),
    "child-in-mg": (lab(count_unit="mg"), "subculture_child_unit"),
    "no-reason": (lab(thrown=1), "reason_required"),
    "nursery": (nursery, "subculture_lab_only"),
    "bad-note": (lab(note="jar\x07"), "split_note_chars"),
    "fungal-ok-but-too-many-kept": (
        lab(thrown=1, thrown_reason=FUNGAL, kept=6, taken=6),
        "subculture_none_used",
    ),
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
    batch, session = build(tech, plant)
    before = everything()

    checked = rule_of(lambda: preview_subculture(tech, uuid.uuid4(), batch, session))
    assert everything() == before
    saved = rule_of(lambda: subculture_session(uuid.uuid4(), tech, batch, session))

    assert checked == saved == rule
