"""U1.4b G2: the service rules the pages lean on (design §2, §4, §9).

F1 the below-zero refusal names the entry; F4 a Split's Correction pairs the
date; F9 a Correction's note is checked; F10 a resent Correction is "Already
saved" and one that changes nothing is refused after `start_operation`; F11 a
Correction may be voided; F12 a Tech may Undo an entry done by them; AC16
Done by on every page that saves work.

Red until G3: `staff_id` is not an argument yet, and the rules above don't
exist. Contracts G2 fixed: `staff_id` is a keyword on `start_batch`, `split`
and `close` and a field of `LogEntry`; the new rule is `correction_no_change`.
"""

import uuid

import pytest
from django.contrib.auth.models import User

from cucumber.accounts.permissions import standing
from cucumber.batches.services import start_batch
from cucumber.batches.tests.conftest import a_start
from cucumber.core.refusals import MESSAGES, Refused
from cucumber.core.tests.stock import (
    days_ago,
    intake_into_new_batch,
    live_count,
    log,
    new_lab_batch,
    refused,
    switch_off,
)
from cucumber.events.entries import LogEntry, log_entry
from cucumber.events.models import Event, EventReview
from cucumber.events.permissions import can_void
from cucumber.events.services import close, correct, split, void
from cucumber.events.tests.test_event_permissions import saved_ago
from cucumber.plants.tests.conftest import OUTSIDE_THE_WINDOW

pytestmark = pytest.mark.django_db

VOID_REASON = "void_wrong_batch"
FIX_REASON = "correction_wrong_quantity"
DATE_REASON = "correction_wrong_date"


def rows() -> tuple[int, int]:
    """Events and corrections' operations written: unchanged means nothing saved."""
    return Event.objects.count(), Event.objects.filter(action="correction").count()


def count_then_out(tech: User, plant: int) -> tuple[int, int, int]:
    """A batch of 10, a Count of 20, then an Out of 15 (5 left): (batch, count, out)."""
    batch = intake_into_new_batch(
        tech, plant, 10, location="lab", stage="P2", occurred_at=days_ago(3, 9)
    )
    counted = log(tech, batch, "count", counted_qty=20, occurred_at=days_ago(2, 9))
    out = log(tech, batch, "out", qty_out=15, occurred_at=days_ago(1, 9))
    assert live_count(batch) == 5
    return batch, counted, out


# --------------------------------------------------- F1: name the entry (AC14)
def test_f1_voiding_a_count_that_leaves_a_later_out_short_names_the_out(
    tech: User, supervisor: User, plant: int
) -> None:
    batch, counted, out = count_then_out(tech, plant)

    with pytest.raises(Refused) as caught:
        void(supervisor, counted, VOID_REASON)

    assert caught.value.rule == "batch_count_not_negative"
    assert list(caught.value.event_ids) == [out]
    assert live_count(batch) == 5


def test_f1_correcting_a_count_that_leaves_a_later_out_short_names_the_out(
    tech: User, supervisor: User, plant: int
) -> None:
    batch, counted, out = count_then_out(tech, plant)

    with pytest.raises(Refused) as caught:
        correct(supervisor, counted, FIX_REASON, counted_qty=12)

    assert caught.value.rule == "batch_count_not_negative"
    assert list(caught.value.event_ids) == [out]
    assert live_count(batch) == 5


# ------------------------------------------------ F4: a Split's date is paired
def test_f4_a_date_only_correction_of_a_split_moves_both_sides(
    tech: User, supervisor: User, plant: int
) -> None:
    parent = intake_into_new_batch(
        tech, plant, 10, location="lab", stage="P2", occurred_at=days_ago(6, 9)
    )
    saved = split(uuid.uuid4(), tech, parent, 4, "pre-order for Kim")
    [out] = [e for e in saved.event_ids if Event.objects.get(pk=e).action == "split"]
    moved = days_ago(3, 10)

    result = correct(supervisor, out, DATE_REASON, occurred_at=moved)

    assert len(result.event_ids) == 2
    for batch in [parent, *saved.batch_ids]:
        dates = {
            e.occurred_at
            for e in Event.objects.effective_events(batch)
            if e.id in saved.event_ids
        }
        assert dates == {moved}


