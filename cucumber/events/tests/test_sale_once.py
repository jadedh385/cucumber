"""U5.7 AC11, F2, F3: one sale per order and batch, unless it was voided.

The service checks first, so the check step says it; the database refuses
whatever gets past the service. The two saves that race are in
`reservations/tests/test_races.py`.
"""

import uuid
from typing import Any

import pytest
from django.contrib.auth.models import User

from cucumber.batches.models import Batch
from cucumber.batches.tests.conftest import refusal_of
from cucumber.core.tests.rows import (
    fetch_all,
    make_batch,
    make_event,
    make_plant,
    refused_by,
)
from cucumber.core.tests.stock import (
    intake_into_new_batch,
    live_count,
    refused,
    save,
)
from cucumber.events.entries import LogEntry, check_log, log_entry
from cucumber.events.services import NewEvent, correct, void

pytestmark = pytest.mark.django_db

RULE = "sale_already_recorded"
VOID_REASON = "void_wrong_batch"


@pytest.fixture
def ten(tech: User, plant: int) -> int:
    return intake_into_new_batch(tech, plant, 10)


def a_sale(order: str = "SO-1", channel: str = "shopify", qty: int = 1) -> LogEntry:
    return LogEntry("sale", qty, sale_channel=channel, order_id=order)


def sell(by: User, batch: int, entry: LogEntry | None = None) -> int:
    [event] = log_entry(uuid.uuid4(), by, batch, entry or a_sale()).event_ids
    return event


@pytest.mark.parametrize("order", ["SO-1", "so-1", "  SO-1 "])
def test_ac11_a_second_sale_for_the_order_from_the_batch_is_refused(
    tech: User, ten: int, order: str
) -> None:
    sell(tech, ten, a_sale("SO-1"))

    refusal = refusal_of(lambda: sell(tech, ten, a_sale(order)))

    assert refusal.rule == RULE
    assert refusal.message == (
        "This order already has a sale from this batch. A Supervisor can"
        " correct that sale's quantity,"
        " then release anything still reserved."
    )
    assert live_count(ten) == 9


def test_ac11_the_check_step_says_it_too(tech: User, ten: int) -> None:
    sell(tech, ten)

    with refused(RULE):
        check_log(Batch.objects.get(pk=ten), a_sale("so-1"))


def test_ac11_another_batch_channel_or_order_is_allowed(
    tech: User, plant: int, ten: int
) -> None:
    """One order may take from several batches (U1.4 AC9)."""
    sell(tech, ten)
    sell(tech, intake_into_new_batch(tech, plant, 10))
    sell(tech, ten, a_sale(channel="line"))
    sell(tech, ten, a_sale("SO-2"))

    assert live_count(ten) == 7
    with refused(RULE):
        sell(tech, ten)


def test_ac11_after_a_void_the_sale_can_be_logged_again_once(
    tech: User, admin: User, ten: int
) -> None:
    void(admin, sell(tech, ten), VOID_REASON)

    again = sell(tech, ten)

    with refused(RULE):
        sell(tech, ten)
    void(admin, again, VOID_REASON)
    sell(tech, ten)
    assert live_count(ten) == 9


def test_ac11_correcting_the_sale_is_not_a_second_one(
    tech: User, admin: User, ten: int
) -> None:
    """F3: what the message tells a Supervisor to do works."""
    sale = sell(tech, ten)

    correct(admin, sale, "correction_wrong_quantity", qty_out=4)

    assert live_count(ten) == 6
    with refused(RULE):
        sell(tech, ten)


def test_ac11_a_resent_sale_is_already_saved_not_refused(tech: User, ten: int) -> None:
    operation = uuid.uuid4()
    log_entry(operation, tech, ten, a_sale())

    again = log_entry(operation, tech, ten, a_sale())

    assert again.already_saved is True
    with refused(RULE):  # another form for the same order is refused
        log_entry(uuid.uuid4(), tech, ten, a_sale())


def test_f2_the_database_refuses_what_gets_past_the_service(
    tech: User, ten: int
) -> None:
    """`save_operation` alone doesn't check the order; the trigger does, and
    staff still read the same words."""

    def straight_in() -> None:
        save(
            tech,
            NewEvent(
                "sale",
                batch_id=ten,
                qty_out=1,
                sale_channel="shopify",
                order_id="so-1",
            ),
        )

    sell(tech, ten)

    refusal = refusal_of(straight_in)

    assert refusal.rule == RULE
    assert refusal.message.startswith("This order already has a sale")


def test_f2_direct_sql_is_refused_until_the_sale_is_voided(user: int) -> None:
    batch = make_batch(make_plant(user), user)
    values: dict[str, Any] = {"sale_channel": "shopify", "qty_out": 1}
    first = make_event(batch, user, "sale", order_id="SO-1", **values)

    with refused_by(RULE):
        make_event(batch, user, "sale", order_id="so-1", **values)

    make_event(batch, user, "void", "void", voids_event_id=first)
    make_event(batch, user, "sale", order_id="so-1", **values)


def test_f2_the_guard_reads_an_index_on_the_order() -> None:
    found = fetch_all("SELECT indexdef FROM pg_indexes WHERE tablename = 'events'")

    [index] = [str(row[0]) for row in found if "lower(order_id)" in str(row[0])]
    assert "UNIQUE" not in index  # past duplicates must not stop the migration
    assert "(batch_id, sale_channel, lower(order_id))" in index
    assert "'sale'" in index
