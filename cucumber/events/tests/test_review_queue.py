"""U1.8 G2: the review queue read in the database (design §4.1, §9, §14).

F1 the Supervisor rule as a `Q` that agrees with `may_review`; F2 one item per
operation, oldest work date first; F3 the page's items and flags; F12, F14,
F15 the week, person and batch filters, each added to the reviewer's scope,
never instead of it; F21 / AC13 a Supervisor's Correction; F22 / S-9 the
reviewer's own count; A-9 an operation's events share their people.

Red until G3: `reviewable`, `waiting_operations`, `queue_items` and
`waiting_count` are stubs raising `NotImplementedError("U1.8 G3")`.
"""

import uuid
from datetime import date, datetime, time, timedelta

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from cucumber.batches.tests.conftest import started
from cucumber.core.tests.stock import (
    BANGKOK,
    days_ago,
    intake_into_new_batch,
    log,
    new_lab_batch,
    save,
    subculture_entries,
    switch_off,
)
from cucumber.events.models import Event, EventReview
from cucumber.events.moves import Move, transfer
from cucumber.events.reviews import (
    DATED_BEFORE_COUNT,
    ENTERED_LATE,
    QueueFilter,
    event_flags,
    may_review,
    queue_items,
    review,
    reviewable,
    reviewer_for,
    waiting_count,
    waiting_operations,
)
from cucumber.events.services import correct, split, void

pytestmark = pytest.mark.django_db

PAGE_SIZE = 25
EVERY_ROLE = ["admin", "supervisor", "other_supervisor", "tech", "read_only", "no_role"]


def operations(who: User, **filters: object) -> list[uuid.UUID]:
    """The operation ids in `who`'s queue, in the queue's order."""
    rows = waiting_operations(reviewer_for(who), QueueFilter(**filters))  # type: ignore[arg-type]
    return [row["operation_id"] for row in rows]


def operation_of(event_id: int) -> uuid.UUID:
    return Event.objects.get(pk=event_id).operation_id


def queries_for_items(who: User, ids: list[uuid.UUID]) -> int:
    reviewer = reviewer_for(who)
    with CaptureQueriesContext(connection) as queries:
        queue_items(reviewer, ids)
    return len(queries)


@pytest.fixture
def stock(plant: int, admin: User) -> int:
    """A Nursery batch of 100 the Admin took in a week ago: checked as saved."""
    return intake_into_new_batch(admin, plant, 100, occurred_at=days_ago(7, 0))


@pytest.fixture
def mixed(
    plant: int,
    stock: int,
    admin: User,
    supervisor: User,
    other_supervisor: User,
    tech: User,
) -> dict[str, int]:
    """One event of each kind the rule tells apart (F1's fixture)."""
    tech_out = log(tech, stock, "out", qty_out=1)
    fixed = log(tech, stock, "out", qty_out=2)
    undone = log(tech, stock, "out", qty_out=1)
    parent = new_lab_batch(admin, plant, 10)
    return {
        "tech": tech_out,
        "supervisor_own": log(supervisor, stock, "out", qty_out=1),
        "other_supervisor_own": log(other_supervisor, stock, "out", qty_out=1),
        "saved_for_tech": log(
            other_supervisor, stock, "out", qty_out=1, staff_id=tech.pk
        ),
        "done_by_admin": log(supervisor, stock, "out", qty_out=1, staff_id=admin.pk),
        "admin_own": log(admin, stock, "out", qty_out=1),
        "correction": correct(
            supervisor, fixed, "correction_wrong_quantity", qty_out=1
        ).event_ids[0],
        "void": void(tech, undone, "void_duplicate_entry").event_ids[0],
        "subculture": save(tech, *subculture_entries(parent, plant)).event_ids[0],
    }


# ------------------------------------------------------- F1: one rule, two forms
@pytest.mark.parametrize("who", EVERY_ROLE)
def test_f1_reviewable_and_may_review_agree_on_every_event(
    mixed: dict[str, int], who: str, request: pytest.FixtureRequest
) -> None:
    reviewer = reviewer_for(request.getfixturevalue(who))

    in_the_database = set(
        Event.objects.filter(reviewable(reviewer)).values_list("id", flat=True)
    )
    in_python = {
        event.pk for event in Event.objects.all() if may_review(reviewer, event)
    }

    assert in_the_database == in_python


def test_f1_a_switched_off_supervisor_reviews_nothing_in_either_form(
    mixed: dict[str, int], supervisor: User
) -> None:
    switch_off(supervisor)
    reviewer = reviewer_for(supervisor)

    assert not Event.objects.filter(reviewable(reviewer)).exists()
    assert not any(may_review(reviewer, event) for event in Event.objects.all())


