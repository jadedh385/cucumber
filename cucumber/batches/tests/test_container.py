"""U1.11 AC1–AC9, design §2, §4, §8, §9: `batches/container.py`.

The change is one update of the batch row; the `batches` audit trigger
writes the trail. "Within 10 minutes" is read by the database clock: the
batch's `created_at` is set back by the test, since `now()` is fixed for a
transaction.

Contracts G2 fixed (design §15): a refusal by role is
`NotAllowed("role_not_allowed")`; every other refusal is `Refused`. Of the
two stale-form checks, "already in it" is judged before "changed since", so
a resent save is `batch_container_unchanged` (F9).

Red until G3: the service is a stub. Green on purpose: the F2 test, which
proves the audit trigger already keeps a note with no reason code.
"""

import uuid
from datetime import timedelta

import pytest
from django.contrib.auth.models import User

from cucumber.accounts.permissions import NotAllowed
from cucumber.batches.container import (
    ContainerChange,
    ContainerChanged,
    change_container,
    check_change,
    check_may_change,
    container_changes,
    container_open_to,
)
from cucumber.batches.models import Batch
from cucumber.batches.tests.conftest import VOID_REASON, started
from cucumber.batches.tests.containers import (
    NEW,
    NEW_LABEL,
    NOW_IN,
    WHY,
    a_change,
    container_of,
    entries,
    saved_ago,
    the_rest_of,
)
from cucumber.core.audit import VIA_APP, Reason, audited
from cucumber.core.refusals import Refused
from cucumber.core.tests.rows import as_system, db_now
from cucumber.core.tests.stock import live_count, not_allowed, refused
from cucumber.core.tests.test_cucumber_audit import audit_row_at
from cucumber.core.tests.trail import (
    NO_LONGER_USED,
    audit_mark,
    audit_rows_since,
    only_row,
)
from cucumber.events.models import Event
from cucumber.events.moves import Move, transfer
from cucumber.events.services import close, split, void
from cucumber.events.subculture import quarantine
from cucumber.references.lists import ListName
from cucumber.references.services import switch_off

pytestmark = pytest.mark.django_db

PLANT_BATCH = {"count_unit": "plant", "plants_per_vessel": None}
SEED_LOT = {
    "stage_code": "S0",
    "count_unit": "seed",
    "plants_per_vessel": None,
    "qty": 200,
}


def unchanged(batch: int, mark: int, was: tuple[object, object]) -> None:
    """Nothing was written: the batch as it was, no audit row."""
    assert container_of(batch) == was
    assert audit_rows_since(mark, "batches") == []


def voided(by: User, batch: int) -> None:
    """Void the batch's opening Intake: the batch is voided with it (Q8)."""
    intake = Event.objects.get(batch_id=batch, action="intake").pk
    void(by, intake, VOID_REASON)


def closed(by: User, batch: int) -> None:
    split(uuid.uuid4(), by, batch, live_count(batch), "sold on")
    close(uuid.uuid4(), by, batch)


def child_of(parent: int, origin: str) -> int:
    return Batch.objects.get(parent_batch_id=parent, origin=origin).pk


# ------------------------------------------------- F2: the trail, proven first
def test_f2_an_audit_row_keeps_a_note_with_no_reason_code(
    tech: User, fix_batch: int
) -> None:
    """The one unproven thing in the design (F2): green before the build."""
    mark = audit_mark()

    with audited(tech, reason=Reason("", WHY)):
        Batch.objects.filter(pk=fix_batch).update(container_type_id=NEW)

    row = only_row(mark, "batches")
    assert (row.reason_code, row.note) == (None, WHY)
    assert row.before == {"container_type_code": NOW_IN}
    assert row.after == {"container_type_code": NEW}
    assert (row.actor_id, row.via, row.action) == (tech.pk, VIA_APP, "update")


