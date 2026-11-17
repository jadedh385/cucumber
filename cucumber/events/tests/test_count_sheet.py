"""U1.7 AC1–AC14, AC16, design §4.1, §6, §9: the Collection count sheet.

The plant is PHL007, a Collection plant: its Lab batch `PHL007 · B001`
holds 24 vessels at P2, its Nursery batch `PHL007 · B002` 40 vessels at A1.
A Portfolio plant's batches are never on the sheet.

Contracts fixed here (where §4 left them open): `CountSheet` and `SheetRow`
as §4.1; `count_sheet(operation_id, recorded_by, sheet)`; a row refusal is
a `Refused` whose `field` is `count-<batch id>` and whose message starts
with the batch's name; a voided batch keeps the rule `batch_not_open` but
its words say voided, not closed; `last_count_at` in `events/projection.py`;
`needs_medium` in `references/reading.py`.

Overdue is tested by asking for the sheet on a later "today": backdating
stops at 7 days, so a Count a month old can't be written.

Red until G3: `events/counts.py`, `last_count_at` and `needs_medium` are
stubs and the new words don't exist.
"""

import uuid
from collections.abc import Collection
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.test.utils import CaptureQueriesContext

from cucumber.batches.models import Batch
from cucumber.batches.pages import name_of, name_with_plant
from cucumber.batches.services import START_QTY_MAX
from cucumber.batches.tests.conftest import started
from cucumber.core.dates import bangkok_today
from cucumber.core.refusals import MESSAGES, Refused
from cucumber.core.tests.rows import as_system, make_batch, update
from cucumber.core.tests.stock import (
    BANGKOK,
    days_ago,
    live_count,
    log,
    not_allowed,
    refused,
)
from cucumber.events.counts import (
    MAX_SHEET_ROWS,
    CountSheet,
    SheetRow,
    count_sheet,
    due_on,
    overdue_count,
    sheet_rows,
)
from cucumber.events.entries import LogEntry, log_entry
from cucumber.events.models import Event, Operation
from cucumber.events.projection import Effective, last_count_at
from cucumber.events.services import close, correct, void
from cucumber.events.tests.test_subculture_services import everything, quarantined
from cucumber.plants.tests.conftest import plant_in
from cucumber.references.reading import needs_medium

pytestmark = pytest.mark.django_db

VOID_REASON = "void_wrong_batch"
DATE_REASON = "correction_wrong_date"

NEW_WORDS = {
    "count_sheet_empty": "Type at least one count.",
    "count_sheet_too_long": "A count sheet holds at most 300 batches.",
    "count_before_start": "The batch was started after this date or time.",
    "batch_needs_medium": "A new batch in the Lab before P4 needs a medium.",
    "batch_blank_stage_collection_only": (
        "Only a Collection plant's batch at the Nursery may have no stage."
        " Choose a stage."
    ),
}


# ------------------------------------------------------------------ helpers
class RefreshFailed(Exception):
    """A forced failure no real code raises (not `RuntimeError`: the G2 stubs'
    `NotImplementedError` is one)."""


def run_sheet(
    by: User,
    counts: dict[int, int],
    operation_id: uuid.UUID | None = None,
    **values: Any,
) -> uuid.UUID:
    operation_id = operation_id or uuid.uuid4()
    count_sheet(operation_id, by, CountSheet(counts, **values))
    return operation_id


def refused_sheet(by: User, counts: dict[int, int], rule: str, **v: Any) -> Refused:
    """The sheet is refused by `rule` and nothing at all is written."""
    before = everything()
    with pytest.raises(Refused) as caught:
        run_sheet(by, counts, **v)
    assert caught.value.rule == rule, f"expected {rule!r}, refused by {caught.value}"
    assert everything() == before
    return caught.value


def in_row(refusal: Refused, batch: int) -> None:
    """The refusal sits under the batch's row and names it (F4)."""
    assert getattr(refusal, "field", None) == f"count-{batch}"
    assert refusal.message.startswith(f"{name_with_plant(batch_with(batch))}: ")


