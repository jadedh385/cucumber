"""U5.7 AC1, AC2, AC4, AC14, F5a, F8, design §6, §7: reserving and releasing.

Every rule is in the service, so a script meets the same refusals as a form.
A refused save writes nothing at all.
"""

import uuid
from typing import Any

import pytest
from django.contrib.auth.models import User

from cucumber.batches.services import START_QTY_MAX
from cucumber.batches.tests.available_stock import now_status, plants_at, quarantined
from cucumber.batches.tests.conftest import refusal_of, written
from cucumber.core.audit import Reason
from cucumber.core.tests.rows import as_system, fetch_all, fetch_one, update
from cucumber.core.tests.stock import not_allowed, refused
from cucumber.core.tests.trail import NO_LONGER_USED, audit_mark, only_row
from cucumber.reservations.services import (
    ReleaseCheck,
    ReleaseReason,
    ReserveCheck,
    check_release,
    check_reserve,
    release,
    reserve,
)
from cucumber.reservations.tests.support import (
    LINE,
    SHOPIFY,
    TABLES,
    open_of,
    orders_of,
    released,
    reserved,
    rows_written,
    sold,
)

pytestmark = pytest.mark.django_db

ORDER = (SHOPIFY, "so-1")
MAY_NOT = ["tech", "read_only", "no_role"]
NO_SUCH = 999_999


def try_to_reserve(by: User, plant: int, **changes: Any) -> object:
    asked = {"qty": 5, "channel": SHOPIFY, "order_id": "SO-1", **changes}
    return reserve(uuid.uuid4(), by, plant, **asked)


def try_to_release(by: User, reservation: int, **changes: Any) -> object:
    asked = {"qty": 1, "reason": "cancelled", **changes}
    return release(uuid.uuid4(), by, reservation, **asked)


# ------------------------------------------------------------- reserving (AC1)
@pytest.mark.parametrize("person", ["supervisor", "admin"])
def test_ac1_a_reservation_holds_what_was_promised_who_and_when(
    person: str, held: int, request: pytest.FixtureRequest
) -> None:
    who: User = request.getfixturevalue(person)
    operation = uuid.uuid4()

    saved = reserve(operation, who, held, 5, SHOPIFY, "  SO-1  ")

    assert (saved.operation_id, saved.already_saved) == (operation, False)
    assert (saved.event_ids, saved.batch_ids) == ((), ())
    row = fetch_one(
        "SELECT operation_id, plant_id, quantity, sale_channel, order_id,"
        " recorded_by, recorded_at = now() FROM reservations"
    )
    assert row == (operation, held, 5, SHOPIFY, "SO-1", who.pk, True)


def test_ac1_reserving_touches_no_batch_and_no_event(
    supervisor: User, held: int, stock: int
) -> None:
    before = written()

    reserved(supervisor, held, 5)

    assert written() == before


def test_s7_a_reservation_and_a_release_are_one_audit_row_each(
    supervisor: User, held: int
) -> None:
    mark = audit_mark()
    reservation = reserved(supervisor, held, 5)
    row = only_row(mark, TABLES[0])
    assert (row.actor_id, row.action, row.row_pk) == (
        supervisor.pk,
        "insert",
        str(reservation),
    )

    released(supervisor, reservation, 2, "reduced")

    row = only_row(mark, TABLES[1])
    assert (row.actor_id, row.action) == (supervisor.pk, "insert")
    assert row.after is not None and row.after["reason"] == "reduced"


def test_f8_a_plant_with_no_stock_yet_can_be_reserved(
    supervisor: User, held: int
) -> None:
    reserved(supervisor, held, 5)

    assert open_of(held) == {ORDER: 5}


@pytest.mark.parametrize("status", ["candidate", "collection"])
def test_f8_a_plant_not_in_the_portfolio_yet_can_be_reserved(
    supervisor: User, held: int, status: str
) -> None:
    now_status(held, status)

    reserved(supervisor, held, 5)

    assert open_of(held) == {ORDER: 5}


# --------------------------------------------------------------- refused (§6)
RESERVE_REFUSALS = [
    ("reservation_qty_range", {"qty": 0}),
    ("reservation_qty_range", {"qty": -1}),
    ("reservation_qty_range", {"qty": START_QTY_MAX + 1}),
    ("sale_channel_required", {"channel": None}),
    ("sale_channel_required", {"channel": ""}),
    ("list_item_unknown", {"channel": "nowhere"}),
    ("sale_order_id_valid", {"order_id": None}),
    ("sale_order_id_valid", {"order_id": "   "}),
    ("sale_order_id_valid", {"order_id": "x" * 61}),
    ("sale_order_id_valid", {"order_id": "SO\u200b1"}),
]