# ---------------------------------------------------------------- AC6: trail
def test_ac6_one_audit_row_with_old_new_person_time_and_note(
    supervisor: User, fix_batch: int
) -> None:
    mark = audit_mark()

    change_container(supervisor, fix_batch, a_change())

    row = only_row(mark, "batches")
    assert (row.table_name, row.row_pk, row.action) == (
        "batches",
        str(fix_batch),
        "update",
    )
    assert row.before == {"container_type_code": NOW_IN}
    assert row.after == {"container_type_code": NEW}
    assert (row.actor_id, row.at, row.via) == (supervisor.pk, db_now(), VIA_APP)
    assert (row.reason_code, row.note) == (None, WHY)
    assert audit_rows_since(mark) == [row]  # no other table touched


def test_ac6_the_note_is_stored_trimmed(supervisor: User, fix_batch: int) -> None:
    mark = audit_mark()

    change_container(supervisor, fix_batch, a_change(reason=f"  {WHY}  "))

    assert only_row(mark, "batches").note == WHY


# ------------------------------------------------- AC1: reviewers, any batch
@pytest.mark.parametrize("person", ["supervisor", "admin"])
@pytest.mark.parametrize("state", ["open", "closed", "quarantine child"])
def test_ac1_a_reviewer_changes_any_batch_and_nothing_else_moves(
    person: str,
    state: str,
    tech: User,
    fix_batch: int,
    request: pytest.FixtureRequest,
) -> None:
    who: User = request.getfixturevalue(person)
    batch = fix_batch
    if state == "closed":
        closed(tech, fix_batch)
    if state == "quarantine child":
        quarantine(uuid.uuid4(), tech, fix_batch, 2)
        batch = child_of(fix_batch, "quarantine")
    saved_ago(batch)  # not theirs, and long ago: only the row decides
    rest, written = the_rest_of(batch), entries()

    got = change_container(who, batch, a_change())

    assert got.pk == batch
    assert container_of(batch) == (NEW, 5)
    assert the_rest_of(batch) == rest
    assert entries() == written


@pytest.mark.parametrize("person", ["supervisor", "admin", "tech"])
def test_ac1_a_voided_batch_is_refused(
    person: str, admin: User, tech: User, fix_batch: int, request: pytest.FixtureRequest
) -> None:
    voided(admin, fix_batch)
    mark, was = audit_mark(), container_of(fix_batch)

    with refused("batch_container_voided"):
        change_container(request.getfixturevalue(person), fix_batch, a_change())

    unchanged(fix_batch, mark, was)


def test_an_unknown_batch_is_refused(admin: User) -> None:
    with refused("batch_not_found"):
        change_container(admin, 999_999, a_change())


# ------------------------------------------------- AC2: the creator's window
def test_ac2_the_tech_who_saved_it_changes_it_within_ten_minutes(
    tech: User, fix_batch: int
) -> None:
    change_container(tech, fix_batch, a_change())

    assert container_of(fix_batch) == (NEW, 5)


@pytest.mark.parametrize(
    ("minutes_ago", "is_open"), [(9.9, True), (10, False), (10.1, False)]
)
def test_ac2_the_window_closes_at_ten_minutes_by_the_database_clock(
    tech: User, fix_batch: int, minutes_ago: float, is_open: bool
) -> None:
    """`created_at > now() - UNDO_WINDOW`: exactly 10 minutes is outside."""
    saved_ago(fix_batch, timedelta(minutes=minutes_ago))
    batch = Batch.objects.get(pk=fix_batch)

    assert container_open_to(tech, batch) is is_open
    if is_open:
        change_container(tech, fix_batch, a_change())
    else:
        with refused("batch_container_too_late"):
            change_container(tech, fix_batch, a_change())


def test_ac2_after_ten_minutes_the_tech_is_told_and_nothing_is_written(
    tech: User, fix_batch: int
) -> None:
    saved_ago(fix_batch)
    mark, was = audit_mark(), container_of(fix_batch)

    with refused("batch_container_too_late"):
        change_container(tech, fix_batch, a_change())

    unchanged(fix_batch, mark, was)