# ------------------------------------------- F9: a Correction's note is checked
@pytest.mark.parametrize(
    ("note", "rule"),
    [
        ("hidden​char", "split_note_chars"),
        ("bell\x07", "split_note_chars"),
        ("n" * 501, "reason_note_too_long"),
    ],
    ids=["zero-width", "control", "501"],
)
def test_f9_a_correction_note_is_checked_like_a_void_note(
    tech: User, supervisor: User, plant: int, note: str, rule: str
) -> None:
    batch = new_lab_batch(tech, plant, 10)
    out = log(tech, batch, "out", qty_out=3)
    before = rows()

    with refused(rule):
        correct(supervisor, out, FIX_REASON, qty_out=2, note=note)

    assert rows() == before


# ------------------------------------------------ F10: no change, and a resend
def test_f10_a_correction_that_changes_nothing_is_refused_and_writes_nothing(
    tech: User, supervisor: User, plant: int
) -> None:
    batch = new_lab_batch(tech, plant, 10)
    out = log(tech, batch, "out", qty_out=3)
    before = rows()

    with refused("correction_no_change"):
        correct(supervisor, out, FIX_REASON, qty_out=3)

    assert rows() == before


def test_f10_a_resent_correction_is_already_saved_not_no_change(
    tech: User, supervisor: User, plant: int
) -> None:
    batch = new_lab_batch(tech, plant, 10)
    out = log(tech, batch, "out", qty_out=3)
    operation = uuid.uuid4()
    first = correct(supervisor, out, FIX_REASON, qty_out=2, operation_id=operation)
    before = rows()

    again = correct(supervisor, out, FIX_REASON, qty_out=2, operation_id=operation)

    assert (first.already_saved, again.already_saved) == (False, True)
    assert again.event_ids == first.event_ids
    assert rows() == before


# ------------------------------------------------------ F11: void a Correction
def test_f11_voiding_a_correction_restores_the_original_value(
    tech: User, supervisor: User, other_supervisor: User, plant: int
) -> None:
    batch = new_lab_batch(tech, plant, 10)
    out = log(tech, batch, "out", qty_out=3)
    [fix] = correct(supervisor, out, FIX_REASON, qty_out=1).event_ids
    assert live_count(batch) == 9

    void(other_supervisor, fix, VOID_REASON)

    assert live_count(batch) == 7


def test_f11_a_void_of_a_void_is_still_refused(
    tech: User, supervisor: User, other_supervisor: User, plant: int
) -> None:
    batch = new_lab_batch(tech, plant, 10)
    out = log(tech, batch, "out", qty_out=3)
    [first] = void(supervisor, out, VOID_REASON).event_ids

    with refused("void_of_void"):
        void(other_supervisor, first, VOID_REASON)


# ------------------------------------------------------------ words (F2, F10, F12)
@pytest.mark.parametrize(
    ("rule", "words"),
    [
        (
            "event_not_correctable",
            "This entry can't be corrected. To fix a correction, void it and "
            "correct the entry again.",
        ),
        ("event_not_found", "This entry doesn't exist."),
        ("correction_no_change", "Change at least one value."),
        (
            "undo_not_yours",
            "You can undo only entries you did or saved. A reviewer fixes the others.",
        ),
    ],
)
def test_the_new_and_changed_refusals_have_their_words(rule: str, words: str) -> None:
    assert MESSAGES[rule] == words


# -------------------------------------------- F12: a Tech may Undo what is theirs
def done_for(tech: User, supervisor: User, plant: int) -> tuple[int, int]:
    """A Count the Supervisor logged Done by the Tech: (batch, event)."""
    batch = new_lab_batch(tech, plant, 10)
    entry = LogEntry("count", 8, staff_id=tech.pk)
    [event] = log_entry(uuid.uuid4(), supervisor, batch, entry).event_ids
    return batch, event


def test_f12_a_tech_may_undo_an_entry_done_by_them_within_ten_minutes(
    tech: User, supervisor: User, plant: int
) -> None:
    batch, event = done_for(tech, supervisor, plant)
    originals = [Event.objects.get(pk=event)]
    assert can_void(standing(tech), originals)

    void(tech, event, VOID_REASON)

    assert live_count(batch) == 10
    assert not EventReview.objects.filter(event_id=event).exists()


def test_f12_not_at_eleven_minutes(tech: User, supervisor: User, plant: int) -> None:
    _, event = done_for(tech, supervisor, plant)
    saved_ago(event, OUTSIDE_THE_WINDOW)

    assert not can_void(standing(tech), [Event.objects.get(pk=event)])
    with refused("undo_too_late"):
        void(tech, event, VOID_REASON)