def batch_with(batch: int) -> Batch:
    return Batch.objects.select_related("plant").get(pk=batch)


def row_of(batch: int, today: date | None = None) -> SheetRow:
    [row] = [r for r in sheet_rows(today or bangkok_today()) if r.batch.pk == batch]
    return row


def listed(today: date | None = None) -> list[int]:
    return [row.batch.pk for row in sheet_rows(today or bangkok_today())]


def bangkok_date(moment: datetime) -> date:
    return moment.astimezone(BANGKOK).date()


def counts_of(operation_id: uuid.UUID) -> dict[int, int | None]:
    return dict(
        Event.objects.filter(operation_id=operation_id).values_list(
            "batch_id", "counted_qty"
        )
    )


@pytest.fixture
def collection(user: int) -> int:
    """PHL007, a Collection plant."""
    return plant_in("collection", user, sku="PHL007")


@pytest.fixture
def lab(tech: User, collection: int) -> int:
    """PHL007 · B001: 24 vessels, Lab at P2."""
    return started(tech, collection, qty=24)


@pytest.fixture
def nursery(tech: User, collection: int, lab: int) -> int:
    """PHL007 · B002: 40 vessels, Nursery at A1."""
    return started(tech, collection, location_code="nursery", stage_code="A1", qty=40)


@pytest.fixture
def portfolio(user: int) -> int:
    return plant_in("portfolio", user, sku="PHL004", full_name="Birkin")


# ------------------------------------------------------------------ words
@pytest.mark.parametrize(("rule", "words"), NEW_WORDS.items())
def test_s6_the_new_rules_have_their_words(rule: str, words: str) -> None:
    assert MESSAGES[rule] == words


def test_f12_the_old_transfer_medium_rule_name_is_gone() -> None:
    assert "transfer_needs_medium" not in MESSAGES


def test_f5_the_sheet_holds_at_most_300_rows() -> None:
    assert MAX_SHEET_ROWS == 300


# ------------------------------------------------------------- due_on (F2)
@pytest.mark.parametrize(
    ("counted", "due"),
    [
        (date(2026, 10, 10), date(2026, 11, 10)),
        (date(2026, 3, 30), date(2026, 4, 30)),
        (date(2026, 10, 31), date(2026, 11, 30)),
        (date(2026, 8, 31), date(2026, 9, 30)),
        (date(2026, 1, 31), date(2026, 2, 28)),
        (date(2028, 1, 31), date(2028, 2, 29)),  # a leap year
        (date(2026, 12, 15), date(2027, 1, 15)),  # the year turns
        (date(2026, 12, 31), date(2027, 1, 31)),
    ],
    ids=str,
)
def test_f2_due_is_one_calendar_month_later_clamped_to_the_months_end(
    counted: date, due: date
) -> None:
    assert due_on(counted) == due


# -------------------------------------------------------- last_count_at (F1)
def at(day: int, hour: int = 9) -> datetime:
    return datetime(2026, 11, day, hour, tzinfo=UTC)


def effective(id: int, action: str, when: datetime, **values: Any) -> Effective:
    return Effective(id=id, action=action, occurred_at=when, **values)


def test_f1_never_counted_has_no_last_count() -> None:
    events = [effective(1, "intake", at(1), qty_in=10), effective(2, "out", at(2))]

    assert last_count_at(events) is None


def test_f1_the_last_count_is_the_latest_by_date_not_by_id() -> None:
    events = [
        effective(1, "intake", at(1), qty_in=10),
        effective(2, "count", at(5), counted_qty=9),
        effective(3, "count", at(3), counted_qty=8),  # backdated, written later
        effective(4, "out", at(6), qty_out=1),
    ]

    assert last_count_at(events) == at(5)


