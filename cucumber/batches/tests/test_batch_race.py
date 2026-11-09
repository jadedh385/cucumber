"""U1.3 AC3, AC21, gate focus, design §4.2, §4.5: saves at the same moment.

AC3, in both orders, for Retire and for Void of the plant: one thread holds
its lock in an open transaction while the other waits for it.

- **Batch first:** the Start holds `FOR NO KEY UPDATE` on the plant; the
  Retire (`FOR UPDATE`) waits, then sees the committed open batch.
- **Plant first:** the Retire holds `FOR UPDATE`; the Start's `lock_plants`
  waits, then `take_new_batches` reads the plant again and refuses.

Never a batch on a Retired or Voided plant. The same for Retire against a
Reopen (F2). AC21: two splits of one batch take turns on its lock.

These tests commit, and the database is emptied after each, so they put
back the seed rows they need.
"""

import threading
import time
import uuid
from collections.abc import Callable

import pytest
from django.contrib.auth.models import User
from django.db import transaction

from cucumber.batches.models import Batch
from cucumber.batches.services import start_batch
from cucumber.batches.tests.conftest import VOID_REASON, a_start, close_event_of
from cucumber.core.refusals import Refused
from cucumber.core.tests.rows import make_plant
from cucumber.core.tests.stock import (
    intake_into_new_batch,
    live_count,
    log,
    make_staff,
    restore_reference_rows,
)
from cucumber.events.services import Saved, close, split, void
from cucumber.events.tests.test_concurrency import (
    LOCK_HOLD_SECONDS,
    THREAD_TIMEOUT_SECONDS,
    at_the_same_moment,
)
from cucumber.plants.lifecycle import Move, Outcome, change_status
from cucumber.plants.models import PlantStatusChange
from cucumber.plants.tests.conftest import a_change, status_of

pytestmark = pytest.mark.django_db(transaction=True)

LOSS_REASON = "loss_rot"
CLOSING = {Move.RETIRE: "retired", Move.VOID: "voided"}
REFUSED_AS = {Move.RETIRE: "plant_has_open_batch", Move.VOID: "plant_has_batches"}


@pytest.fixture
def ready() -> None:
    restore_reference_rows()


def first_holds_then(
    first: Callable[[], object], then: Callable[[], object]
) -> list[object]:
    """`first` saves and keeps its transaction open a moment; `then` starts
    once `first` holds its locks. Each result, or what it raised, in order."""
    holding = threading.Event()

    def hold() -> object:
        try:
            with transaction.atomic():
                done = first()
                holding.set()
                time.sleep(LOCK_HOLD_SECONDS)
            return done
        finally:
            holding.set()  # a refused `first` mustn't leave `then` waiting

    def after() -> object:
        assert holding.wait(THREAD_TIMEOUT_SECONDS)
        return then()

    return at_the_same_moment([hold, after])


def start(tech: User, plant: int) -> Callable[[], Saved]:
    return lambda: start_batch(uuid.uuid4(), tech, plant, a_start())


def closing(admin: User, plant: int, move: Move) -> Callable[[], Outcome]:
    return lambda: change_status(admin, plant, a_change(move, "collection"))


def rule_of(result: object) -> str:
    assert isinstance(result, Refused), result
    return result.rule


# ------------------------------------------------------------ AC3, both orders
@pytest.mark.usefixtures("ready")
@pytest.mark.parametrize("move", [Move.RETIRE, Move.VOID])
def test_ac3_a_batch_saved_first_stops_the_plant_closing(move: Move) -> None:
    tech = make_staff("tech_1", "tech")
    admin = make_staff("admin", "admin")
    plant = make_plant(tech.pk)

    saved, closed = first_holds_then(start(tech, plant), closing(admin, plant, move))

    assert isinstance(saved, Saved), saved
    assert rule_of(closed) == REFUSED_AS[move]
    assert status_of(plant)[0] == "collection"
    assert Batch.objects.filter(plant_id=plant, status="open").count() == 1


@pytest.mark.usefixtures("ready")
@pytest.mark.parametrize("move", [Move.RETIRE, Move.VOID])
def test_ac3_a_plant_closed_first_takes_no_batch(move: Move) -> None:
    tech = make_staff("tech_1", "tech")
    admin = make_staff("admin", "admin")
    plant = make_plant(tech.pk)

    closed, saved = first_holds_then(closing(admin, plant, move), start(tech, plant))

    assert isinstance(closed, Outcome), closed
    assert rule_of(saved) == "plant_takes_no_batch"
    assert status_of(plant)[0] == CLOSING[move]
    assert not Batch.objects.filter(plant_id=plant).exists()


