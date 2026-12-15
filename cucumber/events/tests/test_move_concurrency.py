"""U1.6 F2, design §9: transfers that run at the same moment all finish.

The global lock order is plant, then every batch in one ascending call, so
two opposite transfers, or a transfer racing a quantity Correction of an
earlier one, wait for each other instead of deadlocking. A deadlock that
still happens (PostgreSQL `40P01`) is answered "Busy", not a 500
(`core/test_busy.py`).

These tests commit, so they insert the reference rows they need (as
`test_concurrency.py`).
"""

import time
import uuid
from collections.abc import Collection

import pytest

from cucumber.accounts.permissions import NotAllowed
from cucumber.batches.models import Batch
from cucumber.batches.tests.conftest import started
from cucumber.core.refusals import Refused
from cucumber.core.tests.rows import make_plant
from cucumber.core.tests.stock import (
    days_ago,
    intake_into_new_batch,
    live_count,
    log,
    make_staff,
    restore_reference_rows,
)
from cucumber.events.models import Event
from cucumber.events.moves import Move
from cucumber.events.services import correct, void
from cucumber.events.tests.test_concurrency import at_the_same_moment
from cucumber.events.tests.test_move_services import run_transfer
from cucumber.events.writing import lock_batches
from cucumber.plants.lifecycle import Move as PlantMove
from cucumber.plants.lifecycle import change_status
from cucumber.plants.models import Plant
from cucumber.plants.tests.conftest import a_change

pytestmark = pytest.mark.django_db(transaction=True)

CORRECTION_REASON = "correction_wrong_quantity"
VOID_REASON = "void_wrong_batch"


LOCK_HOLD_SECONDS = 0.3  # holds the locks so a racing writer really has to wait


@pytest.fixture
def held_locks(monkeypatch: pytest.MonkeyPatch) -> list[list[int]]:
    """Each transfer keeps its batch locks a little longer, and records the ids
    it asked for: the order bug shows on every run, not once in a while."""
    asked: list[list[int]] = []
    real = lock_batches

    def slow(ids: Collection[int]) -> object:
        asked.append(list(ids))
        locked = real(ids)
        time.sleep(LOCK_HOLD_SECONDS)
        return locked

    monkeypatch.setattr("cucumber.events.moves.lock_batches", slow)
    return asked


def a_move(qty: int, destination_id: int | None = None, **values: object) -> Move:
    return Move(qty, destination_id, stage_code="A1", media_code=None, **values)  # type: ignore[arg-type]


def refusals(results: list[object]) -> list[str]:
    """The rules that refused; any other exception (a deadlock, a 500) fails."""
    others = [r for r in results if isinstance(r, Exception) and not is_refusal(r)]
    assert not others, results
    return [r.rule for r in results if isinstance(r, Refused)]


def is_refusal(error: Exception) -> bool:
    return isinstance(error, Refused | NotAllowed)


def test_f2_two_opposite_transfers_both_finish(held_locks: list[list[int]]) -> None:
    """A (Lab) → B (Nursery) and B → A at the same moment."""
    restore_reference_rows()
    tech = make_staff("tech_1", "tech")
    plant = make_plant(tech.pk)
    lab = started(tech, plant, qty=20)
    nursery = started(tech, plant, location_code="nursery", stage_code="A1", qty=20)

    results = at_the_same_moment(
        [
            lambda: run_transfer(tech, lab, a_move(5, nursery)),
            lambda: run_transfer(tech, nursery, a_move(3, lab)),
        ]
    )

    assert not [r for r in results if isinstance(r, Exception)], results
    assert (live_count(lab), live_count(nursery)) == (18, 22)
    # one call per transfer, both batches; the ascending order is lock_batches's
    assert [sorted(ids) for ids in held_locks] == [sorted([lab, nursery])] * 2


def test_f2_a_transfer_racing_a_correction_of_an_earlier_one_both_finish(
    held_locks: list[list[int]],
) -> None:
    """Review A-H1: the destination's id is **below** the source's."""
    restore_reference_rows()
    tech = make_staff("tech_1", "tech")
    supervisor = make_staff("supervisor_1", "supervisor")
    plant = make_plant(tech.pk)
    nursery = started(tech, plant, location_code="nursery", stage_code="A1", qty=40)
    lab = started(tech, plant, qty=24)
    assert nursery < lab
    earlier = run_transfer(tech, lab, a_move(5, nursery))
    arrived = Event.objects.get(operation_id=earlier, batch_id=nursery).pk

    results = at_the_same_moment(
        [
            lambda: correct(supervisor, arrived, CORRECTION_REASON, qty_in=4),
            lambda: run_transfer(tech, lab, a_move(2, nursery)),
        ]
    )

    assert not [r for r in results if isinstance(r, Exception)], results
    assert (live_count(lab), live_count(nursery)) == (18, 46)
    # the setup transfer and the raced one: each one call, with both ids
    assert [sorted(ids) for ids in held_locks] == [[nursery, lab]] * 2