def test_ac2_the_too_late_words_send_the_tech_to_a_reviewer(
    tech: User, fix_batch: int
) -> None:
    saved_ago(fix_batch)

    with pytest.raises(Refused) as caught:
        change_container(tech, fix_batch, a_change())

    assert "Supervisor" in caught.value.message


# ------------------------------------------------------- AC3: who may not
@pytest.mark.parametrize("person", ["other_tech", "read_only", "no_role"])
def test_ac3_others_are_refused_by_role(
    person: str, fix_batch: int, request: pytest.FixtureRequest
) -> None:
    mark, was = audit_mark(), container_of(fix_batch)

    with not_allowed("role_not_allowed"):
        change_container(request.getfixturevalue(person), fix_batch, a_change())

    unchanged(fix_batch, mark, was)


def test_ac3_a_deactivated_account_is_refused(
    deactivated_tech: User, fix_batch: int
) -> None:
    with not_allowed("account_not_active"):
        change_container(deactivated_tech, fix_batch, a_change())


def test_ac3_another_tech_learns_nothing_about_a_voided_batch(
    admin: User, other_tech: User, fix_batch: int
) -> None:
    """Permission is judged before state (design §4)."""
    voided(admin, fix_batch)

    with not_allowed("role_not_allowed"):
        change_container(other_tech, fix_batch, a_change())


# One rule for the button, the page, the check and the save (design §4).
AGREE = {
    # state: (person, voided, aged) -> the refusal, or None when allowed
    "own, in the window": ("tech", False, False, None),
    "own, past the window": ("tech", False, True, "batch_container_too_late"),
    "another tech's": ("other_tech", False, False, "role_not_allowed"),
    "own, voided": ("tech", True, False, "batch_container_voided"),
    "a supervisor, long ago": ("supervisor", False, True, None),
    "a supervisor, voided": ("supervisor", True, True, "batch_container_voided"),
    "read only": ("read_only", False, False, "role_not_allowed"),
}


@pytest.mark.parametrize("state", AGREE)
def test_ac3_the_button_and_the_rule_agree(
    state: str, admin: User, fix_batch: int, request: pytest.FixtureRequest
) -> None:
    person, is_voided, is_aged, rule = AGREE[state]
    if is_voided:
        voided(admin, fix_batch)
    if is_aged:
        saved_ago(fix_batch)
    who: User = request.getfixturevalue(person)
    batch = Batch.objects.get(pk=fix_batch)

    try:
        check_may_change(who, batch)
        got = None
    except (NotAllowed, Refused) as refusal:
        got = refusal.rule

    assert got == rule
    assert container_open_to(who, batch) is (rule is None)


# ------------------------------------------------------------- AC4: the reason
@pytest.mark.parametrize(
    ("reason", "rule"),
    [
        ("", "status_note_required"),
        ("   \n  ", "status_note_required"),
        ("a" * 501, "reason_note_too_long"),
        ("wrong\x00size", "status_note_chars"),
        ("wrong‮size", "status_note_chars"),
        ("wrong​size", "status_note_chars"),
        ("wrong size", "status_note_chars"),
        ("wrong⁦size", "status_note_chars"),
    ],
    ids=["blank", "spaces", "501", "nul", "bidi", "zero-width", "line-sep", "isolate"],
)
def test_ac4_a_missing_or_bad_reason_is_refused_and_nothing_written(
    supervisor: User, fix_batch: int, reason: str, rule: str
) -> None:
    mark, was = audit_mark(), container_of(fix_batch)

    with refused(rule):
        change_container(supervisor, fix_batch, a_change(reason=reason))

    unchanged(fix_batch, mark, was)


def test_ac4_five_hundred_are_counted_after_tidying(
    supervisor: User, fix_batch: int
) -> None:
    mark = audit_mark()

    change_container(supervisor, fix_batch, a_change(reason=f"   {'a' * 500}   "))

    assert only_row(mark, "batches").note == "a" * 500