def test_a9_every_event_of_an_operation_shares_who_did_it_and_who_saved_it(
    mixed: dict[str, int],
) -> None:
    """So an item (an operation) is wholly in a reviewer's scope or wholly out."""
    people: dict[uuid.UUID, set[tuple[int, int]]] = {}
    for event in Event.objects.all():
        people.setdefault(event.operation_id, set()).add(
            (event.staff_id, event.recorded_by_id)
        )
    assert all(len(pairs) == 1 for pairs in people.values()), people


# ------------------------------------------------------------- AC2: who sees what
def test_ac2_the_admin_sees_every_waiting_item(
    mixed: dict[str, int], admin: User
) -> None:
    waiting = {
        operation_of(mixed[kind])
        for kind in (
            "tech",
            "supervisor_own",
            "other_supervisor_own",
            "saved_for_tech",
            "done_by_admin",
            "correction",
            "void",
            "subculture",
        )
    }
    assert set(operations(admin)) == waiting


def test_ac2_a_supervisor_sees_only_tech_entries(
    mixed: dict[str, int], supervisor: User
) -> None:
    """Not their own, not another Supervisor's (done or saved), no Correction
    of theirs, no Void (D-03)."""
    expected = {operation_of(mixed["tech"]), operation_of(mixed["subculture"])}
    # Done by the Admin, saved by this Supervisor: theirs, so not in their queue.
    assert set(operations(supervisor)) == expected


@pytest.mark.parametrize("who", ["tech", "read_only", "no_role"])
def test_ac2_anyone_else_has_an_empty_queue(
    mixed: dict[str, int], who: str, request: pytest.FixtureRequest
) -> None:
    person = request.getfixturevalue(who)
    assert operations(person) == []
    assert waiting_count(person) == 0


def test_s9_the_admin_s_own_saves_are_never_waiting(
    stock: int, tech: User, admin: User
) -> None:
    own = log(admin, stock, "out", qty_out=1)
    out = log(tech, stock, "out", qty_out=1)
    fix = correct(admin, out, "correction_wrong_quantity", qty_out=2)
    other = log(tech, stock, "out", qty_out=1)
    the_void = void(admin, other, "void_duplicate_entry")

    shown = set(operations(admin))

    assert not shown & {
        operation_of(own),
        fix.operation_id,
        the_void.operation_id,
        operation_of(out),
        operation_of(other),
    }
    assert waiting_count(admin) == 0


# ------------------------------------------------- AC1, F2: one item per operation
def test_ac1_a_split_a_subculture_and_a_transfer_are_one_item_each(
    plant: int, admin: User, tech: User, supervisor: User
) -> None:
    lab = new_lab_batch(admin, plant, 10)
    subculture = save(tech, *subculture_entries(lab, plant)).operation_id
    the_split = split(uuid.uuid4(), tech, lab, 2, "too crowded").operation_id
    source = started(tech, plant, qty=24)
    moved = uuid.uuid4()
    transfer(moved, tech, source, Move(10, None, "A1", None))

    shown = operations(supervisor)

    for operation_id in (subculture, the_split, moved):
        assert shown.count(operation_id) == 1
    items = {
        item.operation_id: item for item in queue_items(reviewer_for(supervisor), shown)
    }
    assert len(items[subculture].event_ids) == 4
    assert len(items[the_split].event_ids) == 2
    assert len(items[moved].event_ids) == 2


def test_ac1_oldest_work_date_first_then_the_order_saved(
    stock: int, tech: User, supervisor: User
) -> None:
    today = log(tech, stock, "out", qty_out=1)
    two_days_back = log(tech, stock, "out", qty_out=1, occurred_at=days_ago(2, 9))
    also_two_days_back = log(tech, stock, "out", qty_out=1, occurred_at=days_ago(2, 9))
    three_days_back = log(tech, stock, "out", qty_out=1, occurred_at=days_ago(3, 9))

    assert operations(supervisor) == [
        operation_of(three_days_back),
        operation_of(two_days_back),
        operation_of(also_two_days_back),
        operation_of(today),
    ]


def test_ac1_checked_and_voided_entries_are_not_listed(
    stock: int, tech: User, supervisor: User, admin: User
) -> None:
    checked = log(tech, stock, "out", qty_out=1)
    review(admin, operation_of(checked))
    voided = log(tech, stock, "out", qty_out=1)
    void(tech, voided, "void_duplicate_entry")
    waiting = log(tech, stock, "out", qty_out=1)

    assert operations(supervisor) == [operation_of(waiting)]