def test_f12_another_tech_still_may_not(
    tech: User, other_tech: User, supervisor: User, plant: int
) -> None:
    _, event = done_for(tech, supervisor, plant)

    assert not can_void(standing(other_tech), [Event.objects.get(pk=event)])
    with refused("undo_not_yours"):
        void(other_tech, event, VOID_REASON)


def test_f12_the_typing_supervisor_undoes_then_can_not_fix(
    tech: User, supervisor: User, plant: int
) -> None:
    _, event = done_for(tech, supervisor, plant)
    originals = [Event.objects.get(pk=event)]
    assert can_void(standing(supervisor), originals)

    saved_ago(event, OUTSIDE_THE_WINDOW)

    assert not can_void(standing(supervisor), originals)
    with refused("fix_own_entry"):
        void(supervisor, event, VOID_REASON)
    with refused("fix_own_entry"):
        correct(supervisor, event, FIX_REASON, counted_qty=9)


# ------------------------------------------------------------ AC16: Done by
def staff_of(event_ids: tuple[int, ...]) -> set[tuple[int | None, int]]:
    return {
        (e.staff_id, e.recorded_by_id) for e in Event.objects.filter(pk__in=event_ids)
    }


def test_ac16_a_log_entry_done_by_a_tech_saves_staff_and_the_typist(
    tech: User, supervisor: User, plant: int
) -> None:
    batch = new_lab_batch(tech, plant, 10)

    saved = log_entry(
        uuid.uuid4(), supervisor, batch, LogEntry("count", 8, staff_id=tech.pk)
    )

    assert staff_of(saved.event_ids) == {(tech.pk, supervisor.pk)}


def test_ac16_start_done_by_a_tech(tech: User, supervisor: User, plant: int) -> None:
    saved = start_batch(uuid.uuid4(), supervisor, plant, a_start(), staff_id=tech.pk)

    assert staff_of(saved.event_ids) == {(tech.pk, supervisor.pk)}


def test_ac16_a_split_done_by_a_tech_puts_staff_on_both_events(
    tech: User, supervisor: User, plant: int
) -> None:
    parent = new_lab_batch(tech, plant, 10)

    saved = split(uuid.uuid4(), supervisor, parent, 4, "for Kim", staff_id=tech.pk)

    assert len(saved.event_ids) == 2
    assert staff_of(saved.event_ids) == {(tech.pk, supervisor.pk)}


def test_ac16_a_close_done_by_a_tech(tech: User, supervisor: User, plant: int) -> None:
    batch = intake_into_new_batch(tech, plant, 2)
    log(tech, batch, "out", qty_out=2)

    saved = close(uuid.uuid4(), supervisor, batch, staff_id=tech.pk)

    assert staff_of(saved.event_ids) == {(tech.pk, supervisor.pk)}


def test_ac16_a_tech_naming_someone_else_is_refused(
    tech: User, other_tech: User, plant: int
) -> None:
    batch = new_lab_batch(tech, plant, 10)
    before = rows()

    with refused("staff_must_be_you"):
        log_entry(
            uuid.uuid4(), tech, batch, LogEntry("count", 8, staff_id=other_tech.pk)
        )

    assert rows() == before


@pytest.mark.parametrize("who", ["read_only", "no_role", "switched_off"])
def test_ac16_done_by_someone_who_can_not_log_work_is_refused(
    tech: User, supervisor: User, plant: int, who: str, request: pytest.FixtureRequest
) -> None:
    named = request.getfixturevalue(
        {"read_only": "read_only", "no_role": "no_role", "switched_off": "other_tech"}[
            who
        ]
    )
    if who == "switched_off":
        switch_off(named)
    batch = new_lab_batch(tech, plant, 10)
    before = rows()

    with refused("staff_not_active"):
        log_entry(
            uuid.uuid4(), supervisor, batch, LogEntry("count", 8, staff_id=named.pk)
        )

    assert rows() == before


def test_u1_4b_needs_no_migration() -> None:
    """Design §3: every column, check and reason list it needs exists."""
    from io import StringIO

    from django.core.management import call_command

    call_command("makemigrations", "--check", "--dry-run", stdout=StringIO())
