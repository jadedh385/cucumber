"""U3.4b G5: `batch_totals` is the SQL form of the effective-event rules, so the
results pages load one row a batch. It must agree with them event for event.
"""

import uuid

import pytest
from django.contrib.auth.models import User

from cucumber.batches.tests.conftest import VOID_REASON, started
from cucumber.core.tests.stock import days_ago, log
from cucumber.events.models import Action, Event
from cucumber.events.moves import transfer
from cucumber.events.projection import count_differences, medium_entry
from cucumber.events.services import correct, split, void
from cucumber.events.subculture import quarantine, subculture_session
from cucumber.events.tests.test_move_services import a_move
from cucumber.events.tests.test_subculture_services import a_session
from cucumber.events.totals import (
    BatchTotals,
    SubcultureSession,
    batch_totals,
    sessions,
    stage_events,
)
from cucumber.plants.tests.conftest import plant_in

pytestmark = pytest.mark.django_db

LOST = (Action.CONTAMINATION, Action.QUARANTINE)
QUANTITY = "correction_wrong_quantity"
MEDIUM = "correction_wrong_media_code"
DATE = "correction_wrong_date"
FUNGAL = "contamination_fungal"


@pytest.fixture
def plant(user: int) -> int:
    return plant_in("portfolio", user, sku="PHL004")


def by_the_rules(batch_ids: list[int]) -> dict[int, BatchTotals]:
    """The same totals worked out from the effective events, one at a time."""
    return {
        batch_id: BatchTotals(
            entry=medium_entry(events),
            transferred_in=sum(e.qty_in for e in events if e.action == Action.TRANSFER),
            units_out=sum(e.qty_out for e in events if e.action in LOST),
            counted_up=sum(count_differences(events).values()),
        )
        for batch_id, events in Event.objects.effective_events_of(batch_ids).items()
    }


def test_the_totals_agree_with_the_effective_events(
    tech: User, supervisor: User, plant: int
) -> None:
    kept = started(tech, plant, occurred_at=days_ago(5, 9))
    first = log(
        tech, kept, "contamination", qty_out=2, reason_code=FUNGAL,
        occurred_at=days_ago(4, 9),
    )  # fmt: skip
    counted = log(tech, kept, "count", counted_qty=20, occurred_at=days_ago(3, 9))
    log(tech, kept, "count", counted_qty=18, occurred_at=days_ago(2, 9))
    log(tech, kept, "out", qty_out=1, reason_code="out_given_away")
    correct(supervisor, first, QUANTITY, qty_out=5)
    correct(supervisor, first, QUANTITY, qty_out=3)  # the newest one counts
    correct(supervisor, counted, DATE, occurred_at=days_ago(1, 9))  # reorders
    undone = correct(supervisor, first, QUANTITY, qty_out=9).event_ids[0]
    void(supervisor, undone, VOID_REASON)
    thrown = log(tech, kept, "contamination", qty_out=1, reason_code=FUNGAL)
    void(supervisor, thrown, VOID_REASON)

    moved = started(tech, plant)
    correct(
        supervisor,
        Event.objects.get(batch_id=moved).pk,
        MEDIUM,
        media_code="M003",
    )
    split(uuid.uuid4(), tech, moved, 2, "shelf")
    quarantine(uuid.uuid4(), tech, moved, 1, "fungus")
    nursery = started(
        tech, plant, location_code="nursery", stage_code="A1", media_code=None
    )
    transfer(uuid.uuid4(), tech, nursery, a_move(qty=3, destination_id=moved))
    gone = started(tech, plant)
    void(supervisor, Event.objects.get(batch_id=gone).pk, VOID_REASON)
    ids = list(Event.objects.values_list("batch_id", flat=True).distinct())

    found = batch_totals(ids, LOST)

    assert found == by_the_rules(ids)
    assert gone not in found
    assert found[kept].units_out == 3


def moved_onto_another_medium(
    tech: User, supervisor: User, plant: int
) -> tuple[int, int]:
    """Two entries: an intake on M001 3 days ago, then a Transfer in, 2 days
    ago, that a correction puts on M003. The batch and that Transfer's id."""
    into = started(tech, plant, occurred_at=days_ago(3, 9))
    source = started(
        tech, plant, location_code="nursery", stage_code="A1", media_code=None,
        occurred_at=days_ago(5, 9),
    )  # fmt: skip
    move = a_move(qty=3, destination_id=into, occurred_at=days_ago(2, 9))
    transfer(uuid.uuid4(), tech, source, move)
    moved_in = Event.objects.get(batch_id=into, action=Action.TRANSFER).pk
    correct(supervisor, moved_in, MEDIUM, media_code="M003")
    return into, moved_in