def test_a_transfer_racing_a_void_of_the_destinations_creating_operation() -> None:
    """One wins; the loser is refused cleanly and no unit is lost or made."""
    restore_reference_rows()
    tech = make_staff("tech_1", "tech")
    supervisor = make_staff("supervisor_1", "supervisor")
    plant = make_plant(tech.pk)
    lab = started(tech, plant, qty=20)
    nursery = started(tech, plant, location_code="nursery", stage_code="A1", qty=20)
    creating = Event.objects.get(batch_id=nursery, action="intake").pk

    results = at_the_same_moment(
        [
            lambda: run_transfer(tech, lab, a_move(5, nursery)),
            lambda: void(supervisor, creating, VOID_REASON),
        ]
    )

    rules = refusals(results)
    assert len(rules) == 1, results  # exactly one of the two is refused
    moved = isinstance(results[0], uuid.UUID)
    assert Batch.objects.get(pk=nursery).status == ("open" if moved else "voided")
    assert live_count(lab) == (15 if moved else 20)


def test_a_transfer_racing_a_count_of_the_destination() -> None:
    """F11 under the lock: the Count wins on its date, the transfer is refused
    if it lands second with a date before the Count."""
    restore_reference_rows()
    tech = make_staff("tech_1", "tech")
    plant = make_plant(tech.pk)
    lab = intake_into_new_batch(
        tech, plant, 30, location="lab", stage="P2", occurred_at=days_ago(5, 9)
    )
    nursery = intake_into_new_batch(
        tech, plant, 30, location="nursery", occurred_at=days_ago(5, 10)
    )

    results = at_the_same_moment(
        [
            lambda: run_transfer(
                tech, lab, a_move(5, nursery, occurred_at=days_ago(3, 9))
            ),
            lambda: log(
                tech, nursery, "count", counted_qty=30, occurred_at=days_ago(1, 9)
            ),
        ]
    )

    moved = isinstance(results[0], uuid.UUID)
    assert refusals(results) == ([] if moved else ["transfer_before_destination"])
    assert live_count(nursery) == 30  # the later Count settles it either way
    assert live_count(lab) == (25 if moved else 30)


def test_two_new_batch_transfers_on_one_plant_get_different_numbers() -> None:
    restore_reference_rows()
    tech = make_staff("tech_1", "tech")
    plant = make_plant(tech.pk)
    first = started(tech, plant, qty=20)
    second = started(tech, plant, qty=20)

    results = at_the_same_moment(
        [
            lambda: run_transfer(tech, first, a_move(5)),
            lambda: run_transfer(tech, second, a_move(5)),
        ]
    )

    assert not [r for r in results if isinstance(r, Exception)], results
    numbers = list(
        Batch.objects.filter(plant_id=plant).values_list("plant_seq", flat=True)
    )
    assert len(numbers) == len(set(numbers)) == 4


def test_a_transfer_racing_a_retire_of_the_plant() -> None:
    """No deadlock: either the transfer saves, or the Retire does and the
    transfer is refused; never a 500."""
    restore_reference_rows()
    tech = make_staff("tech_1", "tech")
    admin = make_staff("admin_1", "admin")
    plant = make_plant(tech.pk)
    lab = started(tech, plant, qty=20)
    status = Plant.objects.get(pk=plant).status

    results = at_the_same_moment(
        [
            lambda: run_transfer(tech, lab, a_move(5)),
            lambda: change_status(admin, plant, a_change(PlantMove.RETIRE, status)),
        ]
    )

    refusals(results)
    assert Batch.objects.filter(plant_id=plant).count() in (1, 2)


def test_u5_8b_two_cross_unit_transfers_out_of_one_source_both_finish(
    held_locks: list[list[int]],
) -> None:
    """U5.8b §10: 5 vessels become 25 plants, twice at once; one waits."""
    restore_reference_rows()
    tech = make_staff("tech_1", "tech")
    plant = make_plant(tech.pk)
    source = started(tech, plant, qty=20)
    to_plants = a_move(5, count_unit="plant", container_type_code="pot_4in", qty_in=25)

    results = at_the_same_moment(
        [
            lambda: run_transfer(tech, source, to_plants),
            lambda: run_transfer(tech, source, to_plants),
        ]
    )

    assert not [r for r in results if isinstance(r, Exception)], results
    made = Batch.objects.filter(parent_batch_id=source, origin="transfer")
    assert live_count(source) == 10
    assert sorted((b.count_unit, b.live_count) for b in made) == [("plant", 25)] * 2