def test_ac4_a_line_break_becomes_a_space(supervisor: User, fix_batch: int) -> None:
    mark = audit_mark()

    change_container(supervisor, fix_batch, a_change(reason="wrong\r\nsize"))

    assert only_row(mark, "batches").note == "wrong size"


# ---------------------------------------------------------- AC5: the choice
def test_ac5_the_same_container_is_refused_naming_it(
    supervisor: User, fix_batch: int
) -> None:
    mark, was = audit_mark(), container_of(fix_batch)

    with pytest.raises(Refused) as caught:
        change_container(supervisor, fix_batch, a_change(code=NOW_IN))

    assert caught.value.rule == "batch_container_unchanged"
    assert "Magenta box" in caught.value.message
    unchanged(fix_batch, mark, was)


@pytest.mark.parametrize(
    ("code", "rule"),
    [("tray", "list_item_inactive"), ("no_such_box", "list_item_unknown")],
)
def test_ac5_a_switched_off_or_unknown_container_is_refused(
    admin: User, supervisor: User, fix_batch: int, code: str, rule: str
) -> None:
    switch_off(admin, ListName.CONTAINER_TYPES, "tray", Reason(NO_LONGER_USED))
    mark, was = audit_mark(), container_of(fix_batch)

    with refused(rule):
        change_container(supervisor, fix_batch, a_change(code=code))

    unchanged(fix_batch, mark, was)


def test_ac5_a_batch_in_a_switched_off_container_can_still_leave_it(
    admin: User, supervisor: User, fix_batch: int
) -> None:
    switch_off(admin, ListName.CONTAINER_TYPES, NOW_IN, Reason(NO_LONGER_USED))

    change_container(supervisor, fix_batch, a_change())

    assert container_of(fix_batch) == (NEW, 5)


# ---------------------------------------------------- F9: stale form, resend
def test_f9_a_form_drawn_against_another_container_is_refused(
    supervisor: User, admin: User, fix_batch: int
) -> None:
    """A→B saved; a second form, drawn at A, asks for C: not silently over B."""
    change_container(admin, fix_batch, a_change(code=NEW))
    mark = audit_mark()

    with refused("batch_container_changed"):
        change_container(supervisor, fix_batch, a_change(code="tray"))

    unchanged(fix_batch, mark, (NEW, 5))


def test_f9_a_resent_save_is_told_it_is_already_in_it(
    supervisor: User, fix_batch: int
) -> None:
    change_container(supervisor, fix_batch, a_change())
    mark = audit_mark()

    with pytest.raises(Refused) as caught:
        change_container(supervisor, fix_batch, a_change())

    assert caught.value.rule == "batch_container_unchanged"
    assert NEW_LABEL in caught.value.message
    unchanged(fix_batch, mark, (NEW, 5))


# ---------------------------------------------------- AC7: children stay put
@pytest.mark.parametrize("origin", ["split", "transfer", "quarantine"])
def test_ac7_children_keep_their_container_when_the_parent_changes(
    origin: str, tech: User, supervisor: User, fix_batch: int
) -> None:
    child = made_child(tech, fix_batch, origin)

    change_container(supervisor, fix_batch, a_change())

    assert container_of(child)[0] == NOW_IN
    assert container_of(fix_batch)[0] == NEW


@pytest.mark.parametrize("origin", ["split", "transfer", "quarantine"])
def test_ac7_the_parent_keeps_its_container_when_a_child_changes(
    origin: str, tech: User, supervisor: User, fix_batch: int
) -> None:
    child = made_child(tech, fix_batch, origin)

    change_container(supervisor, child, a_change())

    assert container_of(fix_batch)[0] == NOW_IN
    assert container_of(child)[0] == NEW


def made_child(by: User, parent: int, origin: str) -> int:
    if origin == "split":
        split(uuid.uuid4(), by, parent, 2, "for the show")
    if origin == "transfer":
        transfer(uuid.uuid4(), by, parent, Move(2, None, "A1", None))
    if origin == "quarantine":
        quarantine(uuid.uuid4(), by, parent, 2)
    return child_of(parent, origin)