@pytest.mark.usefixtures("ready")
@pytest.mark.parametrize("move", [Move.RETIRE, Move.VOID])
def test_ac3_released_together_no_batch_ends_on_a_closed_plant(move: Move) -> None:
    tech = make_staff("tech_1", "tech")
    admin = make_staff("admin", "admin")
    plant = make_plant(tech.pk)

    results = at_the_same_moment([start(tech, plant), closing(admin, plant, move)])

    [refused] = [r for r in results if isinstance(r, Refused)]
    # Refused for the plant's status, not for some unrelated rule.
    assert refused.rule in {
        "plant_takes_no_batch",
        "plant_has_open_batch",
        "plant_has_batches",
    }, results
    assert len([r for r in results if isinstance(r, Saved | Outcome)]) == 1, results
    if status_of(plant)[0] == CLOSING[move]:
        assert not Batch.objects.filter(plant_id=plant).exists()


# ------------------------------------------------------- Retire against Reopen (F2)
def closed_batch(tech: User, plant: int) -> int:
    batch = intake_into_new_batch(tech, plant, 2)
    log(tech, batch, "loss", qty_out=2, reason_code=LOSS_REASON)
    close(uuid.uuid4(), tech, batch)
    return batch


@pytest.mark.usefixtures("ready")
def test_f2_a_reopen_saved_first_stops_the_retire() -> None:
    tech = make_staff("tech_1", "tech")
    admin = make_staff("admin", "admin")
    plant = make_plant(tech.pk)
    batch = closed_batch(tech, plant)

    reopened, retired = first_holds_then(
        lambda: void(admin, close_event_of(batch), VOID_REASON),
        closing(admin, plant, Move.RETIRE),
    )

    assert isinstance(reopened, Saved), reopened
    assert rule_of(retired) == "plant_has_open_batch"
    assert Batch.objects.get(pk=batch).status == "open"


@pytest.mark.usefixtures("ready")
def test_f2_a_retire_saved_first_stops_the_reopen() -> None:
    tech = make_staff("tech_1", "tech")
    admin = make_staff("admin", "admin")
    plant = make_plant(tech.pk)
    batch = closed_batch(tech, plant)

    retired, reopened = first_holds_then(
        closing(admin, plant, Move.RETIRE),
        lambda: void(admin, close_event_of(batch), VOID_REASON),
    )

    assert isinstance(retired, Outcome), retired
    assert rule_of(reopened) == "plant_takes_no_batch"
    assert Batch.objects.get(pk=batch).status == "closed"


# --------------------------------------------------- two splits at once (AC21)
@pytest.mark.usefixtures("ready")
def test_ac21_two_splits_that_fit_both_succeed() -> None:
    tech = make_staff("tech_1", "tech")
    other = make_staff("tech_2", "tech")
    batch = intake_into_new_batch(tech, make_plant(tech.pk), 10)

    results = at_the_same_moment(
        [
            lambda: split(uuid.uuid4(), tech, batch, 4, "pre-order"),
            lambda: split(uuid.uuid4(), other, batch, 4, "new protocol"),
        ]
    )

    assert all(isinstance(r, Saved) for r in results), results
    assert live_count(batch) == 2


@pytest.mark.usefixtures("ready")
def test_ac21_the_second_split_that_doesnt_fit_is_told_what_is_left() -> None:
    tech = make_staff("tech_1", "tech")
    other = make_staff("tech_2", "tech")
    batch = intake_into_new_batch(tech, make_plant(tech.pk), 10)

    results = at_the_same_moment(
        [
            lambda: split(uuid.uuid4(), tech, batch, 6, "pre-order"),
            lambda: split(uuid.uuid4(), other, batch, 6, "new protocol"),
        ]
    )

    refusals = [r for r in results if isinstance(r, Refused)]
    assert [r.rule for r in refusals] == ["split_more_than_left"], results
    assert refusals[0].message == "Only 4 left."
    children = Batch.objects.filter(parent_batch_id=batch)
    assert live_count(batch) + sum(c.live_count for c in children) == 10


# ----------------------------------------- a Candidate's first batch (Q3)
@pytest.mark.usefixtures("ready")
def test_q3_two_starts_on_one_candidate_make_it_collection_once() -> None:
    tech = make_staff("tech_1", "tech")
    other = make_staff("tech_2", "tech")
    plant = make_plant(tech.pk, status="candidate")

    results = at_the_same_moment([start(tech, plant), start(other, plant)])

    assert all(isinstance(r, Saved) for r in results), results
    assert status_of(plant)[0] == "collection"
    assert Batch.objects.filter(plant_id=plant).count() == 2
    assert PlantStatusChange.objects.filter(plant_id=plant).count() == 1


@pytest.mark.usefixtures("ready")
def test_q3_a_candidate_retired_first_takes_no_batch() -> None:
    tech = make_staff("tech_1", "tech")
    admin = make_staff("admin", "admin")
    plant = make_plant(tech.pk, status="candidate")

    retired, saved = first_holds_then(
        lambda: change_status(admin, plant, a_change(Move.RETIRE, "candidate")),
        start(tech, plant),
    )

    assert isinstance(retired, Outcome), retired
    assert rule_of(saved) == "plant_takes_no_batch"
    assert not Batch.objects.filter(plant_id=plant).exists()