@pytest.mark.parametrize(("rule", "changes"), RESERVE_REFUSALS)
def test_s6_a_reservation_that_breaks_a_rule_is_refused_and_writes_nothing(
    supervisor: User, held: int, rule: str, changes: dict[str, Any]
) -> None:
    before = rows_written()

    with refused(rule):
        try_to_reserve(supervisor, held, **changes)

    assert rows_written() == before


def test_s6_a_channel_that_is_switched_off_is_refused(
    supervisor: User, held: int
) -> None:
    with as_system(Reason(NO_LONGER_USED)):
        update("sale_channels", LINE, {"active": False}, "code")

    with refused("list_item_inactive"):
        try_to_reserve(supervisor, held, channel=LINE)


@pytest.mark.parametrize("status", ["retired", "voided"])
def test_f8_a_closed_plant_takes_no_new_reservation(
    supervisor: User, held: int, status: str
) -> None:
    now_status(held, status)

    refusal = refusal_of(lambda: try_to_reserve(supervisor, held))

    assert refusal.rule == "reservation_plant_closed"
    assert refusal.message == "This plant takes no new reservations."


def test_an_unknown_plant_is_refused(supervisor: User) -> None:
    with refused("plant_not_found"):
        try_to_reserve(supervisor, NO_SUCH)


# ------------------------------------------------ one open reservation (AC4)
@pytest.mark.parametrize("order", ["SO-1", "so-1", " SO-1 "])
def test_ac4_a_second_reservation_for_an_open_order_is_refused(
    supervisor: User, held: int, order: str
) -> None:
    reserved(supervisor, held, 5, "SO-1")

    refusal = refusal_of(lambda: try_to_reserve(supervisor, held, order_id=order))

    assert refusal.rule == "reservation_exists"
    assert refusal.message == (
        "This order already has plants of this kind reserved. Release them first."
    )
    assert open_of(held) == {ORDER: 5}


def test_ac4_another_channel_order_or_time_is_allowed(
    supervisor: User, tech: User, held: int, stock: int
) -> None:
    reservation = reserved(supervisor, held, 5, "SO-1")
    reserved(supervisor, held, 1, "SO-1", LINE)
    reserved(supervisor, held, 1, "SO-2")
    released(supervisor, reservation, 3)
    sold(tech, stock, 2, "SO-1")

    reserved(supervisor, held, 4, "SO-1")

    assert open_of(held) == {ORDER: 4, (LINE, "so-1"): 1, (SHOPIFY, "so-2"): 1}


# ------------------------------------------------------- the check step (F8)
def test_f8_the_check_step_says_what_is_free(
    supervisor: User, tech: User, held: int, stock: int
) -> None:
    reserved(supervisor, held, 4, "SO-1")
    before = rows_written()

    fits = check_reserve(held, 8, SHOPIFY, " SO-2 ")
    too_many = check_reserve(held, 11, SHOPIFY, "SO-2")

    assert fits == ReserveCheck(order_id="SO-2", free=8, short=0)
    assert too_many == ReserveCheck(order_id="SO-2", free=8, short=3)
    assert rows_written() == before


def test_f8_free_is_never_below_zero(supervisor: User, held: int, stock: int) -> None:
    reserved(supervisor, held, 20, "SO-1")

    found = check_reserve(held, 3, SHOPIFY, "SO-2")

    assert (found.free, found.short) == (0, 3)


def test_f8_only_counted_plants_are_free(
    supervisor: User, tech: User, held: int, stock: int
) -> None:
    quarantined(tech, stock, 2)
    plants_at(tech, held, 50, stage="P2")

    assert check_reserve(held, 1, SHOPIFY, "SO-1").free == 10


@pytest.mark.parametrize(("rule", "changes"), RESERVE_REFUSALS)
def test_s6_the_check_step_has_the_same_rules(
    held: int, rule: str, changes: dict[str, Any]
) -> None:
    asked = {"qty": 5, "channel": SHOPIFY, "order_id": "SO-1", **changes}

    with refused(rule):
        check_reserve(held, **asked)


def test_s6_the_check_step_sees_an_open_order_and_a_closed_plant(
    supervisor: User, held: int
) -> None:
    reserved(supervisor, held, 5, "SO-1")
    with refused("reservation_exists"):
        check_reserve(held, 1, SHOPIFY, "so-1")

    now_status(held, "retired")
    with refused("reservation_plant_closed"):
        check_reserve(held, 1, SHOPIFY, "SO-2")


# --------------------------------------------------------------- releasing (AC2)
def test_ac2_a_release_is_a_new_row_and_the_reservation_is_unchanged(
    supervisor: User, held: int
) -> None:
    reservation = reserved(supervisor, held, 5)
    before = fetch_all("SELECT * FROM reservations")
    operation = uuid.uuid4()

    release(operation, supervisor, reservation, 2, "reduced")

    assert fetch_all("SELECT * FROM reservations") == before
    row = fetch_one(
        "SELECT operation_id, reservation_id, quantity, reason, recorded_by"
        " FROM reservation_releases"
    )
    assert row == (operation, reservation, 2, "reduced", supervisor.pk)
    assert open_of(held) == {ORDER: 3}