def test_f10_the_tech_who_saved_a_split_may_change_its_child(
    other_tech: User, fix_batch: int
) -> None:
    """The child's "saved by" is whoever saved the split (Q6), not the parent's."""
    split(uuid.uuid4(), other_tech, fix_batch, 2, "for the show")
    child = child_of(fix_batch, "split")

    change_container(other_tech, child, a_change())

    assert container_of(child)[0] == NEW


def test_f10_the_parent_s_tech_may_not_change_a_child_another_saved(
    tech: User, other_tech: User, fix_batch: int
) -> None:
    split(uuid.uuid4(), other_tech, fix_batch, 2, "for the show")
    child = child_of(fix_batch, "split")

    with not_allowed("role_not_allowed"):
        change_container(tech, child, a_change())


# ------------------------------------------------------- AC8: the estimate
def test_ac8_the_estimate_changes_with_the_container_in_one_row(
    supervisor: User, fix_batch: int
) -> None:
    mark = audit_mark()

    change_container(supervisor, fix_batch, a_change(estimate=6))

    assert container_of(fix_batch) == (NEW, 6)
    row = only_row(mark, "batches")
    assert row.before == {"container_type_code": NOW_IN, "plants_per_vessel": 5}
    assert row.after == {"container_type_code": NEW, "plants_per_vessel": 6}


def test_ac8_a_blank_estimate_leaves_the_column_and_the_trail_alone(
    supervisor: User, fix_batch: int
) -> None:
    """Never written as NULL (F6): the trail has the container key only."""
    mark = audit_mark()

    change_container(supervisor, fix_batch, a_change(estimate=None))

    assert container_of(fix_batch) == (NEW, 5)
    row = only_row(mark, "batches")
    assert set(row.before or {}) == set(row.after or {}) == {"container_type_code"}


def test_ac8_the_same_estimate_again_is_not_in_the_trail(
    supervisor: User, fix_batch: int
) -> None:
    mark = audit_mark()

    change_container(supervisor, fix_batch, a_change(estimate=5))

    assert set(only_row(mark, "batches").after or {}) == {"container_type_code"}


@pytest.mark.parametrize("estimate", [0, -1, 10_001])
def test_ac8_an_estimate_out_of_range_is_refused(
    supervisor: User, fix_batch: int, estimate: int
) -> None:
    mark, was = audit_mark(), container_of(fix_batch)

    with refused("batch_estimate_vessel_only"):
        change_container(supervisor, fix_batch, a_change(estimate=estimate))

    unchanged(fix_batch, mark, was)


def test_ac8_ten_thousand_is_the_largest_estimate(
    supervisor: User, fix_batch: int
) -> None:
    change_container(supervisor, fix_batch, a_change(estimate=10_000))

    assert container_of(fix_batch) == (NEW, 10_000)


@pytest.mark.parametrize("kind", ["plant batch", "seed lot"])
def test_ac8_a_batch_not_counted_in_vessels_refuses_an_estimate(
    kind: str, tech: User, supervisor: User, fix_plant: int
) -> None:
    batch = started(
        tech, fix_plant, **(PLANT_BATCH if kind == "plant batch" else SEED_LOT)
    )
    mark, was = audit_mark(), container_of(batch)

    with refused("batch_estimate_vessel_only"):
        change_container(supervisor, batch, a_change(estimate=4))

    unchanged(batch, mark, was)


@pytest.mark.parametrize("kind", ["plant batch", "seed lot"])
def test_ac8_a_batch_not_counted_in_vessels_still_changes_container(
    kind: str, tech: User, supervisor: User, fix_plant: int
) -> None:
    batch = started(
        tech, fix_plant, **(PLANT_BATCH if kind == "plant batch" else SEED_LOT)
    )

    change_container(supervisor, batch, a_change())

    assert container_of(batch) == (NEW, None)