def test_the_medium_entry_and_the_counts_agree_after_corrections(
    tech: User, supervisor: User, plant: int
) -> None:
    later, _ = moved_onto_another_medium(tech, supervisor, plant)
    tied, moved_in = moved_onto_another_medium(tech, supervisor, plant)
    correct(supervisor, moved_in, DATE, occurred_at=days_ago(3, 9))
    early, moved_in = moved_onto_another_medium(tech, supervisor, plant)
    correct(supervisor, moved_in, DATE, occurred_at=days_ago(4, 9))
    intake = Event.objects.get(batch_id=early, action=Action.INTAKE).pk
    correct(supervisor, intake, QUANTITY, qty_in=7)
    correct(supervisor, intake, DATE, stage_to="P1")
    count = log(tech, early, "count", counted_qty=4, occurred_at=days_ago(1, 9))
    correct(supervisor, count, QUANTITY, counted_qty=25)
    log(
        tech, early, "out", qty_out=2, reason_code="out_given_away",
        occurred_at=days_ago(2, 12),
    )  # fmt: skip
    parent = started(tech, plant)  # its take-out names the children's medium
    subculture_session(uuid.uuid4(), tech, parent, a_session(media_code="M003"))
    ids = [later, tied, early, parent]

    for asked in (ids, *([one] for one in ids)):  # one batch's rows only, too
        assert batch_totals(asked, LOST) == by_the_rules(asked)


def test_no_batches_asks_nothing(django_assert_num_queries) -> None:  # type: ignore[no-untyped-def]
    with django_assert_num_queries(0):
        assert batch_totals([], LOST) == {}


# ------------------------------------------------- U5.1b F17: the other reads


def a_changed_family(tech: User, supervisor: User, plant: int) -> list[int]:
    """Sessions with a corrected quantity, a corrected date and a voided one."""
    parent = started(tech, plant, qty=60, occurred_at=days_ago(6, 9))
    for _ in range(3):
        subculture_session(uuid.uuid4(), tech, parent, a_session(thrown=1,
                           thrown_reason=FUNGAL, kept=1))  # fmt: skip
    first, second, third = Event.objects.filter(
        batch_id=parent, action=Action.SUBCULTURE
    ).order_by("id")
    correct(supervisor, first.pk, QUANTITY, qty_out=2)
    correct(supervisor, second.pk, DATE, occurred_at=days_ago(2, 9))
    void(supervisor, third.pk, VOID_REASON)
    moved_onto_another_medium(tech, supervisor, plant)
    return list(Event.objects.values_list("batch_id", flat=True).distinct())


def sessions_by_the_rules(batch_ids: list[int]) -> set[SubcultureSession]:
    found = Event.objects.effective_events_of(batch_ids)
    operation = dict(Event.objects.values_list("id", "operation_id"))
    return {
        SubcultureSession(
            batch_id,
            taken,
            tuple(
                sorted(
                    (child, e.qty_in)
                    for child, events in found.items()
                    for e in events
                    if e.action == Action.INTAKE
                    and operation[e.id] == operation[taken.id]
                )
            ),
        )
        for batch_id, events in found.items()
        for taken in events
        if taken.action == Action.SUBCULTURE
    }


def test_the_sessions_agree_with_the_effective_events(
    tech: User, supervisor: User, plant: int
) -> None:
    ids = a_changed_family(tech, supervisor, plant)

    found = sessions(None, None)

    assert set(found) == sessions_by_the_rules(ids)
    assert len(found) == 2
    assert [s.event.occurred_at for s in found] == sorted(
        s.event.occurred_at for s in found
    )
    day = days_ago(2, 9).date()
    assert [s.event.qty_out for s in sessions(day, day)] == [4]


def test_the_stage_events_agree_with_the_effective_events(
    tech: User, supervisor: User, plant: int
) -> None:
    ids = a_changed_family(tech, supervisor, plant)
    source = started(tech, plant)
    [sent] = transfer(uuid.uuid4(), tech, source, a_move(qty=3)).batch_ids
    log(tech, source, "stage_change", stage_to="A1")
    ids += [source, sent]

    expected = {
        batch_id: tuple(
            sorted(
                (e for e in events if e.stage_to or (e.qty_in and e.media_code)),
                key=lambda e: (e.occurred_at, e.id),
            )
        )
        for batch_id, events in Event.objects.effective_events_of(ids).items()
    }

    assert stage_events() == {k: v for k, v in expected.items() if v}