# --------------------------------------------------------- the rows (AC1)
def test_ac1_open_collection_batches_are_listed_at_both_places(
    lab: int, nursery: int
) -> None:
    rows = sheet_rows(bangkok_today())

    assert [row.batch.pk for row in rows] == [lab, nursery]  # Lab, then Nursery
    first = rows[0]
    assert (first.batch.location_id, first.batch.stage_id) == ("lab", "P2")
    assert (first.batch.count_unit, first.batch.live_count) == ("vessel", 24)
    assert name_of(first.batch) == "PHL007 · B001"
    assert first.last_counted is None
    assert first.is_overdue is False


def test_ac1_a_portfolio_plants_batch_is_not_listed(
    tech: User, lab: int, portfolio: int
) -> None:
    started(tech, portfolio)

    assert listed() == [lab]


@pytest.mark.parametrize("status", ["candidate", "retired", "voided"])
def test_ac1_a_plant_not_in_collection_is_not_listed(
    user: int, lab: int, status: str
) -> None:
    other = plant_in(status, user, full_name="Brasil")
    make_batch(other, user)  # straight into the table

    assert listed() == [lab]


def test_ac1_a_closed_or_voided_batch_is_not_listed(
    tech: User, collection: int, lab: int
) -> None:
    emptied = started(tech, collection, qty=3)
    log(tech, emptied, "count", counted_qty=0)
    close(uuid.uuid4(), tech, emptied)
    voided = started(tech, collection, qty=3)
    void(tech, Event.objects.get(batch_id=voided).pk, VOID_REASON)

    assert listed() == [lab]


def test_queries_the_sheet_reads_two_queries_for_one_or_many_batches(
    tech: User, collection: int, lab: int
) -> None:
    with CaptureQueriesContext(connection) as one:
        sheet_rows(bangkok_today())
    for _ in range(20):
        started(tech, collection, qty=2)

    with CaptureQueriesContext(connection) as many:
        rows = sheet_rows(bangkok_today())

    assert len(rows) == 21
    assert len(one.captured_queries) == len(many.captured_queries) == 2


# ------------------------------------------------------- overdue (AC2, F2)
def test_ac2_a_count_today_is_due_a_month_later_and_overdue_the_day_after(
    tech: User, lab: int
) -> None:
    run_sheet(tech, {lab: 24})
    today = bangkok_today()
    due = due_on(today)

    assert row_of(lab).last_counted == today
    assert row_of(lab).due == due
    assert row_of(lab, due).is_overdue is False
    assert row_of(lab, due + timedelta(days=1)).is_overdue is True


def test_ac2_never_counted_is_due_from_the_first_entrys_date(
    tech: User, collection: int
) -> None:
    started_on = days_ago(3, 10)
    batch = started(tech, collection, occurred_at=started_on)

    row = row_of(batch)

    assert row.last_counted is None
    assert row.due == due_on(bangkok_date(started_on))
    assert row_of(batch, row.due + timedelta(days=1)).is_overdue is True


def test_f2_a_count_late_at_night_utc_counts_on_the_bangkok_date(
    tech: User, collection: int
) -> None:
    """06:00 in Bangkok is 23:00 UTC the day before."""
    batch = started(tech, collection, occurred_at=days_ago(3, 9))
    counted = days_ago(2, 6)
    assert counted.astimezone(UTC).date() < bangkok_date(counted)

    run_sheet(tech, {batch: 24}, occurred_at=counted)

    assert row_of(batch).last_counted == bangkok_date(counted)
    assert row_of(batch).due == due_on(bangkok_date(counted))


def test_ac2_overdue_rows_come_first_within_their_place(
    tech: User, collection: int
) -> None:
    fresh = started(tech, collection, occurred_at=days_ago(3, 9))
    stale = started(tech, collection, occurred_at=days_ago(3, 9))
    nursery = started(
        tech,
        collection,
        location_code="nursery",
        stage_code="A1",
        qty=5,
        occurred_at=days_ago(3, 9),
    )
    run_sheet(tech, {fresh: 12})
    later = due_on(bangkok_date(days_ago(3, 9))) + timedelta(days=1)

    rows = sheet_rows(later)

    assert [row.batch.pk for row in rows] == [stale, fresh, nursery]
    assert [row.is_overdue for row in rows] == [True, False, True]
    assert overdue_count(later) == 2


