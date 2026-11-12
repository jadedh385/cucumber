"""U1.4a AC1–AC6, AC8, AC9, AC12, AC18, design §4, §6: one logged event.

`check_log` holds the rules and writes nothing; `log_entry` saves through
`save_operation`. "Only N left" is judged at the entry's own date (review 1),
and `refresh`'s `batch_count_not_negative` stays the backstop for a later
point going below 0.

The seeded rows come from `references 0012` (design §3.2, §11 Q1):
`contamination_fungal`, `out_given_away`, and the channels `shopify`, `line`,
`walk_in`, `other`.

Red until G3: `check_log` and `log_entry` are stubs, `sale` is no action yet,
and the reason lists and channels aren't seeded.
"""

import uuid
from datetime import timedelta

import pytest
from django.contrib.auth.models import User
from django.utils import timezone

from cucumber.batches.services import START_QTY_MAX
from cucumber.batches.tests.conftest import (
    NOT_WORKERS,
    VOID_REASON,
    WORKERS,
    batch_of,
    refusal_of,
    written,
)
from cucumber.core.tests.rows import as_system, update
from cucumber.core.tests.stock import (
    days_ago,
    intake_into_new_batch,
    live_count,
    log,
    not_allowed,
    refused,
)
from cucumber.events.entries import LogEntry, Outcome, check_log, log_entry
from cucumber.events.models import Event
from cucumber.events.projection import count_differences
from cucumber.events.reviews import DATED_BEFORE_COUNT, review_queue
from cucumber.events.services import Saved, close, correct, split, void
from cucumber.references.tests.support import ARCHIVE_REASON

pytestmark = pytest.mark.django_db

SALE = "sale"
FUNGAL = "contamination_fungal"
GIVEN_AWAY = "out_given_away"
ROT = "loss_rot"
SHOPIFY = "shopify"
ORDER = "SO-1042"

# Each taking-out action, with what it needs beside the quantity.
TAKING_OUT = {
    "contamination": {"reason_code": FUNGAL},
    "out": {"reason_code": GIVEN_AWAY},
    "loss": {"reason_code": ROT},
    SALE: {"sale_channel": SHOPIFY, "order_id": ORDER},
}
REASONED = ["contamination", "out", "loss"]


def an_entry(action: str, qty: int, **overrides: object) -> LogEntry:
    """A valid entry: a Count of `qty`, or `qty` taken out with what it needs."""
    values = {**TAKING_OUT.get(action, {}), **overrides}
    return LogEntry(action, qty, **values)  # type: ignore[arg-type]


def logged(by: User, batch: int, entry: LogEntry) -> Saved:
    return log_entry(uuid.uuid4(), by, batch, entry)


def the_event(saved: Saved) -> Event:
    [event] = saved.event_ids
    return Event.objects.get(pk=event)


def switch_off(table: str, code: str) -> None:
    with as_system(ARCHIVE_REASON):
        update(table, code, {"active": False}, "code")


@pytest.fixture
def ten(tech: User, plant: int) -> int:
    """An open Nursery batch of 10 plants, taken in now."""
    return intake_into_new_batch(tech, plant, 10)


@pytest.fixture
def ten_three_days_ago(tech: User, plant: int) -> int:
    """10 plants taken in three Bangkok days ago, so entries can be backdated."""
    return intake_into_new_batch(tech, plant, 10, occurred_at=days_ago(3, 9))


# ------------------------------------------------------------- Count (AC1)
def test_ac1_a_count_sets_the_live_count(tech: User, ten: int) -> None:
    event = the_event(logged(tech, ten, an_entry("count", 8)))

    assert live_count(ten) == 8
    assert (event.action, event.counted_qty, event.qty_in, event.qty_out) == (
        "count",
        8,
        0,
        0,
    )


def test_ac1_the_difference_is_worked_out_not_stored(tech: User, ten: int) -> None:
    event = the_event(logged(tech, ten, an_entry("count", 8)))

    differences = count_differences(Event.objects.effective_events(ten))

    assert differences[event.pk] == -2
    assert not hasattr(event, "difference")