def test_ac1_an_item_carries_its_events_with_what_the_page_shows(
    stock: int, tech: User, supervisor: User
) -> None:
    out = log(tech, stock, "out", qty_out=2)

    [item] = queue_items(reviewer_for(supervisor), [operation_of(out)])

    assert item.event_ids == (out,)
    [event] = item.events
    assert event.pk == out
    # Read with the item, not one query each when the page shows them.
    with CaptureQueriesContext(connection) as queries:
        _ = (event.batch.plant, event.staff, event.recorded_by, event.reason)
    assert len(queries) == 0


def test_ac1_a_void_item_carries_what_it_voids(
    stock: int, tech: User, admin: User
) -> None:
    out = log(tech, stock, "out", qty_out=1)
    the_void = void(tech, out, "void_duplicate_entry")

    [item] = queue_items(reviewer_for(admin), [the_void.operation_id])

    [event] = item.events
    with CaptureQueriesContext(connection) as queries:
        assert event.voids_event_id == out
        assert event.voids_event is not None and event.voids_event.action == "out"
        assert event.reason is not None and event.reason.code == "void_duplicate_entry"
    assert len(queries) == 0


# --------------------------------------------------------------- AC3, F3: flags
def a_flag_probe(batch: int, behind: timedelta) -> Event:
    """An unsaved Out, saved `behind` after the work it records."""
    recorded = timezone.now()
    return Event(pk=10**9, action="out", batch_id=batch, recorded_at=recorded,
                 occurred_at=recorded - behind)  # fmt: skip


def test_ac3_entered_late_is_more_than_24_hours_not_24_hours(stock: int) -> None:
    on_the_hour = a_flag_probe(stock, timedelta(hours=24))
    a_minute_more = a_flag_probe(stock, timedelta(hours=24, minutes=1))

    assert ENTERED_LATE not in event_flags([on_the_hour])[on_the_hour.pk]
    assert ENTERED_LATE in event_flags([a_minute_more])[a_minute_more.pk]


def test_ac3_an_item_carries_its_flags(
    plant: int, admin: User, tech: User, supervisor: User
) -> None:
    batch = intake_into_new_batch(admin, plant, 100, occurred_at=days_ago(4, 9))
    log(admin, batch, "count", counted_qty=100, occurred_at=days_ago(1, 9))
    before_count = log(tech, batch, "loss", qty_out=5, reason_code="loss_rot",
                       occurred_at=days_ago(2, 9))  # fmt: skip
    normal = log(tech, batch, "out", qty_out=1)

    items = {
        item.operation_id: item.flags
        for item in queue_items(
            reviewer_for(supervisor), [operation_of(before_count), operation_of(normal)]
        )
    }

    assert items[operation_of(before_count)] >= {DATED_BEFORE_COUNT, ENTERED_LATE}
    assert items[operation_of(normal)] == frozenset()


def test_f3_the_page_s_items_take_the_same_queries_for_1_or_25(
    plant: int, admin: User, tech: User, supervisor: User
) -> None:
    """Flags and quantities for the page only, never a query per batch (AC3)."""
    batches = [intake_into_new_batch(admin, plant, 5) for _ in range(PAGE_SIZE)]
    ids = [operation_of(log(tech, batch, "out", qty_out=1)) for batch in batches]

    assert queries_for_items(supervisor, ids[:1]) == queries_for_items(supervisor, ids)


# ------------------------------------------------------------ AC4: the filters
def last_sunday_and_monday() -> tuple[datetime, datetime]:
    """23:30 on the latest Sunday before today, and the Monday 00:00 after it,
    both in Bangkok and both inside the 7-day entry window."""
    today = timezone.now().astimezone(BANGKOK).date()
    sunday = today - timedelta(days=(today.isoweekday() % 7) or 7)
    return (
        datetime.combine(sunday, time(23, 30), tzinfo=BANGKOK),
        datetime.combine(sunday + timedelta(days=1), time(0), tzinfo=BANGKOK),
    )


def monday_of(moment: datetime) -> date:
    day = moment.astimezone(BANGKOK).date()
    return day - timedelta(days=day.isoweekday() - 1)


def test_f12_a_sunday_23_30_entry_is_in_its_own_week_and_monday_00_00_in_the_next(
    stock: int, tech: User, supervisor: User
) -> None:
    sunday, monday = last_sunday_and_monday()
    late_sunday = operation_of(log(tech, stock, "out", qty_out=1, occurred_at=sunday))
    early_monday = operation_of(log(tech, stock, "out", qty_out=1, occurred_at=monday))

    assert operations(supervisor, week=monday_of(sunday)) == [late_sunday]
    assert operations(supervisor, week=monday_of(monday)) == [early_monday]