@pytest.mark.parametrize("reason", list(ReleaseReason))
def test_ac2_both_reasons_are_accepted(
    supervisor: User, held: int, reason: ReleaseReason
) -> None:
    released(supervisor, reserved(supervisor, held, 5), 5, reason)

    assert orders_of(held) == ()


@pytest.mark.parametrize(
    ("rule", "changes"),
    [
        ("reservation_qty_range", {"qty": 0}),
        ("reservation_qty_range", {"qty": -3}),
        ("release_more_than_open", {"qty": 6}),
        ("release_reason_required", {"reason": None}),
        ("release_reason_required", {"reason": ""}),
        ("release_reason_required", {"reason": "changed_mind"}),
    ],
)
def test_s6_a_release_that_breaks_a_rule_is_refused_and_writes_nothing(
    supervisor: User, held: int, rule: str, changes: dict[str, Any]
) -> None:
    reservation = reserved(supervisor, held, 5)
    before = rows_written()

    with refused(rule):
        try_to_release(supervisor, reservation, **changes)
    with refused(rule):
        check_release(reservation, **{"qty": 1, "reason": "cancelled", **changes})

    assert rows_written() == before


def test_ac2_more_than_is_open_says_how_many_are_left(
    supervisor: User, tech: User, held: int, stock: int
) -> None:
    reservation = reserved(supervisor, held, 5)
    sold(tech, stock, 3)

    refusal = refusal_of(lambda: try_to_release(supervisor, reservation, qty=3))
    assert refusal.message == "Only 2 still reserved."

    released(supervisor, reservation, 2)
    refusal = refusal_of(lambda: try_to_release(supervisor, reservation))
    assert refusal.message == "Only 0 still reserved."


def test_ac2_the_check_step_says_what_stays_reserved(
    supervisor: User, held: int
) -> None:
    reservation = reserved(supervisor, held, 5)
    before = rows_written()

    assert check_release(reservation, 3, "cancelled") == ReleaseCheck(open=5, left=2)
    assert rows_written() == before


def test_a_retired_plant_s_reservation_can_still_be_released(
    supervisor: User, held: int
) -> None:
    reservation = reserved(supervisor, held, 5)
    now_status(held, "retired")

    released(supervisor, reservation, 5)

    assert orders_of(held) == ()


def test_an_unknown_reservation_is_refused(supervisor: User) -> None:
    with refused("id_not_found"):
        try_to_release(supervisor, NO_SUCH)


# ------------------------------------------------------ who, and twice (AC14)
@pytest.mark.parametrize("person", MAY_NOT)
def test_ac14_a_person_without_the_right_is_refused_in_the_service(
    supervisor: User, held: int, person: str, request: pytest.FixtureRequest
) -> None:
    who: User = request.getfixturevalue(person)
    reservation = reserved(supervisor, held, 5)
    before = rows_written()

    with not_allowed():
        try_to_reserve(who, held, order_id="SO-2")
    with not_allowed():
        try_to_release(who, reservation)

    assert rows_written() == before


def test_a_resent_form_saves_once(supervisor: User, held: int) -> None:
    operation = uuid.uuid4()
    first = reserve(operation, supervisor, held, 5, SHOPIFY, "SO-1")

    again = reserve(operation, supervisor, held, 5, SHOPIFY, "SO-1")

    assert (first.already_saved, again.already_saved) == (False, True)
    assert open_of(held) == {ORDER: 5}


def test_a_resent_release_saves_once(supervisor: User, held: int) -> None:
    reservation = reserved(supervisor, held, 5)
    operation = uuid.uuid4()
    release(operation, supervisor, reservation, 5, "cancelled")

    again = release(operation, supervisor, reservation, 5, "cancelled")

    assert again.already_saved is True
    assert orders_of(held) == ()


def test_another_person_s_operation_is_not_answered(
    supervisor: User, admin: User, held: int
) -> None:
    operation = uuid.uuid4()
    reserve(operation, supervisor, held, 5, SHOPIFY, "SO-1")

    with refused("operation_saved_by_other"):
        reserve(operation, admin, held, 5, SHOPIFY, "SO-1")


def test_g4_a_huge_order_id_is_refused_without_normalising_it(
    supervisor: User, held: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """NFC is quadratic on some text, so length is checked first."""

    def normalised(_: str) -> str:
        raise AssertionError("normalised a huge order ID")

    monkeypatch.setattr("cucumber.events.entries.tidy_text", normalised)

    with refused("sale_order_id_valid"):
        try_to_reserve(supervisor, held, order_id="x" * 601)