def test_ac1_a_count_of_zero_is_allowed(tech: User, ten: int) -> None:
    logged(tech, ten, an_entry("count", 0))

    assert live_count(ten) == 0


def test_ac12_a_backdated_count_reorders_and_is_flagged(
    tech: User, admin: User, ten_three_days_ago: int
) -> None:
    batch = ten_three_days_ago
    logged(tech, batch, an_entry("count", 8))  # now
    earlier = the_event(
        logged(tech, batch, an_entry("count", 6, occurred_at=days_ago(1, 9)))
    )

    flags = {item.event_ids: item.flags for item in review_queue(admin)}

    assert live_count(batch) == 8  # the count dated last still wins
    assert DATED_BEFORE_COUNT in flags[(earlier.pk,)]


# ------------------------------------------------- taking out (AC2, AC3, AC8)
@pytest.mark.parametrize("action", list(TAKING_OUT))
def test_ac2_each_taking_out_action_takes_its_units(
    tech: User, ten: int, action: str
) -> None:
    event = the_event(logged(tech, ten, an_entry(action, 3)))

    assert live_count(ten) == 7
    assert (event.action, event.qty_out, event.counted_qty) == (action, 3, None)


@pytest.mark.parametrize("action", REASONED)
def test_ac3_the_reason_is_kept_on_the_event(tech: User, ten: int, action: str) -> None:
    event = the_event(logged(tech, ten, an_entry(action, 1)))

    assert event.reason_id == TAKING_OUT[action]["reason_code"]


def test_ac8_a_sale_keeps_its_channel_and_order_id_and_no_reason(
    tech: User, ten: int
) -> None:
    event = the_event(logged(tech, ten, an_entry(SALE, 3)))

    assert (event.sale_channel_id, event.order_id, event.reason_id) == (
        SHOPIFY,
        ORDER,
        None,
    )


def test_ac8_the_order_id_is_tidied(tech: User, ten: int) -> None:
    event = the_event(logged(tech, ten, an_entry(SALE, 1, order_id="  SO-7  ")))

    assert event.order_id == "SO-7"


def test_ac9_one_order_may_take_from_two_batches(
    tech: User, plant: int, ten: int
) -> None:
    other = intake_into_new_batch(tech, plant, 5)

    logged(tech, ten, an_entry(SALE, 2))
    logged(tech, other, an_entry(SALE, 1))

    assert Event.objects.filter(action=SALE, **{"order_id": ORDER}).count() == 2


# ------------------------------------------------------ Only N left (AC2)
@pytest.mark.parametrize("action", list(TAKING_OUT))
def test_ac2_more_than_the_batch_holds_is_only_n_left(
    tech: User, ten: int, action: str
) -> None:
    before = written()

    refusal = refusal_of(lambda: logged(tech, ten, an_entry(action, 11)))

    assert refusal.rule == "log_more_than_left"
    assert refusal.message == "Only 10 plants left."
    assert written() == before
    assert live_count(ten) == 10


def test_ac2_every_unit_may_go(tech: User, ten: int) -> None:
    logged(tech, ten, an_entry("out", 10))

    assert live_count(ten) == 0


def test_ac2_a_backdated_out_is_judged_at_its_own_date(
    tech: User, ten_three_days_ago: int
) -> None:
    """Intake 10, Count 2 yesterday, Out 5 dated two days ago: it fits then."""
    batch = ten_three_days_ago
    logged(tech, batch, an_entry("count", 2, occurred_at=days_ago(1, 9)))

    logged(tech, batch, an_entry("out", 5, occurred_at=days_ago(2, 9)))

    assert live_count(batch) == 2  # the later Count still sets it


def test_ac2_a_backdated_out_that_breaks_a_later_point_hits_the_backstop(
    tech: User, ten_three_days_ago: int
) -> None:
    """It fits at its date (10 then), but takes the later Out's 8 below 0."""
    batch = ten_three_days_ago
    logged(tech, batch, an_entry("out", 8, occurred_at=days_ago(1, 9)))
    before = written()

    with refused("batch_count_not_negative"):
        logged(tech, batch, an_entry("out", 5, occurred_at=days_ago(2, 9)))

    assert written() == before
    assert live_count(batch) == 2