def test_ac16_the_overdue_count_is_the_sheets(
    tech: User, lab: int, nursery: int
) -> None:
    today = bangkok_today()

    assert overdue_count(today) == 0
    assert overdue_count(due_on(today) + timedelta(days=1)) == 2


# ------------------------------------------------- the last Count (AC3)
def test_ac3_a_voided_count_is_not_the_last_one(tech: User, collection: int) -> None:
    batch = started(tech, collection, occurred_at=days_ago(4, 9))
    log(tech, batch, "count", counted_qty=12, occurred_at=days_ago(2, 9))
    later = log(tech, batch, "count", counted_qty=11, occurred_at=days_ago(1, 9))

    void(tech, later, VOID_REASON)

    assert row_of(batch).last_counted == bangkok_date(days_ago(2, 9))


def test_ac3_a_corrected_count_date_moves_the_last_count(
    tech: User, supervisor: User, collection: int
) -> None:
    batch = started(tech, collection, occurred_at=days_ago(4, 9))
    counted = log(tech, batch, "count", counted_qty=12, occurred_at=days_ago(3, 9))

    correct(supervisor, counted, DATE_REASON, occurred_at=days_ago(1, 9))

    assert row_of(batch).last_counted == bangkok_date(days_ago(1, 9))


# ---------------------------------------------------------- quarantine (AC4)
def test_ac4_a_quarantined_batch_is_listed_marked_and_counted(
    tech: User, lab: int
) -> None:
    held_back = quarantined(tech, lab, qty=2)

    row = row_of(held_back)
    run_sheet(tech, {held_back: 1})

    assert row.batch.quarantined is True
    assert live_count(held_back) == 1


# -------------------------------------------------------------- saving (AC5, AC7)
def test_ac7_one_operation_one_count_per_typed_batch(
    tech: User, lab: int, nursery: int
) -> None:
    operation_id = run_sheet(tech, {lab: 20, nursery: 41})

    assert Operation.objects.filter(pk=operation_id).count() == 1
    assert counts_of(operation_id) == {lab: 20, nursery: 41}
    events = Event.objects.filter(operation_id=operation_id)
    assert {e.action for e in events} == {"count"}
    assert {e.recorded_by_id for e in events} == {tech.pk}
    assert {e.qty_out for e in events} == {0}
    assert (live_count(lab), live_count(nursery)) == (20, 41)


def test_ac5_a_blank_row_writes_nothing(tech: User, lab: int, nursery: int) -> None:
    operation_id = run_sheet(tech, {lab: 20})

    assert counts_of(operation_id) == {lab: 20}
    assert not Event.objects.filter(batch_id=nursery, action="count").exists()
    assert live_count(nursery) == 40


def test_ac5_an_all_blank_sheet_is_refused(tech: User, lab: int) -> None:
    refused_sheet(tech, {}, "count_sheet_empty")


def test_ac7_a_number_equal_to_the_apps_is_still_a_count_and_resets_overdue(
    tech: User, collection: int
) -> None:
    batch = started(tech, collection, qty=12, occurred_at=days_ago(3, 9))

    run_sheet(tech, {batch: 12})

    assert Event.objects.filter(batch_id=batch, action="count").count() == 1
    assert row_of(batch).last_counted == bangkok_today()


def test_ac7_a_sheet_backdated_before_a_later_count_leaves_the_last_count(
    tech: User, collection: int
) -> None:
    """Review D-L3: only the latest Count by date resets overdue."""
    batch = started(tech, collection, qty=12, occurred_at=days_ago(4, 9))
    log(tech, batch, "count", counted_qty=12, occurred_at=days_ago(1, 9))

    run_sheet(tech, {batch: 10}, occurred_at=days_ago(2, 12))

    assert row_of(batch).last_counted == bangkok_date(days_ago(1, 9))
    assert live_count(batch) == 12  # the later Count still wins


