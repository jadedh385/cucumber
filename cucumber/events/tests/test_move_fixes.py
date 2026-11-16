"""U1.6 AC13–AC15, AC18, design §4.2, §9: a transfer's Void, Correction,
resend, rollback and Done by.

Uses the helpers of `test_move_services.py`.

Red until G3: `events/moves.py` is stubs.
"""

import uuid
from typing import Any

import pytest
from django.contrib.auth.models import User

from cucumber.batches.models import Batch
from cucumber.core.tests.stock import live_count, log, refused
from cucumber.events import services
from cucumber.events.models import Event
from cucumber.events.moves import stage_change, transfer
from cucumber.events.services import close, correct, void
from cucumber.events.tests.test_move_services import (
    CORRECTION_REASON,
    VOID_REASON,
    a_move,
    made_by,
    nursery,
    run_stage,
    run_transfer,
    source,
)
from cucumber.events.tests.test_subculture_services import everything

pytestmark = pytest.mark.django_db

__all__ = ["nursery", "source"]  # fixtures, used by name


# ---------------------------------------------------------------- Void (AC13)
def test_ac13_voiding_a_new_batch_transfer_voids_both_events_and_the_batch(
    tech: User, supervisor: User, source: int
) -> None:
    operation = run_transfer(tech, source, a_move())
    new = made_by(operation)

    void(
        supervisor,
        Event.objects.get(operation_id=operation, batch_id=source).pk,
        VOID_REASON,
    )

    assert live_count(source) == 24
    assert Batch.objects.get(pk=new.pk).status == "voided"
    assert (
        Event.objects.filter(action="void", batch_id__in=[source, new.pk]).count() == 2
    )


def test_ac13_a_void_is_refused_after_a_later_entry_on_the_new_batch(
    tech: User, supervisor: User, source: int
) -> None:
    operation = run_transfer(tech, source, a_move())
    log(tech, made_by(operation).pk, "out", qty_out=1)

    with refused("void_has_later_events"):
        void(
            supervisor,
            Event.objects.get(operation_id=operation, batch_id=source).pk,
            VOID_REASON,
        )


def test_ac13_voiding_an_existing_batch_transfer_puts_both_counts_back(
    tech: User, supervisor: User, source: int, nursery: int
) -> None:
    operation = run_transfer(tech, source, a_move(destination_id=nursery))

    void(
        supervisor,
        Event.objects.get(operation_id=operation, batch_id=source).pk,
        VOID_REASON,
    )

    assert (live_count(source), live_count(nursery)) == (24, 40)


def test_ac13_a_void_is_refused_once_the_destination_used_the_units(
    tech: User, supervisor: User, source: int, nursery: int
) -> None:
    operation = run_transfer(tech, source, a_move(qty=24, destination_id=nursery))
    log(tech, nursery, "out", qty_out=64)

    with refused("batch_count_not_negative"):
        void(
            supervisor,
            Event.objects.get(operation_id=operation, batch_id=source).pk,
            VOID_REASON,
        )


def test_ac13_a_source_closed_after_the_transfer_refuses_the_void_until_unclosed(
    tech: User, supervisor: User, source: int
) -> None:
    operation = run_transfer(tech, source, a_move(qty=24))
    close_op = uuid.uuid4()
    close(close_op, tech, source)
    out = Event.objects.get(operation_id=operation, batch_id=source).pk

    with refused("batch_not_open"):
        void(supervisor, out, VOID_REASON)
    void(supervisor, Event.objects.get(operation_id=close_op).pk, VOID_REASON)
    void(supervisor, out, VOID_REASON)

    assert live_count(source) == 24


def test_corrections_a_quantity_correction_of_either_side_changes_both(
    tech: User, supervisor: User, source: int, nursery: int
) -> None:
    operation = run_transfer(tech, source, a_move(destination_id=nursery))
    into = Event.objects.get(operation_id=operation, batch_id=nursery)

    correct(supervisor, into.pk, CORRECTION_REASON, qty_in=6)

    assert (live_count(source), live_count(nursery)) == (18, 46)


# ------------------------------------------------------------ a resend (AC14)
def test_ac14_a_double_tap_saves_a_transfer_once(tech: User, source: int) -> None:
    operation = run_transfer(tech, source, a_move())
    before = everything()

    again = transfer(operation, tech, source, a_move())

    assert again.already_saved
    assert everything() == before
    assert live_count(source) == 14


def test_ac14_a_double_tap_saves_a_stage_change_once(tech: User, source: int) -> None:
    operation = run_stage(tech, source, "A1")
    before = everything()

    again = stage_change(operation, tech, source, "A1")

    assert again.already_saved
    assert everything() == before


def test_ac14_a_resend_that_no_longer_fits_is_still_already_saved(
    tech: User, source: int
) -> None:
    operation = run_transfer(tech, source, a_move(qty=24))

    assert transfer(operation, tech, source, a_move(qty=24)).already_saved


# -------------------------------------------------------------- rollback (AC15)
@pytest.mark.parametrize("destination", ["new", "existing"])
def test_ac15_a_failure_after_the_sources_event_saves_nothing(
    tech: User,
    source: int,
    nursery: int,
    monkeypatch: pytest.MonkeyPatch,
    destination: str,
) -> None:
    def fail(*args: Any) -> Any:
        raise RuntimeError("forced in a test")

    patched = "make_batch" if destination == "new" else "refresh_all"
    monkeypatch.setattr(services, patched, fail)
    move = a_move(destination_id=nursery if destination == "existing" else None)
    before = everything()

    with pytest.raises(RuntimeError, match="forced in a test"):
        run_transfer(tech, source, move)

    assert everything() == before
    assert (live_count(source), live_count(nursery)) == (24, 40)


# ------------------------------------------------------------ Done by (AC18)
def test_ac18_done_by_goes_on_both_events_of_a_transfer(
    supervisor: User, tech: User, source: int
) -> None:
    operation = run_transfer(supervisor, source, a_move(staff_id=tech.pk))

    events = Event.objects.filter(operation_id=operation)
    assert {(e.staff_id, e.recorded_by_id) for e in events} == {
        (tech.pk, supervisor.pk)
    }
    assert events.count() == 2


def test_ac18_done_by_goes_on_a_stage_change(
    supervisor: User, tech: User, source: int
) -> None:
    operation = run_stage(supervisor, source, "A1", staff_id=tech.pk)

    [event] = Event.objects.filter(operation_id=operation)
    assert (event.staff_id, event.recorded_by_id) == (tech.pk, supervisor.pk)


def test_ac18_a_tech_naming_someone_else_is_refused(
    tech: User, other_tech: User, source: int
) -> None:
    before = everything()

    with refused("staff_must_be_you"):
        run_transfer(tech, source, a_move(staff_id=other_tech.pk))

    assert everything() == before