def test_ac2_check_log_refuses_too_many_and_writes_nothing(
    tech: User, ten: int
) -> None:
    before = written()

    with refused("log_more_than_left"):
        check_log(batch_of(ten), an_entry("out", 11))

    assert written() == before


def test_ac2_split_keeps_its_own_bare_number_words(tech: User, ten: int) -> None:
    """Review 9: Split's "Only N left." has no unit; the log's has (AC7)."""
    refusal = refusal_of(lambda: split(uuid.uuid4(), tech, ten, 11, "pre-order"))

    assert (refusal.rule, refusal.message) == ("split_more_than_left", "Only 10 left.")


# ------------------------------------------------- a Correction (AC10, F6)
def test_ac10_a_correction_of_a_sale_restates_its_quantity_only(
    tech: User, supervisor: User, ten: int
) -> None:
    sale = the_event(logged(tech, ten, an_entry(SALE, 3)))

    correct(supervisor, sale.pk, "correction_wrong_quantity", qty_out=5)

    assert live_count(ten) == 5
    fix = Event.objects.get(corrects_event_id=sale.pk)
    assert (fix.qty_out, fix.sale_channel_id, fix.order_id) == (5, None, None)
    assert Event.objects.get(pk=sale.pk).order_id == ORDER


def test_ac10_a_correction_that_takes_a_later_point_below_zero_is_refused(
    tech: User, supervisor: User, ten_three_days_ago: int
) -> None:
    batch = ten_three_days_ago
    sale = the_event(logged(tech, batch, an_entry(SALE, 3, occurred_at=days_ago(2, 9))))
    logged(tech, batch, an_entry("out", 7, occurred_at=days_ago(1, 9)))

    with refused("batch_count_not_negative"):
        correct(supervisor, sale.pk, "correction_wrong_quantity", qty_out=4)

    assert live_count(batch) == 0


# ----------------------------------------------------- the check's outcome
def test_s5_3_the_outcome_of_an_entry_dated_now(tech: User, ten: int) -> None:
    before = written()

    outcome = check_log(batch_of(ten), an_entry("out", 3))

    assert outcome == Outcome(before=10, after=7, live_after=7)
    assert written() == before


def test_s5_3_the_outcome_of_a_count(tech: User, ten: int) -> None:
    assert check_log(batch_of(ten), an_entry("count", 8)) == Outcome(10, 8, 8)


def test_s5_3_the_outcome_of_a_backdated_entry_before_a_later_count(
    tech: User, ten_three_days_ago: int
) -> None:
    batch = ten_three_days_ago
    logged(tech, batch, an_entry("count", 2, occurred_at=days_ago(1, 9)))

    outcome = check_log(batch_of(batch), an_entry("out", 5, occurred_at=days_ago(2, 9)))

    assert outcome == Outcome(before=10, after=5, live_after=2)


# ---------------------------------------------------------- quantity range
@pytest.mark.parametrize(
    ("action", "qty"),
    [
        ("count", -1),
        ("count", START_QTY_MAX + 1),
        *[(action, 0) for action in TAKING_OUT],
        *[(action, -1) for action in TAKING_OUT],
        ("out", START_QTY_MAX + 1),
    ],
)
def test_s6_a_quantity_out_of_range_is_refused(
    tech: User, ten: int, action: str, qty: int
) -> None:
    before = written()

    with refused("log_qty_range"):
        logged(tech, ten, an_entry(action, qty))

    assert written() == before


@pytest.mark.parametrize("action", ["subculture", "intake", "split", "close", "void"])
def test_s4_only_the_five_log_actions_are_logged(
    tech: User, ten: int, action: str
) -> None:
    """No page can send another action (the route table), so it's a coding
    error, not a refusal with words."""
    before = written()

    with pytest.raises(ValueError, match=action):
        logged(tech, ten, LogEntry(action, 1))

    assert written() == before