def test_ac7_a_backdated_count_is_followed_by_the_later_events(
    tech: User, collection: int
) -> None:
    batch = started(tech, collection, qty=20, occurred_at=days_ago(3, 9))
    log(tech, batch, "out", qty_out=5, occurred_at=days_ago(1, 9))

    run_sheet(tech, {batch: 18}, occurred_at=days_ago(2, 12))

    assert live_count(batch) == 13


def test_ac10_a_count_of_zero_saves_and_leaves_the_batch_open(
    tech: User, lab: int
) -> None:
    run_sheet(tech, {lab: 0})

    batch = Batch.objects.get(pk=lab)
    assert (batch.live_count, batch.status) == (0, "open")


# ------------------------------------------------ a count before the start (F15)
def test_f15_a_count_dated_before_the_batchs_first_entry_is_refused_by_name(
    tech: User, collection: int
) -> None:
    batch = started(tech, collection, occurred_at=days_ago(2, 9))

    refusal = refused_sheet(
        tech, {batch: 5}, "count_before_start", occurred_at=days_ago(3, 12)
    )

    in_row(refusal, batch)


def test_f15_started_yesterday_afternoon_and_counted_yesterday_is_refused(
    tech: User, collection: int
) -> None:
    """A picked past day is stored as noon in Bangkok: before a 15:00 start."""
    batch = started(tech, collection, occurred_at=days_ago(1, 15))

    refusal = refused_sheet(
        tech, {batch: 5}, "count_before_start", occurred_at=days_ago(1, 12)
    )

    in_row(refusal, batch)


def test_f15_the_one_batch_count_page_refuses_it_too(
    tech: User, collection: int
) -> None:
    batch = started(tech, collection, occurred_at=days_ago(1, 15))
    entry = LogEntry("count", 5, occurred_at=days_ago(1, 12))

    with refused("count_before_start"):
        log_entry(uuid.uuid4(), tech, batch, entry)


def test_g4_a_correction_moving_a_count_before_the_start_is_refused(
    tech: User, supervisor: User, collection: int
) -> None:
    batch = started(tech, collection, occurred_at=days_ago(4, 9))
    counted = log(tech, batch, "count", counted_qty=12, occurred_at=days_ago(2, 9))

    with refused("count_before_start"):
        correct(supervisor, counted, DATE_REASON, occurred_at=days_ago(6, 9))

    assert row_of(batch).last_counted == bangkok_date(days_ago(2, 9))


def test_g4_a_correction_moving_the_start_after_a_count_is_refused(
    tech: User, supervisor: User, collection: int
) -> None:
    batch = started(tech, collection, occurred_at=days_ago(4, 9))
    log(tech, batch, "count", counted_qty=12, occurred_at=days_ago(3, 9))
    first = Event.objects.filter(batch_id=batch).order_by("id").first()
    assert first is not None

    with refused("count_before_start"):
        correct(supervisor, first.pk, DATE_REASON, occurred_at=days_ago(1, 9))


def test_g4_a_correction_keeping_the_order_is_accepted(
    tech: User, supervisor: User, collection: int
) -> None:
    batch = started(tech, collection, occurred_at=days_ago(6, 9))
    counted = log(tech, batch, "count", counted_qty=12, occurred_at=days_ago(2, 9))

    correct(supervisor, counted, DATE_REASON, occurred_at=days_ago(4, 9))

    assert row_of(batch).last_counted == bangkok_date(days_ago(4, 9))


def test_f15_a_backdated_count_taking_a_later_out_below_zero_names_its_batch(
    tech: User, collection: int
) -> None:
    batch = started(tech, collection, qty=20, occurred_at=days_ago(3, 9))
    log(tech, batch, "out", qty_out=15, occurred_at=days_ago(1, 9))

    refusal = refused_sheet(
        tech, {batch: 10}, "batch_count_not_negative", occurred_at=days_ago(2, 12)
    )

    in_row(refusal, batch)


