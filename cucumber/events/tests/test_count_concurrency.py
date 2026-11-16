"""U1.7 F3, design §9: a count sheet racing other writers on its batches.

The sheet locks every plant, then every batch in one ascending call, as a
transfer does, so a sheet racing a transfer, a one-batch Count or a Void
waits instead of deadlocking.

These tests commit, so they insert the reference rows they need.

Red until G3: `count_sheet` is a stub.
"""

import time
import uuid
from collections.abc import Collection

import pytest

from cucumber.batches.models import Batch
from cucumber.batches.tests.conftest import started
from cucumber.core.tests.rows import make_plant
from cucumber.core.tests.stock import (
    live_count,
    log,
    make_staff,
    restore_reference_rows,
)
from cucumber.events.counts import CountSheet, count_sheet
from cucumber.events.models import Event
from cucumber.events.services import void
from cucumber.events.tests.test_concurrency import at_the_same_moment
from cucumber.events.tests.test_move_concurrency import a_move, refusals
from cucumber.events.tests.test_move_services import run_transfer
from cucumber.events.writing import lock_batches

pytestmark = pytest.mark.django_db(transaction=True)

VOID_REASON = "void_wrong_batch"
LOCK_HOLD_SECONDS = 0.3


@pytest.fixture
def slow_sheet(monkeypatch: pytest.MonkeyPatch) -> None:
    """The sheet keeps its batch locks a little longer, so a racer has to wait."""

    def slow(ids: Collection[int]) -> object:
        locked = lock_batches(ids)
        time.sleep(LOCK_HOLD_SECONDS)
        return locked

    monkeypatch.setattr("cucumber.events.counts.lock_batches", slow, raising=False)


def run_sheet(by: object, counts: dict[int, int]) -> uuid.UUID:
    operation_id = uuid.uuid4()
    count_sheet(operation_id, by, CountSheet(counts))  # type: ignore[arg-type]
    return operation_id


def test_f3_a_sheet_racing_a_transfer_between_its_batches_both_finish(
    slow_sheet: None,
) -> None:
    restore_reference_rows()
    tech = make_staff("tech_1", "tech")
    plant = make_plant(tech.pk)
    lab = started(tech, plant, qty=20)
    nursery = started(tech, plant, location_code="nursery", stage_code="A1", qty=20)

    results = at_the_same_moment(
        [
            lambda: run_sheet(tech, {nursery: 18, lab: 19}),
            lambda: run_transfer(tech, nursery, a_move(3, lab)),
        ]
    )

    assert not [r for r in results if isinstance(r, Exception)], results
    sheet_first = Event.objects.filter(action="count").order_by("id").first()
    transfer_first = Event.objects.filter(action="transfer").order_by("id").first()
    assert sheet_first is not None and transfer_first is not None
    if sheet_first.pk < transfer_first.pk:  # the sheet, then the transfer
        assert (live_count(lab), live_count(nursery)) == (22, 15)
    else:  # the transfer, then the sheet's numbers
        assert (live_count(lab), live_count(nursery)) == (19, 18)


def test_f3_a_sheet_racing_a_one_batch_count_both_finish(slow_sheet: None) -> None:
    restore_reference_rows()
    tech = make_staff("tech_1", "tech")
    other = make_staff("tech_2", "tech")
    plant = make_plant(tech.pk)
    lab = started(tech, plant, qty=20)
    nursery = started(tech, plant, location_code="nursery", stage_code="A1", qty=20)

    results = at_the_same_moment(
        [
            lambda: run_sheet(tech, {lab: 18, nursery: 17}),
            lambda: log(other, nursery, "count", counted_qty=16),
        ]
    )

    assert not [r for r in results if isinstance(r, Exception)], results
    assert Event.objects.filter(action="count").count() == 3
    assert live_count(lab) == 18


def test_f3_a_sheet_racing_a_void_of_one_batchs_start(slow_sheet: None) -> None:
    """One wins; the loser is refused cleanly, never a deadlock or a 500."""
    restore_reference_rows()
    tech = make_staff("tech_1", "tech")
    supervisor = make_staff("supervisor_1", "supervisor")
    plant = make_plant(tech.pk)
    lab = started(tech, plant, qty=20)
    nursery = started(tech, plant, location_code="nursery", stage_code="A1", qty=20)
    creating = Event.objects.get(batch_id=nursery, action="intake").pk

    results = at_the_same_moment(
        [
            lambda: run_sheet(tech, {lab: 18, nursery: 17}),
            lambda: void(supervisor, creating, VOID_REASON),
        ]
    )

    rules = refusals(results)
    assert len(rules) == 1, results  # a Void under a later Count is refused too
    counted = isinstance(results[0], uuid.UUID)
    if counted:
        assert live_count(lab) == 18
    else:
        assert rules == ["batch_not_open"]
        assert live_count(lab) == 20  # all or none
        assert Batch.objects.get(pk=nursery).status == "voided"