# ---------------------------------------------------------------- reasons (AC3)
@pytest.mark.parametrize("action", REASONED)
def test_ac3_no_reason_is_refused(tech: User, ten: int, action: str) -> None:
    before = written()

    with refused("reason_required"):
        logged(tech, ten, an_entry(action, 1, reason_code=None))

    assert written() == before


@pytest.mark.parametrize(
    ("action", "other_list"),
    [("contamination", GIVEN_AWAY), ("out", FUNGAL), ("loss", FUNGAL)],
)
def test_ac3_a_reason_from_another_list_is_refused(
    tech: User, ten: int, action: str, other_list: str
) -> None:
    with refused("reason_wrong_list"):
        logged(tech, ten, an_entry(action, 1, reason_code=other_list))


def test_ac3_a_switched_off_reason_is_refused(tech: User, ten: int) -> None:
    """Review 2: `require_reason` checks `active`; `check_reason` didn't."""
    switch_off("reasons", ROT)

    with refused("reason_wrong_list"):
        logged(tech, ten, an_entry("loss", 1))

    assert live_count(ten) == 10


# ---------------------------------------------------------------- sale (AC8)
def test_ac8_a_sale_without_a_channel_is_refused(tech: User, ten: int) -> None:
    with refused("sale_channel_required"):
        logged(tech, ten, an_entry(SALE, 1, sale_channel=None))


def test_ac8_an_unknown_channel_is_refused(tech: User, ten: int) -> None:
    with refused("list_item_unknown"):
        logged(tech, ten, an_entry(SALE, 1, sale_channel="tiktok"))


def test_ac8_a_switched_off_channel_is_refused(tech: User, ten: int) -> None:
    switch_off("sale_channels", SHOPIFY)

    with refused("list_item_inactive"):
        logged(tech, ten, an_entry(SALE, 1))


@pytest.mark.parametrize(
    ("channel", "refusal"),
    [("tiktok", "list_item_unknown"), (SHOPIFY, "list_item_inactive")],
)
def test_ac8_the_check_step_refuses_a_bad_channel_too(
    tech: User, ten: int, channel: str, refusal: str
) -> None:
    """G4 M3: `check_log` holds every rule, so it refuses what `log_entry` would."""
    switch_off("sale_channels", SHOPIFY)

    with refused(refusal):
        check_log(batch_of(ten), an_entry(SALE, 1, sale_channel=channel))


@pytest.mark.parametrize(
    "order_id",
    [None, "", "   ", "x" * 61, "SO​1042", "SO\u00001042"],
    ids=["none", "empty", "spaces", "61-characters", "hidden", "control"],
)
def test_ac8_a_bad_order_id_is_refused(
    tech: User, ten: int, order_id: str | None
) -> None:
    before = written()

    with refused("sale_order_id_valid"):
        logged(tech, ten, an_entry(SALE, 1, order_id=order_id))

    assert written() == before


def test_ac8_sixty_characters_is_allowed(tech: User, ten: int) -> None:
    event = the_event(logged(tech, ten, an_entry(SALE, 1, order_id="x" * 60)))

    assert len(event.order_id or "") == 60


# ------------------------------------------------------------------- the note
def test_s4_the_note_is_kept_tidied(tech: User, ten: int) -> None:
    event = the_event(logged(tech, ten, an_entry("out", 1, note="  for Kim  ")))

    assert event.note == "for Kim"


@pytest.mark.parametrize(
    ("note", "rule"),
    [("for​Kim", "split_note_chars"), ("x" * 501, "reason_note_too_long")],
)
def test_s4_a_bad_note_is_refused(tech: User, ten: int, note: str, rule: str) -> None:
    with refused(rule):
        logged(tech, ten, an_entry("out", 1, note=note))


# --------------------------------------------------------------- dates (AC4)
def test_ac4_a_date_in_the_future_is_refused(tech: User, ten: int) -> None:
    tomorrow = timezone.now() + timedelta(days=1)

    with refused("event_not_in_future"):
        logged(tech, ten, an_entry("count", 8, occurred_at=tomorrow))


def test_ac4_eight_days_back_is_refused(tech: User, ten: int) -> None:
    with refused("event_within_7_days"):
        logged(tech, ten, an_entry("count", 8, occurred_at=days_ago(8, 9)))