# ---------------------------------------------------------- bad numbers (AC8)
@pytest.mark.parametrize("qty", [-1, START_QTY_MAX + 1])
def test_ac8_a_number_out_of_range_is_refused_naming_the_batch(
    tech: User, lab: int, nursery: int, qty: int
) -> None:
    refusal = refused_sheet(tech, {lab: 20, nursery: qty}, "log_qty_range")

    in_row(refusal, nursery)


# ------------------------------------------- changed since the page (AC9, F5, F6)
def test_ac9_a_batch_closed_since_the_page_loaded_is_refused_by_name(
    tech: User, lab: int, nursery: int
) -> None:
    log(tech, nursery, "count", counted_qty=0)
    close(uuid.uuid4(), tech, nursery)

    refusal = refused_sheet(tech, {lab: 20, nursery: 3}, "batch_not_open")

    in_row(refusal, nursery)


def test_ac9_a_voided_batch_is_refused_in_voided_words(
    tech: User, lab: int, nursery: int
) -> None:
    """Review A-S3: not the "closed" words of `batch_not_open`."""
    void(tech, Event.objects.get(batch_id=nursery).pk, VOID_REASON)

    refusal = refused_sheet(tech, {lab: 20, nursery: 3}, "batch_not_open")

    in_row(refusal, nursery)
    assert "voided" in refusal.message
    assert "closed" not in refusal.message


def test_f5_a_batch_whose_plant_left_collection_is_still_counted(
    tech: User, collection: int, lab: int
) -> None:
    with as_system():
        update("plants", collection, {"status": "portfolio"})  # it has an SKU

    operation_id = run_sheet(tech, {lab: 20})

    assert counts_of(operation_id) == {lab: 20}


def test_f6_an_unknown_batch_is_refused_on_top(tech: User, lab: int) -> None:
    refusal = refused_sheet(tech, {lab: 20, lab + 1000: 3}, "batch_not_found")

    assert getattr(refusal, "field", None) is None


def test_f6_another_open_batch_is_simply_counted(
    tech: User, lab: int, portfolio: int
) -> None:
    """Not on the sheet, but a Count the Tech may log on its own page anyway."""
    other = started(tech, portfolio)

    operation_id = run_sheet(tech, {other: 7})

    assert counts_of(operation_id) == {other: 7}


def test_f5_more_than_300_rows_is_refused_before_any_lock(tech: User) -> None:
    rows = {pk: 1 for pk in range(1, MAX_SHEET_ROWS + 2)}

    refused_sheet(tech, rows, "count_sheet_too_long")


def test_f5_300_rows_pass_the_row_limit(tech: User) -> None:
    """None of these ids exists: the next rule speaks, not the limit."""
    rows = {pk: 1 for pk in range(1, MAX_SHEET_ROWS + 1)}

    refused_sheet(tech, rows, "batch_not_found")


def test_f4_the_first_refusal_is_the_lowest_id(
    tech: User, lab: int, nursery: int
) -> None:
    for batch in (lab, nursery):
        log(tech, batch, "count", counted_qty=0)
        close(uuid.uuid4(), tech, batch)

    refusal = refused_sheet(tech, {nursery: 1, lab: 1}, "batch_not_open")

    in_row(refusal, min(lab, nursery))


# ------------------------------------------------- all or none (AC7, Q4 a)
def test_q4_a_refusal_on_the_last_row_writes_nothing(
    tech: User, collection: int, lab: int, nursery: int
) -> None:
    last = started(tech, collection, qty=4)
    log(tech, last, "count", counted_qty=0)
    close(uuid.uuid4(), tech, last)
    assert lab < nursery < last

    refused_sheet(tech, {lab: 20, nursery: 41, last: 1}, "batch_not_open")

    assert (live_count(lab), live_count(nursery)) == (24, 40)


def test_q4_a_failure_while_refreshing_writes_nothing(
    tech: User, lab: int, nursery: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*args: object, **kwargs: object) -> None:
        raise RefreshFailed

    monkeypatch.setattr("cucumber.events.services.refresh_all", broken)
    before = everything()

    with pytest.raises(RefreshFailed):
        run_sheet(tech, {lab: 20, nursery: 41})

    assert everything() == before