# ------------------------------------------- AC9: reviewers past the window
@pytest.mark.parametrize("person", ["supervisor", "admin"])
def test_ac9_a_reviewer_who_saved_it_changes_it_after_ten_minutes(
    person: str, fix_plant: int, request: pytest.FixtureRequest
) -> None:
    who: User = request.getfixturevalue(person)
    batch = started(who, fix_plant)
    saved_ago(batch)

    change_container(who, batch, a_change())

    assert container_of(batch) == (NEW, 5)


# ------------------------------------------------------- the check step (§5)
def test_the_check_step_writes_nothing_and_returns_the_batch(
    supervisor: User, fix_batch: int
) -> None:
    mark, was = audit_mark(), container_of(fix_batch)

    got = check_change(supervisor, fix_batch, a_change(estimate=6))

    assert got.pk == fix_batch
    unchanged(fix_batch, mark, was)


@pytest.mark.parametrize(
    ("person", "change", "rule"),
    [
        ("other_tech", a_change(), "role_not_allowed"),
        ("supervisor", a_change(reason=""), "status_note_required"),
        ("supervisor", a_change(code=NOW_IN), "batch_container_unchanged"),
        ("supervisor", a_change(seen="tray"), "batch_container_changed"),
        ("supervisor", a_change(estimate=0), "batch_estimate_vessel_only"),
    ],
    ids=["role", "reason", "same", "stale", "estimate"],
)
def test_the_check_step_refuses_what_the_save_would(
    person: str,
    change: ContainerChange,
    rule: str,
    fix_batch: int,
    request: pytest.FixtureRequest,
) -> None:
    who: User = request.getfixturevalue(person)

    try:
        check_change(who, fix_batch, change)
        got = None
    except (NotAllowed, Refused) as refusal:
        got = refusal.rule

    assert got == rule


# ------------------------------------------------ the list on the batch page
def test_container_changes_lists_each_change_newest_first(
    supervisor: User, admin: User, fix_batch: int
) -> None:
    change_container(supervisor, fix_batch, a_change(estimate=6))
    change_container(admin, fix_batch, a_change(code="tray", seen=NEW, reason="Moved"))

    first, second = container_changes(fix_batch)

    assert isinstance(first, ContainerChanged)
    assert (first.actor_id, first.old_code, first.new_code, first.note) == (
        admin.pk,
        NEW,
        "tray",
        "Moved",
    )
    assert (first.old_estimate, first.new_estimate) == (None, None)
    assert (second.actor_id, second.old_code, second.new_code) == (
        supervisor.pk,
        NOW_IN,
        NEW,
    )
    assert (second.old_estimate, second.new_estimate, second.note) == (5, 6, WHY)
    assert first.at == second.at == db_now()


def test_container_changes_leaves_out_other_batch_updates(
    tech: User, fix_batch: int
) -> None:
    """A close, a split or a stage change updates the row too: not listed."""
    closed(tech, fix_batch)

    assert container_changes(fix_batch) == []


def test_container_changes_shows_another_writer_s_change_with_no_note(
    fix_batch: int,
) -> None:
    """v2 import or manual SQL: an update with no note still lists, note empty."""
    with as_system():
        Batch.objects.filter(pk=fix_batch).update(container_type_id=NEW)

    [shown] = container_changes(fix_batch)

    assert (shown.old_code, shown.new_code, shown.note) == (NOW_IN, NEW, "")


def test_container_changes_of_another_batch_are_not_listed(
    tech: User, supervisor: User, fix_plant: int, fix_batch: int
) -> None:
    other = started(tech, fix_plant)
    change_container(supervisor, other, a_change())

    assert container_changes(fix_batch) == []


def test_container_changes_skips_the_u1_3_fill_that_had_no_container(
    admin: User, fix_batch: int
) -> None:
    """Migration 0003 gave old batches a container: before was null, not a change."""
    audit_row_at(
        "2026-01-01T00:00:00+00:00",
        actor_id=admin.pk, table_name="batches", row_pk=str(fix_batch),
        action="update", before={"container_type_code": None},
        after={"container_type_code": "jar"}, via="app",
    )  # fmt: skip

    assert container_changes(fix_batch) == []