# ------------------------------------------------- not an open batch (AC5)
def test_ac5_a_closed_batch_takes_no_entry(tech: User, ten: int) -> None:
    logged(tech, ten, an_entry("out", 10))
    close(uuid.uuid4(), tech, ten)

    with refused("batch_not_open"):
        logged(tech, ten, an_entry("count", 0))


def test_ac5_a_voided_batch_takes_no_entry(tech: User, ten: int) -> None:
    void(tech, Event.objects.get(batch_id=ten).pk, VOID_REASON)

    with refused("batch_not_open"):
        logged(tech, ten, an_entry("count", 0))


def test_ac5_an_unknown_batch_is_refused(tech: User) -> None:
    with refused("batch_not_found"):
        logged(tech, 999_999, an_entry("count", 0))


# ----------------------------------------------------------- double tap (AC6)
def test_ac6_the_same_operation_saves_once(tech: User, ten: int) -> None:
    operation = uuid.uuid4()

    first = log_entry(operation, tech, ten, an_entry("out", 3))
    again = log_entry(operation, tech, ten, an_entry("out", 3))

    assert again.already_saved
    assert again.event_ids == first.event_ids
    assert live_count(ten) == 7


def test_ac6_a_resend_after_taking_every_unit_is_already_saved(
    tech: User, ten: int
) -> None:
    """Review 7: not "Only 0 left", the resend meets `start_operation` first."""
    operation = uuid.uuid4()
    log_entry(operation, tech, ten, an_entry("out", 10))

    again = log_entry(operation, tech, ten, an_entry("out", 10))

    assert again.already_saved
    assert live_count(ten) == 0


def test_ac6_a_resend_after_the_batch_closed_is_already_saved(
    tech: User, ten: int
) -> None:
    operation = uuid.uuid4()
    log_entry(operation, tech, ten, an_entry("out", 10))
    close(uuid.uuid4(), tech, ten)

    assert log_entry(operation, tech, ten, an_entry("out", 10)).already_saved


# ---------------------------------------------------------- per role (AC18)
@pytest.mark.parametrize("action", ["count", *TAKING_OUT])
@pytest.mark.parametrize("person", WORKERS)
def test_ac18_each_worker_may_log_each_action(
    ten: int, person: str, action: str, request: pytest.FixtureRequest
) -> None:
    who = request.getfixturevalue(person)

    logged(who, ten, an_entry(action, 1))

    assert Event.objects.filter(batch_id=ten, action=action).count() == 1


@pytest.mark.parametrize("action", ["count", *TAKING_OUT])
@pytest.mark.parametrize("person", NOT_WORKERS)
def test_ac18_read_only_and_no_role_may_not_log(
    ten: int, person: str, action: str, request: pytest.FixtureRequest
) -> None:
    who = request.getfixturevalue(person)
    before = written()

    with not_allowed():
        logged(who, ten, an_entry(action, 1))

    assert written() == before


def test_ac18_a_switched_off_account_may_not_log(
    deactivated_tech: User, ten: int
) -> None:
    with not_allowed("account_not_active"):
        logged(deactivated_tech, ten, an_entry("count", 8))


def test_ac18_a_sale_is_a_log_work_action(tech: User, ten: int) -> None:
    """F4: `sale` joins the Count row; no new matrix row."""
    from cucumber.accounts.permissions import Permission
    from cucumber.events.permissions import ACTION_ROWS

    assert ACTION_ROWS[SALE] == Permission.LOG_WORK


# --------------------------------------------- existing callers keep working
def test_s3_3_the_stock_helper_fills_a_reason_for_contamination_and_out(
    tech: User, ten: int
) -> None:
    """Design §3.3: `stock.log()` fills a seeded reason when none is given,
    so the U0.2b tests that log one keep passing once a reason is required."""
    out = log(tech, ten, "out", qty_out=1)
    spoiled = log(tech, ten, "contamination", qty_out=1)

    assert Event.objects.get(pk=out).reason_id is not None
    assert Event.objects.get(pk=spoiled).reason_id is not None