# ------------------------------------------------- resend, Done by, roles
def test_ac12_a_double_tap_saves_once(tech: User, lab: int, nursery: int) -> None:
    operation_id = uuid.uuid4()
    sheet = CountSheet({lab: 20, nursery: 41})

    first = count_sheet(operation_id, tech, sheet)
    again = count_sheet(operation_id, tech, sheet)

    assert again.already_saved
    assert again.event_ids == first.event_ids
    assert Event.objects.filter(action="count").count() == 2


def test_ac13_a_supervisor_saves_a_sheet_for_a_tech(
    tech: User, supervisor: User, lab: int, nursery: int
) -> None:
    operation_id = run_sheet(supervisor, {lab: 20, nursery: 41}, staff_id=tech.pk)

    events = Event.objects.filter(operation_id=operation_id)
    assert {e.staff_id for e in events} == {tech.pk}
    assert {e.recorded_by_id for e in events} == {supervisor.pk}


def test_ac13_a_tech_may_not_save_for_someone_else(
    tech: User, other_tech: User, lab: int
) -> None:
    refused_sheet(tech, {lab: 20}, "staff_must_be_you", staff_id=other_tech.pk)


@pytest.mark.parametrize("person", ["read_only", "no_role"])
def test_ac14_read_only_and_no_role_may_not_save_a_sheet(
    person: str, lab: int, request: pytest.FixtureRequest
) -> None:
    before = everything()

    with not_allowed():
        run_sheet(request.getfixturevalue(person), {lab: 20})

    assert everything() == before


# ------------------------------------------- locks and queries (F3, D-M1)
def test_f3_plants_then_every_batch_in_one_ascending_call(
    tech: User, user: int, collection: int, lab: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = plant_in("collection", user, sku="PHL009", full_name="Brasil")
    theirs = started(tech, other, qty=3)
    calls: list[tuple[str, list[int]]] = []

    def recording(kind: str, real: Any) -> Any:
        def wrapped(ids: Collection[int]) -> object:
            calls.append((kind, sorted(ids)))
            return real(ids)

        return wrapped

    from cucumber.events.writing import lock_batches
    from cucumber.ids.issuing import lock_plants

    for kind, real in (("plants", lock_plants), ("batches", lock_batches)):
        monkeypatch.setattr(
            f"cucumber.events.counts.lock_{kind}", recording(kind, real), raising=False
        )

    run_sheet(tech, {theirs: 2, lab: 20})

    assert calls == [
        ("plants", sorted([collection, other])),
        ("batches", sorted([lab, theirs])),
    ]


def test_d_m1_no_read_per_row_under_the_locks(tech: User, collection: int) -> None:
    """Each extra row costs its insert and its refresh (a read and an update),
    nothing more: no `checked()` walk per batch (review D-M1)."""
    batches = [started(tech, collection, qty=5) for _ in range(11)]
    extra_rows = 10

    with CaptureQueriesContext(connection) as one:
        run_sheet(tech, {batches[0]: 4})
    with CaptureQueriesContext(connection) as eleven:
        run_sheet(tech, dict.fromkeys(batches, 3))

    grown = len(eleven.captured_queries) - len(one.captured_queries)
    assert grown <= 3 * extra_rows


# --------------------------------------------- the Start page's medium (F11)
@pytest.mark.parametrize(
    ("location", "stage", "needed"),
    [
        ("lab", "P1", True),
        ("lab", "P2", True),
        ("lab", "P4", False),
        ("lab", "S0", False),  # a seed lot (F11, A-N1)
        ("lab", None, False),
        ("nursery", "P1", False),
        ("nursery", None, False),
    ],
)
def test_f11_a_new_batch_needs_a_medium_in_the_lab_before_p4(
    location: str, stage: str | None, needed: bool
) -> None:
    assert needs_medium(location, stage) is needed