def test_f14_the_person_filter_is_who_did_the_work(
    stock: int,
    tech: User,
    other_tech: User,
    supervisor: User,
    other_supervisor: User,
    admin: User,
) -> None:
    by_tech = operation_of(log(tech, stock, "out", qty_out=1))
    by_other = operation_of(log(other_tech, stock, "out", qty_out=1))
    saved_for_tech = operation_of(
        log(other_supervisor, stock, "out", qty_out=1, staff_id=tech.pk)
    )

    assert operations(supervisor, staff_id=tech.pk) == [by_tech]
    assert operations(supervisor, staff_id=other_tech.pk) == [by_other]
    assert operations(admin, staff_id=tech.pk) == [by_tech, saved_for_tech]


def test_f14_a_filter_never_widens_the_scope(
    stock: int, supervisor: User, other_supervisor: User
) -> None:
    """A Supervisor filtering on another Supervisor gets nothing (AC4)."""
    theirs = log(other_supervisor, stock, "out", qty_out=1)

    assert operations(supervisor, staff_id=other_supervisor.pk) == []
    assert operations(supervisor, batch_id=stock) == []
    assert operation_of(theirs) not in operations(
        supervisor, week=monday_of(timezone.now())
    )


def test_f15_the_batch_filter_is_the_events_on_that_batch(
    plant: int, admin: User, tech: User, supervisor: User
) -> None:
    """A Split shows on its parent's and its child's; it is the whole item."""
    parent = new_lab_batch(admin, plant, 10)
    other = new_lab_batch(admin, plant, 10)
    the_split = split(uuid.uuid4(), tech, parent, 2, "too crowded")
    [child] = the_split.batch_ids
    on_other = operation_of(log(tech, other, "out", qty_out=1))

    assert operations(supervisor, batch_id=parent) == [the_split.operation_id]
    assert operations(supervisor, batch_id=child) == [the_split.operation_id]
    assert operations(supervisor, batch_id=other) == [on_other]
    [item] = queue_items(reviewer_for(supervisor), [the_split.operation_id])
    assert len(item.event_ids) == 2


def test_ac4_the_filters_combine(
    plant: int, admin: User, tech: User, other_tech: User, supervisor: User
) -> None:
    one = intake_into_new_batch(admin, plant, 50, occurred_at=days_ago(7, 0))
    two = intake_into_new_batch(admin, plant, 50, occurred_at=days_ago(7, 0))
    week_ago = days_ago(7, 12)
    wanted = operation_of(log(tech, one, "out", qty_out=1, occurred_at=week_ago))
    log(tech, one, "out", qty_out=1)  # today: another week
    log(other_tech, one, "out", qty_out=1, occurred_at=week_ago)  # another person
    log(tech, two, "out", qty_out=1, occurred_at=week_ago)  # another batch

    found = operations(
        supervisor, week=monday_of(week_ago), staff_id=tech.pk, batch_id=one
    )

    assert found == [wanted]


# ---------------------------------------------------- AC13, F21: Supervisor fixes
def test_ac13_a_supervisor_s_correction_waits_for_the_owner_only(
    stock: int, tech: User, supervisor: User, other_supervisor: User, admin: User
) -> None:
    out = log(tech, stock, "out", qty_out=3)
    assert operation_of(out) in operations(supervisor)

    fix = correct(supervisor, out, "correction_wrong_quantity", qty_out=2)

    assert operation_of(out) not in operations(supervisor)
    assert EventReview.objects.filter(event_id=out, reviewer=supervisor).exists()
    assert fix.operation_id in operations(admin)
    assert fix.operation_id not in operations(supervisor)
    assert fix.operation_id not in operations(other_supervisor)


# ------------------------------------------------------ F22: the reviewer's count
@pytest.mark.parametrize("who", ["admin", "supervisor"])
def test_f22_the_count_is_the_reviewer_s_own_queue(
    mixed: dict[str, int], who: str, request: pytest.FixtureRequest
) -> None:
    person = request.getfixturevalue(who)
    assert waiting_count(person) == len(operations(person))


def test_f22_the_count_is_items_not_events(
    plant: int, admin: User, tech: User, supervisor: User
) -> None:
    lab = new_lab_batch(admin, plant, 10)
    save(tech, *subculture_entries(lab, plant))  # four events, one item

    assert waiting_count(supervisor) == 1
